from pathlib import Path

import pytest

from scripts import compare_mapping_coverage as mapping
from scripts.compare_mapping_coverage import MEANING_FIELDS, VALUE_FIELDS, compare_cells
from scripts import regression_gate as gate
from scripts import regression_runner as runner
from test_regression_gate import RUN, corpus as corpus, reseal
from test_regression_runner import harness as harness


def earnings_per_share_row():
    row = dict.fromkeys(MEANING_FIELDS + VALUE_FIELDS, "")
    row.update(statement_type="IncomeStatement", source_page=4, raw_item="Basic EPS",
               period="2023", parsed_value=2.5, source_line=8)
    return row


def test_repeated_source_labels_keep_each_period_occurrence_and_mapping_only_changes():
    row = earnings_per_share_row()
    later = {**row, "source_line": 19}
    new = {**later, "internal_id": "IncomeStatement:basic_earnings_per_share"}
    changes = compare_cells([row, later], [row, new, {**row, "period": "2022"}])
    change, addition = changes
    assert (change["occurrence"], change["changed_fields"]) == (2, ["internal_id"])
    assert change["before"]["parsed_value"] == change["after"]["parsed_value"] == 2.5
    assert (addition["change"], addition["period"], addition["before"]) == ("added", "2022", None)
    removal, = compare_cells([row, later], [row])
    assert (removal["occurrence"], removal["change"], removal["after"]) == (2, "removed", None)


@pytest.fixture
def mapping_session(corpus, harness, tmp_path, monkeypatch):
    baseline, _, _ = corpus
    index_file = baseline / "baseline-index.json"
    index = gate.read_json(index_file)
    index["runs"] = [entry for entry in index["runs"] if entry["scope"] == "core"]
    index["summary"].update(executed_runs=1, input_exceptions=[])
    gate.write_json(index_file, index)
    extraction = baseline / RUN / "extraction.json.gz"
    payload = gate.read_json(extraction)
    payload["parsed_cells"] = [earnings_per_share_row()]
    gate.write_json(extraction, payload)
    job = index["runs"][0]["job"]
    inventory = tmp_path / "pdf-inventory.json"
    gate.write_json(inventory, [{"original": job["source_path"], "sha256": job["input_sha256"]}])
    digest = reseal(baseline)
    reference = tmp_path / "tests/regression-reference.json"
    reference.parent.mkdir()
    gate.write_json(reference, {"schema_version": 1, "baseline": str(baseline), "baseline_manifest_sha256": digest,
                                "input_inventory": str(inventory), "input_inventory_sha256": gate.sha(inventory)})
    monkeypatch.setattr(mapping, "ROOT", tmp_path)
    session, capture_args = harness
    capture_args[capture_args.index("--baseline-sha256") + 1] = digest
    return session, capture_args, reference


@pytest.mark.parametrize("status", ["completed", "partial"])
def test_full_mapping_report_uses_the_selected_reference(mapping_session, status, tmp_path, monkeypatch):
    session, capture_args, reference = mapping_session
    if status == "partial":
        monkeypatch.setenv("RUNNER_TEST_MODE", "partial")
    assert runner.main(capture_args) == (1 if status == "partial" else 0)
    plan = gate.read_json(session / "session.json")
    plan["baseline"] = str(tmp_path / "previous-location")
    gate.write_json(session / "session.json", plan)
    output = tmp_path / "mapping.json"
    args = ["--session", str(session), "--output", str(output)]
    if status == "partial":
        alternate = tmp_path / "reviewed-reference.json"
        reference.rename(alternate)
        args.extend(["--reference", str(alternate)])
    assert mapping.main(args) == 0
    report = gate.read_json(output)
    assert report["baseline_manifest_sha256"] == plan["baseline_manifest_sha256"]
    assert report["runs_compared"] == 1 and report["changed_cells"] == 0
    run, = report["runs"]
    assert (run["status"], run["before_count"], run["after_count"]) == (status, 1, 1)


@pytest.mark.parametrize("changes", [{"baseline_manifest_sha256": "f" * 64}, {"runs": []}])
def test_other_reference_or_missing_run_is_rejected_before_reading_attempts(mapping_session, changes, tmp_path, monkeypatch):
    session, _, reference = mapping_session
    session.mkdir()
    plan = {"baseline_manifest_sha256": gate.read_json(reference)["baseline_manifest_sha256"],
            "baseline": str(tmp_path / "unselected-baseline"), "runs": [RUN], "full_collection": True}
    gate.write_json(session / "session.json", {**plan, **changes})
    monkeypatch.setattr(runner, "latest_attempt", lambda *args: pytest.fail("Candidate attempt accessed"))
    output = tmp_path / "mapping.json"
    assert mapping.main(["--session", str(session), "--output", str(output)]) == 2
    assert not output.exists()


def test_mapping_cli_accepts_an_explicitly_relocated_pdf(mapping_session, tmp_path):
    session, capture_args, reference = mapping_session
    assert runner.main(capture_args) == 0
    inventory = gate.read_json(gate.read_json(reference)["input_inventory"])
    relocated = tmp_path / "renamed.pdf"
    Path(inventory[0]["original"]).rename(relocated)
    destination = tmp_path / "mapping.json"
    args = ["--session", str(session), "--output", str(destination)]
    assert mapping.main(args) == 2
    assert not destination.exists()
    assert mapping.main([*args, "--source-pdf", str(relocated)]) == 0
    assert gate.read_json(destination)["runs"][0]["source"] == str(relocated)


def update_attempt_artifact(attempt, path, contents):
    gate.write_json(path, contents)
    receipt = gate.read_json(attempt / "receipt.json")
    relative = path.relative_to(attempt).as_posix()
    artifact = next(item for item in receipt["artifacts"] if item["path"] == relative)
    artifact["sha256"] = gate.sha(path)
    gate.write_json(attempt / "receipt.json", receipt)


def test_mapping_requires_saved_parsed_records(mapping_session, tmp_path, capsys):
    session, capture_args, _ = mapping_session
    assert runner.main(capture_args) == 0
    attempt = session / "attempts" / RUN / "0001"
    path = attempt / "capture" / RUN / "extraction.json.gz"
    payload = gate.read_json(path)
    del payload["parsed_cells"]
    update_attempt_artifact(attempt, path, payload)
    destination = tmp_path / "mapping.json"
    assert mapping.main(["--session", str(session), "--output", str(destination)]) == 2
    assert f"Missing parsed mapping records for {RUN}" in capsys.readouterr().err
    assert not destination.exists()


def test_mapping_rejects_unapproved_recorded_pdf_before_access(mapping_session, tmp_path, monkeypatch):
    session, capture_args, _ = mapping_session
    assert runner.main(capture_args) == 0
    attempt = session / "attempts" / RUN / "0001"
    result_path = attempt / "capture" / RUN / "result.json"
    record = gate.read_json(result_path)
    unapproved = tmp_path / "other-filing.pdf"
    record["job"]["source_path"] = str(unapproved)
    update_attempt_artifact(attempt, result_path, record)

    def guarded(method):
        def check(path, *args, **kwargs):
            assert path != unapproved, "Unapproved candidate path reached the filesystem"
            return method(path, *args, **kwargs)
        return check

    for name in ("resolve", "open", "stat", "lstat"):
        monkeypatch.setattr(Path, name, guarded(getattr(Path, name)))
    destination = tmp_path / "mapping.json"
    assert mapping.main(["--session", str(session), "--output", str(destination)]) == 2
    assert not destination.exists()
