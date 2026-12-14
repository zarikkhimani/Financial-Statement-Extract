"""Retain corroborated literal investment rows when a PDF page has no displayed schedule grid."""
from __future__ import annotations

from collections import Counter, defaultdict
import re

from financial_statement_extract.table_layout import SINGLE_NUMBER, selected_grids
from financial_statement_extract.normalization import parse_numeric_token
from financial_statement_extract.structure import detect_statement_unit_note


KIND = "ScheduleOfInvestments"
TOKEN = re.compile(r"\d+(?:[,.]\d+)*|[^\W\d_]+|[^\s]")


def _tokens(text):
    # A wrapped table is read across each physical PDF line. Its individual
    # cells are read down first. Match complete token multisets including signs,
    # currency, punctuation, percent symbols and repeated digits.
    return Counter(TOKEN.findall(text))


def _is_amount_row(row):
    values = [s.strip() for s in row[1:] if s.strip()]
    if len(values) < 2:
        return False
    amounts = [s for s in values if SINGLE_NUMBER.fullmatch(s) and not re.fullmatch(r"(?:19|20)\d{2}", s)]
    missing = sum(parse_numeric_token(s).status == "DASH" for s in values)
    return len(amounts) >= 2 or (missing >= 2 and (amounts or any(v in {"$", "€", "£", "¥"} for v in values)))


def _corroborated_lines(source, candidates):
    # Only literal PDF lines independently attested by separate financial cells
    # can be retained. Prefer neither table method when the two disagree.
    rows = [(t["table_id"], row) for t in candidates for row in t["rows"] if _is_amount_row(row)]
    if not rows:
        return [], []
    depth = min(8, max(len(cell.splitlines()) for _, row in rows for cell in row) + 1)
    windows = defaultdict(list)
    words = [_tokens(r["raw_text"]) for r in source]
    for start in range(len(source)):
        total = Counter()
        for end in range(start, min(start + depth, len(source))):
            if not words[end]:
                break
            total.update(words[end])
            windows[tuple(sorted(total.items()))].append((start, end))
    found = defaultdict(set)
    for table_id, row in rows:
        matches = windows.get(tuple(sorted(_tokens(" ".join(row)).items())), ())
        if len(matches) != 1:
            continue
        start, end = matches[0]
        text = source[start]["raw_text"].strip()
        if re.match(r"^\(\d+\)\s+[A-Za-z]", text):
            continue
        for idx in range(start, end + 1):
            found[idx].add(table_id)
    return [source[i] for i in sorted(found)], sorted({table_id for ids in found.values() for table_id in ids})


def retain_missing_schedule_rows(tables, statements, plan, raw_text, raw_cells, partial_issues):
    """Append same-page source evidence without disturbing existing grids or quarantine."""
    schedule = statements.get(KIND)
    if schedule is None or not schedule.attrs.get("source_tables"):
        return []
    covered = {t["source_page"] for t in schedule.attrs["source_tables"]}
    covered.update(t["source_page"] for t in tables)
    excluded = {n for issue in partial_issues for n in issue.pages}
    pages = {p.page: p for p in plan.pages if p.page in plan.selected_pages and p.page not in covered | excluded
             and p.statement_type == KIND and set(p.statement_types or (KIND,)) == {KIND}}
    if not pages:
        return []
    lines = defaultdict(list)
    for record in raw_text:
        if record.get("source_page") in pages:
            lines[record["source_page"]].append(record)
    # Eligible observations include raw alternatives whose richer column
    # geometry was rejected during initial engine selection. Keep raw flags.
    observations = [dict(cell, selected=True) for cell in raw_cells if cell.get("source_page") in pages]
    candidates = defaultdict(list)
    for t in selected_grids(observations):
        candidates[t["source_page"]].append(t)
    recovered, issues = [], []
    for n, page in pages.items():
        records, origins = _corroborated_lines(lines[n], candidates[n])
        if not records:
            continue
        message = f"PDF page {n}. Source lines retained. Review column assignments."
        unit = detect_statement_unit_note(lines[n][:12]).get("raw_unit_note")
        recovered.append(dict(table_id=f"P{n:04d}_SCHEDULE_SOURCE_LINES", source_page=n, source_order=0,
                              statement_type=KIND, source_title=page.source_title, flavor="schedule_source_lines",
                              spans=[], rows=[[r["raw_text"]] for r in records],
                              row_sources=[[{"source_page": n, "line_no": r["line_no"]}] for r in records],
                              source_table_ids=origins, source_context=[message] + ([unit] if unit else [])))
        issues.append(dict(Check="Schedule source rows", Scope=f"Page {n}", Status="WARN",
                           Detail=f"Retained {len(records)} printed lines corroborated by separate table cells. "
                                  "A selected investment grid did not establish the columns. Review the source PDF."))
    if recovered:
        schedule_tables = list(schedule.attrs["source_tables"])
        for grid in recovered:
            for sequence in (tables, schedule_tables):
                position = next((i for i, t in enumerate(sequence) if (t.get("source_page") or 0) > grid["source_page"]),
                                len(sequence))
                sequence.insert(position, grid)
        schedule.attrs["source_tables"] = schedule_tables
    return issues
