"""Compare parsed financial meanings in a complete local collection session."""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from scripts import regression_gate as gate  # noqa: E402
from scripts.regression_release import verified_attempts  # noqa: E402


ROW_FIELDS = ("statement_type", "source_page", "raw_item", "period")
MEANING_FIELDS = (
    "internal_id", "standard_item", "analytical_family", "mapping_relationship",
    "mapping_rule", "mapping_confidence", "context", "reported_unit_label", "reported_scale_factor",
)
VALUE_FIELDS = ("raw_value", "parsed_value", "parse_status", "currency", "is_percent", "is_ratio", "precision")


def index_cells(cells):
    occurrences = Counter()
    indexed = {}
    for cell in cells:
        key = tuple(cell[field] for field in ROW_FIELDS)
        occurrences[key] += 1
        indexed[(*key, occurrences[key])] = cell
    return indexed


def compare_cells(before, after):
    old, new = index_cells(before), index_cells(after)
    fields = MEANING_FIELDS + VALUE_FIELDS
    changes = []
    for key in dict.fromkeys((*old, *new)):
        left, right = old.get(key), new.get(key)
        changed = [field for field in fields if left is None or right is None or left[field] != right[field]]
        if changed:
            changes.append({
                **dict(zip(ROW_FIELDS, key)), "occurrence": key[-1],
                "change": "added" if left is None else "removed" if right is None else "modified",
                "changed_fields": changed,
                "before": {f: left[f] for f in (*fields, "source_line")} if left else None,
                "after": {f: right[f] for f in (*fields, "source_line")} if right else None,
            })
    return changes


def compare_session(session):
    plan = gate.read_json(session / "session.json")
    baseline = Path(plan["baseline"])
    _, entries = gate.verify_baseline(baseline, plan["baseline_manifest_sha256"])
    attempts = verified_attempts(session, plan, entries)
    source_hashes = {}
    runs = []
    for run_id, attempt in sorted(attempts.items()):
        old_record, old, _ = gate.run_files(baseline, run_id, baseline=True)
        new_record, new, _ = gate.run_files(attempt / "capture", run_id)
        job = entries[run_id]["job"]
        identity = ("job_id", "filing_id", "input_sha256", "entity", "filing_type", "reporting_period")
        if (old is None or new is None or old_record["job"] != job
                or any(new_record["job"][key] != job[key] for key in identity)
                or old_record["pages"] != new_record["pages"] or old_record["scope"] != new_record["scope"]):
            raise gate.EvidenceError(f"Comparable extraction payloads and selections are required for {run_id}")
        source = Path(new_record["job"]["source_path"]).resolve()
        if source not in source_hashes:
            source_hashes[source] = gate.sha(source)
        if source_hashes[source] != job["input_sha256"]:
            raise gate.EvidenceError(f"Source PDF differs from the recorded filing for {run_id}")
        changes = compare_cells(old["parsed_cells"], new["parsed_cells"])
        runs.append({
            "run_id": run_id, "source": str(source), "source_sha256": job["input_sha256"],
            "workbook_sha256": new_record["workbook_sha256"], "status": new_record["status"],
            "before_count": len(old["parsed_cells"]), "after_count": len(new["parsed_cells"]),
            "changes": changes,
        })
    return {"baseline_manifest_sha256": plan["baseline_manifest_sha256"], "program_sha256": plan["program_sha256"],
            "runs_compared": len(runs), "changed_selections": sum(bool(r["changes"]) for r in runs),
            "changed_cells": sum(len(r["changes"]) for r in runs), "runs": runs}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True, help="New private JSON report")
    args = parser.parse_args()
    report = compare_session(args.session)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, ensure_ascii=False, allow_nan=False, indent=2)
    print(f"{report['changed_cells']} changed parsed cells across {report['changed_selections']} "
          f"of {report['runs_compared']} selections. Review the differences in {args.output}.")


if __name__ == "__main__":
    main()
