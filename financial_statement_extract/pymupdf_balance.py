"""Extend a truncated balance grid only when two PDF readers agree on its rows."""
from __future__ import annotations

import re
from types import SimpleNamespace

from financial_statement_extract.table_layout import SINGLE_NUMBER
from financial_statement_extract.workbook_validation import audit_balance_completeness, issue
from financial_statement_extract.normalization import parse_numeric_token
from financial_statement_extract.structure import DATE_RE


def _compact(value):
    return "".join(value.split())


def _cell_rows(table, words):
    """Assign each word by its center to a fixed grid, including currency-only columns."""
    first = table.rows[0].cells
    if any(cell is None for cell in first):
        return []
    columns = [(cell[0], cell[2]) for cell in first]
    result = []
    for row in table.rows:
        if any(cell is None for cell in row.cells) or [(c[0], c[2]) for c in row.cells] != columns:
            return []
        result.append([" ".join(word[4] for word in words
                                if left <= (word[0] + word[2]) / 2 < right
                                and top <= (word[1] + word[3]) / 2 < bottom)
                       for left, top, right, bottom in row.cells])
    return result


def _verified_extension(existing, periods, candidate, lines):
    """Require the same dated columns, complete prefix and ordered independent source body."""
    if not candidate:
        return []
    header = candidate[0]
    date_columns = [i for i, cell in enumerate(header) if DATE_RE.fullmatch(cell)]
    if (not date_columns or date_columns[0] == 0 or len(set(periods)) != len(periods)
            or [header[i] for i in date_columns] != periods
            or any(cell for i, cell in enumerate(header) if i not in date_columns)):
        return []
    offsets = [i for i, row in enumerate(existing) if row == header]
    if len(offsets) != 1:
        return []
    prefix = existing[offsets[0]:]
    if len(prefix) < 3 or len(prefix) >= len(candidate):
        return []
    for old, new in zip(prefix, candidate):
        if [_compact(c) for c in old] != [_compact(c) for c in new]:
            return []
    starts = [i for i, line in enumerate(lines) if re.fullmatch(r"assets\s*:?", line, re.I)]
    ends = [i for i, line in enumerate(lines) if re.match(r"^See (?:accompanying )?Notes\b", line, re.I)]
    if (len(starts) != 1 or len(ends) != 1 or starts[0] >= ends[0]
            or not starts[0] or lines[starts[0] - 1].split() != " ".join(periods).split()):
        return []
    cursor, end = starts[0], ends[0]
    extension = []
    for index, row in enumerate(candidate[1:], 1):
        if len(row) != len(header) or not row[0]:
            return []
        # A wrapped description may occupy several independent text lines.
        # Match each complete row in order, including every digit and sign.
        expected = _compact("".join(row))
        start = cursor
        length = 0
        while cursor < end and length < len(expected):
            length += len(_compact(lines[cursor]))
            cursor += 1
        source = " ".join(lines[start:cursor])
        if _compact(source) != expected:
            return []
        if index < len(prefix):
            continue
        label = source
        if any(row[1:]):
            for col, value in reversed(list(enumerate(row[1:], 1))):
                if col in date_columns:
                    status = parse_numeric_token(value).status
                    if status not in {"DASH", "NA", "NM"} and not (status == "NUMERIC" and SINGLE_NUMBER.fullmatch(value)):
                        return []
                elif value and (value not in {"$", "£", "€", "¥"} or col + 1 not in date_columns):
                    return []
                if value:
                    label, separator, token = label.rpartition(" ")
                    if not separator or token != value:
                        return []
        if _compact(label) != _compact(row[0]):
            return []
        extension.append([label, *row[1:]])
    return extension if cursor == end and any(any(row[1:]) for row in extension) else []


def recover_balance_suffix(path, tables, frame, plan, text_rows):
    """Update only the displayed grid. Raw candidates and parsed mappings retain their provenance."""
    attached = frame.attrs.get("source_tables", []) if frame is not None else []
    if len(attached) != 1:
        return tables, []
    original = attached[0]
    page_no = original["source_page"]
    owners = [p for p in plan.pages if p.page in plan.selected_pages
              and "BalanceSheet" in (p.statement_types or (p.statement_type,))]
    if (len(owners) != 1 or owners[0].page != page_no or len(owners[0].statement_types) > 1
            or original.get("spans") or not any(t is original for t in tables)):
        return tables, []
    periods = frame.attrs.get("period_labels", [])
    if not periods or not any([c for c in row if c] == periods for row in original["rows"]):
        return tables, []
    source = SimpleNamespace(raw_text_rows=text_rows)
    if audit_balance_completeness(source, frame, page_no)["Status"] != "FAIL":
        return tables, []
    scope = f"Page {page_no} / BalanceSheet"
    check = "PyMuPDF balance-sheet recovery"
    try:
        import pymupdf
    except ModuleNotFoundError as exc:
        if exc.name != "pymupdf":
            raise
        return tables, [issue(check, scope, "INFO", 'Optional reader unavailable. Install the pymupdf extra to try recovery.')]

    lines = [r["raw_text"].strip() for r in text_rows if r["source_page"] == page_no and r["raw_text"].strip()]
    matches = []
    try:
        with pymupdf.open(path) as document:
            page = document[page_no - 1]
            if not page.rotation:
                words = page.get_text("words", sort=True)
                for table in page.find_tables(strategy="lines").tables:
                    rows = _cell_rows(table, words)
                    extra = _verified_extension(original["rows"], periods, rows, lines)
                    if extra:
                        matches.append((extra, [list(r.cells) for r in table.rows[-len(extra):]]))
    except (RuntimeError, OSError, pymupdf.mupdf.FzErrorBase) as exc:
        return tables, [issue(check, scope, "ERROR", f"PyMuPDF could not read the page: {exc}")]
    if len(matches) != 1:
        return tables, [issue(check, scope, "WARN", "Could not verify a unique continuation against source rows and dates.")]

    extra, boxes = matches[0]
    extended = {**original, "rows": [*original["rows"], *extra],
                "row_bounds": [*original["row_bounds"], *([None] * len(extra))],
                "pymupdf_extension": {"version": pymupdf.__version__, "first_row_index": len(original["rows"]),
                                      "source_page": page_no, "cell_boxes_top_left": boxes}}
    candidate = SimpleNamespace(attrs={"source_tables": [extended]})
    if audit_balance_completeness(source, candidate, page_no)["Status"] != "PASS":
        return tables, [issue(check, scope, "WARN", "The proposed continuation failed the balance-sheet completeness check.")]
    frame.attrs["source_tables"] = [extended]
    return [extended if t is original else t for t in tables], [
        issue(check, scope, "INFO", f"PyMuPDF {pymupdf.__version__} recovered {len(extra)} trailing rows. "
              "Dated columns, original cells and the complete ordered body were matched to the PDF.")]
