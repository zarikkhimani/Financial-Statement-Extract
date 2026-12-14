"""Source grids are an output contract, independent of analytical concept mapping.

Keep each table's schema and order. Positional column IDs are internal, never labels.
No joins by standardized concept and no inferred accounting equivalences occur here.
"""
from __future__ import annotations

from collections import defaultdict
import re

import pandas as pd

from financial_statement_extract.normalization import parse_numeric_token
from financial_statement_extract.structure import (
    DATE_RE,
    detect_statement_heading_type,
    detect_statement_unit_note,
    infer_company_name,
)
from financial_statement_extract.schedule_layout import merge_overlapping_schedule_tables, recover_overlapping_schedule_tables
from financial_statement_extract.cash_flow_layout import recover_cash_flow_tables


SINGLE_NUMBER = re.compile(
    r"\s*(?:[$€£¥]\s*)?(?:\(\s*(?:[$€£¥]\s*)?[+-]?\d[\d,]*(?:\.\d+)?(?:%|[xX])?\s*\)"
    r"|[+-]?\d[\d,]*(?:\.\d+)?(?:%|[xX])?)\s*"
)


def equity_display_grid(table: dict) -> dict:
    """Collapse HTML layout subdivisions using leaf headers, not accounting aliases.

    SEC dollar/spacer cells and colspans are physical HTML columns. Source leaf
    header boundaries define the actual equity components. The original grid
    remains untouched in ExtractionResult.statement_tables.
    """
    if table.get("flavor") != "html" or table.get("statement_type") != "StockholdersEquityStatement":
        return table
    rows = table["rows"]
    data_start = next((r for r, row in enumerate(rows) if row[0] and
                       sum(parse_numeric_token(v).is_numeric_candidate for v in row[1:]) >= 2), None)
    if data_start is None:
        return table
    spans = {(r, c): (rs, cs) for r, c, rs, cs in table["spans"]}
    headers = [(r, c, spans.get((r, c), (1, 1))[1]) for r, row in enumerate(rows[:data_start])
               for c, text in enumerate(row) if c and text]
    leaves = sorted({c for r, c, cs in headers if not any(
        rr > r and c <= cc < c + cs for rr, cc, _ in headers)})
    if len(leaves) < 2:
        return table
    boundaries = [0] + leaves + [len(rows[0])]
    if len(set(boundaries)) != len(boundaries):
        return table
    # Never concatenate two amounts into one number when header/data geometry
    # disagrees. Preserve the physical source grid for review instead.
    if any(sum(parse_numeric_token(v).is_numeric_candidate for v in row[left:right]) > 1
           for row in rows[data_start:] for left, right in zip(boundaries[1:], boundaries[2:])):
        return table
    compact = [[" ".join(v for v in row[left:right] if v) for left, right in zip(boundaries, boundaries[1:])]
               for row in rows]
    from bisect import bisect_right
    remapped = []
    for (r, c), (rs, cs) in spans.items():
        start = bisect_right(boundaries, c) - 1
        end = bisect_right(boundaries, c + cs - 1) - 1
        if rs > 1 or end > start:
            remapped.append((r, start, rs, end - start + 1))
    return {**table, "rows": compact, "spans": remapped}


def selected_grids(cells: list[dict]) -> list[dict]:
    groups: dict[str, list[dict]] = {}
    for cell in cells:
        if cell.get("selected"):
            groups.setdefault(cell["table_id"], []).append(cell)
    blocks = []
    for table_id, records in groups.items():
        height = max(c["row_index"] for c in records) + 1
        width = max(c["column_index"] for c in records) + 1
        rows = [[""] * width for _ in range(height)]
        spans = []
        row_bounds = [None] * height
        column_bounds = [None] * width
        for cell in records:
            r, c = cell["row_index"], cell["column_index"]
            rows[r][c] = cell.get("raw_text") or ""
            row_bounds[r] = cell.get("row_bounds")
            column_bounds[c] = cell.get("column_bounds")
            if cell.get("rowspan", 1) > 1 or cell.get("colspan", 1) > 1:
                spans.append((r, c, cell.get("rowspan", 1), cell.get("colspan", 1)))
        sample = records[0]
        blocks.append(dict(table_id=table_id, source_page=sample.get("source_page"),
                           statement_type=sample.get("statement_type_hint", ""),
                           source_title=sample.get("source_title", ""), rows=rows, spans=spans,
                           flavor=sample.get("flavor", ""), source_context=sample.get("source_context", []),
                           row_bounds=row_bounds, column_bounds=column_bounds,
                           source_order=sample.get("order") or 0))
    # Engine batches arrive separately; their execution order is not source order.
    return sorted(blocks, key=lambda block: (block["source_page"] or 0, block["source_order"]))


