"""Bounded text-spacing recovery after an explicitly selected PDF yields no statements.

Parser copies may change whitespace only. Original text and table candidates stay
untouched. Unrecovered pages never inherit a neighboring statement's ownership.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
import re
from types import SimpleNamespace

import pdfplumber

from financial_statement_extract.config import STATEMENT_TITLES
from financial_statement_extract.table_layout import grid_has_data
from financial_statement_extract.models import PartialExtractionIssue, StatementPagePlan
from financial_statement_extract.normalization import normalize_financial_text, parse_numeric_token
from financial_statement_extract.statements import _is_non_data_header
from financial_statement_extract.structure import DATE_RE, detect_statement_heading_type, normalize_title


STATEMENT_NAMES = {
    "BalanceSheet": "Balance Sheet",
    "IncomeStatement": "Income Statement",
    "CashFlowStatement": "Cash Flow Statement",
}
PREFIXES = ("", "consolidated ", "condensed ", "condensed consolidated ", "combined ")
CASH_TITLES = ("statement of cash flow", "statements of cash flow")


def _glyphs(text):
    return re.sub(r"\s+", "", text)


COMPACT_TITLES = {
    _glyphs(prefix + title).casefold(): kind
    for kind in STATEMENT_NAMES
    for title in (*STATEMENT_TITLES[kind], *(CASH_TITLES if kind == "CashFlowStatement" else ()))
    for prefix in PREFIXES
}


def _heading_kind(text):
    # The singular source heading is accepted only inside this recovery path.
    return detect_statement_heading_type(text) or (
        "CashFlowStatement" if normalize_title(text) in CASH_TITLES else None)


def compact_heading_kinds(lines):
    return {kind for line in lines[:30] if not detect_statement_heading_type(line)
            if (kind := COMPACT_TITLES.get(_glyphs(line).casefold()))}


def _page_table_ids(cells, page):
    return tuple(dict.fromkeys(cell["table_id"] for cell in cells if cell.get("source_page") == page))


@dataclass
class SpacingRecovery:
    rows: list[dict]
    plan: StatementPagePlan
    partial_issues: list[PartialExtractionIssue]
    audit: list[dict]

    @property
    def recovered_pages(self):
        return {row["source_page"] for row in self.rows}


def prepare_statement_spacing_recovery(pdf_path, rows, cells, plan):
    """Require an exact compact heading, upright glyphs and unchanged line content."""
    by_page = {page: [row for row in rows if row.get("source_page") == page]
               for page in plan.selected_pages}
    candidates = {}
    for page, page_rows in by_page.items():
        kinds = compact_heading_kinds([row.get("raw_text", "") for row in page_rows[:30]])
        if len(kinds) == 1:
            candidates[page] = kinds.pop()
    if not candidates:
        return None

    recovered, headings, audit = [], {}, []
    with pdfplumber.open(str(pdf_path)) as pdf:
        for page, kind in candidates.items():
            source = pdf.pages[page - 1]
            if not source.chars or not all(char.get("upright") for char in source.chars):
                continue
            lines = (source.extract_text(x_tolerance=1) or "").splitlines()
            originals = by_page[page]
            if len(lines) != len(originals) or any(
                    _glyphs(line) != _glyphs(row.get("raw_text", ""))
                    for line, row in zip(lines, originals)):
                continue
            found = [(i, _heading_kind(line)) for i, line in enumerate(lines[:30]) if _heading_kind(line)]
            if not found or {value for _, value in found} != {kind}:
                continue
            title = lines[found[0][0]]
            headings[page] = (kind, title)
            for i, (line, original) in enumerate(zip(lines, originals)):
                row = {**original, "raw_text": line, "normalized_text": normalize_financial_text(line)}
                if any(i == index for index, _ in found):
                    row.update(statement_type_hint=kind, source_title=title)
                recovered.append(row)
            audit.append(dict(Check="Statement text spacing recovery", Scope=f"Page {page}", Status="INFO",
                              Detail="No statements were available from the original extraction. "
                              "An exact compact heading was recovered with PDF text x_tolerance=1. "
                              "Every line retains the original non-whitespace glyphs and source line number. "
                              "Original raw text and table candidates are unchanged."))
    if not recovered:
        return None

    records, partial = [], []
    for page in plan.pages:
        if page.page not in plan.selected_pages:
            records.append(page)
        elif page.page in headings:
            kind, title = headings[page.page]
            records.append(replace(page, role="data", statement_type=kind, source_title=title,
                                   statement_types=(kind,), confidence=0.9,
                                   evidence=("Exact statement heading after verified whitespace-only recovery",)))
        else:
            records.append(replace(page, role="unknown", statement_type="", source_title="",
                                   statement_types=(), confidence=0.0,
                                   evidence=("Excluded from formatted statements; original raw data retained",)))
            partial.append(PartialExtractionIssue(
                code="statement_spacing_unresolved_page", section="Unclassified selected page",
                detail="A safe upright statement heading and unchanged line content could not be established. "
                       "This page is excluded from formatted statements and analytical mappings. "
                       "Original text and table candidates remain in raw output; review the source page.",
                pages=(page.page,), table_ids=_page_table_ids(cells, page.page)))
    return SpacingRecovery(recovered, replace(plan, pages=tuple(records)), partial, audit)


def audit_recovered_balance(recovery, statements):
    """Make incomplete recovered balance grids an explicit partial limitation."""
    from financial_statement_extract.workbook_validation import audit_balance_completeness

    frame = statements.get("BalanceSheet")
    audit, partial = [], []
    for page in recovery.plan.pages:
        if page.page not in recovery.recovered_pages or page.statement_type != "BalanceSheet":
            continue
        check = audit_balance_completeness(SimpleNamespace(raw_text_rows=recovery.rows), frame, page.page)
        audit.append(check)
        if check["Status"] != "PASS":
            tables = frame.attrs.get("source_tables", []) if frame is not None else []
            partial.append(PartialExtractionIssue(
                code="statement_spacing_balance_incomplete", section="Balance Sheet",
                detail=check["Detail"] + " Original raw text and table candidates are retained.",
                pages=(page.page,),
                table_ids=tuple(table["table_id"] for table in tables if table.get("source_page") == page.page)))
    return audit, partial


def _grid_has_statement_rows(table):
    if "row_kinds" in table:
        return any(kind == "data" and any(row) for kind, row in zip(table["row_kinds"], table["rows"]))
    # A date followed by a second year can look like a labelled amount row.
    body = [row for row in table["rows"]
            if not _is_non_data_header(DATE_RE.sub(" ", " ".join(map(str, row))).strip(" ,"))]
    return grid_has_data({"rows": body}) or any(
        row[0] and any(parse_numeric_token(value).status in {"DASH", "NA", "NM"} for value in row[1:])
        for row in body
    )


def _exported_row_pages(kind, frame):
    if frame is None:
        return set()
    tables = frame.attrs.get("source_tables", [])
    # The PDF writer always renders income from parsed rows. Other statements
    # use their attached grids exclusively when any are available.
    if kind != "IncomeStatement" and tables:
        return {t["source_page"] for t in tables if _grid_has_statement_rows(t)}
    periods = frame.attrs.get("period_labels", [])
    if not periods or not {"RowType", "SourcePage", *periods}.issubset(frame.columns):
        return set()
    return set(frame.loc[frame["RowType"] == "Data", "SourcePage"].dropna())


def reconcile_recovered_statements(recovery, statements, raw_cells):
    """Keep usable statements and record exactly which verified pages supplied rows."""
    verified = recovery.recovered_pages
    pages = [page for page in recovery.plan.pages if page.page in verified]
    coverage = {}
    for kind in dict.fromkeys(page.statement_type for page in pages):
        expected = {page.page for page in pages if page.statement_type == kind}
        exported = _exported_row_pages(kind, statements.get(kind))
        coverage.update({(page, kind): page in exported for page in expected})
        if not expected.intersection(exported):
            # A heading-only frame would otherwise create a sheet, or block a
            # usable sibling at the PDF income-period check.
            statements.pop(kind, None)

    audit, partial = audit_recovered_balance(recovery, statements)
    balance_issue_pages = {page for issue in partial for page in issue.pages}
    for page in pages:
        kind = page.statement_type
        if coverage[page.page, kind] or page.page in balance_issue_pages:
            continue
        partial.append(PartialExtractionIssue(
            code="statement_spacing_missing_rows", section=STATEMENT_NAMES[kind], pages=(page.page,),
            detail=f'The heading "{page.source_title}" was recovered. No financial rows from this page '
                   'could be exported to the statement. Review the source PDF page.',
            table_ids=_page_table_ids(raw_cells, page.page)))
    return coverage, audit, partial