def _grid_amount_evidence(value: str) -> bool:
    token = parse_numeric_token(value)
    if token.is_numeric_candidate:
        return True
    if token.status != "PARSE_ERROR" or "," not in token.raw_text:
        return False
    # Older PDF grids can stack comma-grouped figures in one literal cell.
    # Keep these source grids under the existing numeric syntax. This check
    # decides table presence only and never supplies a value to the workbook.
    parts = token.raw_text.split()
    if parts and parts[0] == token.currency:
        parts = parts[1:]
    return len(parts) > 1 and SINGLE_NUMBER.fullmatch("".join(parts).replace(",", "")) is not None


def grid_has_data(block: dict) -> bool:
    return any(
        any(re.search(r"[A-Za-z]", str(v)) for v in row)
        and any(_grid_amount_evidence(v) for v in row[1:])
        for row in block["rows"]
    )


def retain_unresolved_pdf_tables(statements, tables, plan, text_rows, partial_issues):
    """Export source evidence when a detected statement has no usable column mapping."""
    from financial_statement_extract.detection import financial_rows, is_section_boundary
    from financial_statement_extract.models import PartialExtractionIssue

    owners = {p.page: p for p in plan.pages if p.page in plan.selected_pages and p.role == "data"}
    excluded = {page for issue in partial_issues for page in issue.pages}
    lines_by_page = defaultdict(list)
    for row in text_rows:
        lines_by_page[row.get("source_page")].append(row.get("raw_text", ""))

    for kind in dict.fromkeys(p.statement_type for p in owners.values() if p.statement_type):
        frame = statements.get(kind)
        if frame is None:
            # The regular table readers can both miss an unruled, undated table.
            # Keep its original lines together, without guessing period columns.
            retained = []
            for number, page in owners.items():
                if (page.statement_type != kind or number in excluded
                        or len(page.statement_types) > 1):
                    continue
                lines = []
                for line in lines_by_page[number]:
                    if is_section_boundary(line, previous_line=lines[-1] if lines else ""):
                        break
                    if line.strip():
                        lines.append(line)
                if len(financial_rows("\n".join(lines))) < 2:
                    continue
                retained.append(dict(table_id=f"P{number:04d}_SOURCE_LINES", source_page=number,
                                     statement_type=kind, source_title=page.source_title, flavor="source_lines",
                                     rows=[[line] for line in lines], spans=[], source_context=[]))
            if not retained:
                continue
            frame = pd.DataFrame([{"RawItem": row[0], "RowType": "Source"}
                                  for table in retained for row in table["rows"]])
            frame.attrs.update(statement_type=kind, statement_title=retained[0]["source_title"],
                               source_tables=retained, period_labels=[])
            statements[kind] = frame
            tables.extend(retained)
            reason = "Source lines are preserved. The table columns could not be reliably separated."
        elif kind == "IncomeStatement" and not frame.attrs.get("period_labels") and frame.attrs.get("source_tables"):
            reason = "Source table cells are preserved. Their reporting periods could not be established."
        else:
            continue
        if kind == "IncomeStatement":
            frame.attrs["use_unresolved_source_grid"] = True
        blocks = frame.attrs["source_tables"]
        partial_issues.append(PartialExtractionIssue(
            code="unresolved_statement_columns", section=kind, detail=reason,
            pages=tuple(dict.fromkeys(t["source_page"] for t in blocks)),
            table_ids=tuple(t["table_id"] for t in blocks)))


def covered_pages(cells: list[dict], text_rows: list[dict]) -> set[int]:
    """Require source numeric-token coverage, not merely a nonempty table.

    A rule-based table engine can omit rows between two boxes. A count/multiset
    check catches those gaps and triggers an explicitly audited fallback.
    """
    from collections import Counter
    pattern = re.compile(r"(?<!\w)\d[\d,]*(?:\.\d+)?")
    source = defaultdict(Counter)
    extracted = defaultdict(Counter)
    for row in text_rows:
        source[row.get("source_page")].update(pattern.findall(str(row.get("raw_text", ""))))
    for block in selected_grids(cells):
        if grid_has_data(block):
            for row in block["rows"]:
                extracted[block["source_page"]].update(pattern.findall(" ".join(row)))
    return {page for page, tokens in source.items() if tokens and
            all(extracted[page][token] >= n for token, n in tokens.items() if re.fullmatch(r"(?:19|20)\d{2}", token)) and
            sum((tokens & extracted[page]).values()) / sum(tokens.values()) >= 0.97}


def organize_source_tables(cells: list[dict], text_rows: list[dict], statements: dict,
                          page_plan=None, *, partial_issues=None, verified_schedule_grids=None) -> tuple[list[dict], list[dict]]:
    """Attach source grids to frames without replacing analytical IDs/RawItem."""
    blocks, issues = [], []
    by_page = {p.page: p for p in page_plan.pages} if page_plan else {}
    company = infer_company_name(text_rows)
    grouped = defaultdict(list)
    for block in selected_grids(cells):
        if not grid_has_data(block):
            continue
        kind = block["statement_type"]
        page = by_page.get(block["source_page"])
        headings = [(text, detect_statement_heading_type(text))
                    for row in block["rows"][:25] for text in row if text]
        headings = [(text, kind) for text, kind in headings if kind]
        if not kind and len({kind for _, kind in headings}) == 1:
            block["source_title"], kind = headings[0]
        if not kind and page and len(page.statement_types or (page.statement_type,)) == 1:
            kind = page.statement_type
            block["source_title"] = page.source_title
        if not kind:
            issues.append({"Check": "Table organization", "Scope": block["table_id"], "Status": "WARN",
                           "Detail": "Table statement association is ambiguous; retained in raw output."})
            continue
        block["statement_type"] = kind
        if page:
            source_page_rows = [row for row in text_rows if row.get("source_page") == page.page]
            unit_note = detect_statement_unit_note(source_page_rows).get("raw_unit_note")
            if unit_note:
                block["source_context"] = [unit_note]
            if kind == "BalanceSheet" and block["flavor"] != "html":
                # A physical grid can break a single heading word at a cell edge.
                # Restore only a standalone heading printed on this same source page.
                printed = {r.get("raw_text", "").strip() for r in source_page_rows}
                for row in block["rows"]:
                    nonempty = [i for i, value in enumerate(row) if value.strip()]
                    if len(nonempty) == 1:
                        i = nonempty[0]
                        joined = row[i].replace("\n", "")
                        if (joined != row[i] and joined in printed
                                and joined.casefold().rstrip(":") in {"assets", "liabilities", "equity", "net assets"}):
                            row[i] = joined
            if kind == "ScheduleOfInvestments":
                dates = list(dict.fromkeys(row["raw_text"].strip() for row in source_page_rows[:12]
                                          if DATE_RE.fullmatch(row.get("raw_text", "").strip())))
                if len(dates) == 1:
                    block["source_context"] = dates + block["source_context"]
                elif len(dates) > 1:
                    issues.append({"Check": "Schedule table overlap", "Scope": block["table_id"], "Status": "WARN",
                                   "Detail": "Multiple schedule dates occur above this table. Review the source date association."})
            block["source_context"].extend(row["raw_text"] for row in source_page_rows[:20]
                                           if re.fullmatch(r"\s*\(?unaudited\)?\s*", row.get("raw_text", ""), re.I))
        # Trim an explicit notes boundary; do not append supporting tables to statements.
        from financial_statement_extract.detection import is_section_boundary
        for i, row in enumerate(block["rows"]):
            if is_section_boundary(" ".join(row), html_cells=row if block["flavor"] == "html" else None):
                block["rows"] = block["rows"][:i]
                block["row_bounds"] = block["row_bounds"][:i]
                block["spans"] = [s for s in block["spans"] if s[0] + s[2] <= i]
                break
        if not grid_has_data(block):
            continue
        blocks.append(block)
    if partial_issues is None:
        blocks, overlap_issues = merge_overlapping_schedule_tables(blocks)
    else:
        blocks, overlap_issues, recovered = recover_overlapping_schedule_tables(blocks)
        partial_issues.extend(recovered)
        if recovered:
            # Text rows can span PDF page boundaries. Rebuild the schedule from
            # retained source grids so an excluded page cannot reappear through
            # a parsed-text fallback, including when every schedule grid is gone.
            statements.pop("ScheduleOfInvestments", None)
    if verified_schedule_grids:
        quarantined = {p for issue in partial_issues or [] if issue.code == "schedule_overlap" for p in issue.pages}
        verified = {grid["source_page"]: grid for grid in verified_schedule_grids
                    if grid["source_page"] not in quarantined}
        for page, grid in verified.items():
            grid["source_table_ids"] = [t["table_id"] for t in blocks if t["source_page"] == page
                                        and t["statement_type"] == "ScheduleOfInvestments"]
        blocks = [b for b in blocks if b["source_page"] not in verified or b["statement_type"] != "ScheduleOfInvestments"]
        blocks.extend(verified.values())
        blocks.sort(key=lambda b: (b["source_page"], b["source_order"]))
    from financial_statement_extract.affiliate_rollforward import restore_affiliate_grids
    blocks, affiliate_issues = restore_affiliate_grids(blocks, cells, text_rows, page_plan, partial_issues)
    issues.extend(affiliate_issues)
    issues.extend(overlap_issues)
    blocks, cash_issues = recover_cash_flow_tables(blocks, text_rows, page_plan)
    issues.extend(cash_issues)
    for block in blocks:
        grouped[block["statement_type"]].append(block)
    for kind, tables in grouped.items():
        if kind not in statements:
            # Equity requires the grid: dates embedded in row labels are not periods.
            frame = pd.DataFrame([{"RawItem": row[0], "RowType": "Data"}
                                  for table in tables for row in table["rows"] if any(row)])
            frame.attrs.update(company_name=company, statement_title=tables[0]["source_title"],
                               statement_type=kind, period_labels=[])
            statements[kind] = frame
        if kind == "ScheduleOfInvestments" and all(t["flavor"] == "schedule_geometry" for t in tables):
            issuers = {t["company_name"] for t in tables if t["company_name"]}
            if len(issuers) == 1:
                statements[kind].attrs["company_name"] = issuers.pop()
        statements[kind].attrs["source_tables"] = tables
        issues.append({"Check": "Source table organization", "Scope": kind, "Status": "INFO",
                       "Detail": f"{len(tables)} separate source grid(s); labels, columns and table order preserved. "
                       "Analytical text mappings are separate from displayed source grids."})
    expected = {row.get("statement_type_hint") for row in text_rows}
    if page_plan:
        expected.update(p.statement_type for p in page_plan.pages if p.page in page_plan.selected_pages)
    if "StockholdersEquityStatement" in expected and "StockholdersEquityStatement" not in grouped:
        raise ValueError("Stockholders' equity was detected but its column layout could not be extracted. "
                         "No workbook was written. Try the matching HTML or all table methods.")
    for block in blocks:
        if (block["statement_type"] == "StockholdersEquityStatement" and block["flavor"] == "html"
                and equity_display_grid(block) is block):
            issues.append({"Check": "Table organization", "Scope": block["table_id"], "Status": "WARN",
                           "Detail": "Equity component boundaries are uncertain. The physical source grid is preserved; "
                           "columns were not combined."})
        ambiguous = False
        separator_count = 0
        first_separator_error = ""
        for r, row in enumerate(block["rows"], 1):
            for c, value in enumerate(row[1:], 2):
                if not value:
                    continue
                token = parse_numeric_token(value)
                if token.unsupported_separators:
                    separator_count += 1
                    if not first_separator_error:
                        first_separator_error = f"row {r}, column {c} ('{value}')"
                elif token.status == "NUMERIC" and not SINGLE_NUMBER.fullmatch(value):
                    ambiguous = True
        if separator_count:
            issues.append({"Check": "Numeric separators", "Scope": block["table_id"], "Status": "WARN",
                           "Detail": f"Unsupported numeric separators first occur at {first_separator_error}. "
                                     f"Total affected cells = {separator_count}."})
        if ambiguous:
            issues.append({"Check": "Table organization", "Scope": block["table_id"], "Status": "WARN",
                           "Detail": "Some cells contain ambiguous numeric text. It remains literal in Excel "
                           "rather than combining separate amounts into a number."})
        if any("\ufffd" in value for row in block["rows"] for value in row):
            issues.append({"Check": "Source character decoding", "Scope": block["table_id"], "Status": "WARN",
                           "Detail": "The PDF text contains undecodable characters (replacement glyphs). "
                           "They were retained, not guessed; compare the PDF or matching HTML."})
    return blocks, issues
