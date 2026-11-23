"""Bounded text-spacing recovery after an explicitly selected PDF yields no statements.

Parser copies may change whitespace only. Original text and table candidates stay
untouched. Unrecovered pages never inherit a neighboring statement's ownership.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
import re
from types import SimpleNamespace

import pdfplumber

from config import STATEMENT_TITLES
from models import PartialExtractionIssue, StatementPagePlan
from normalization import normalize_financial_text
from structure import detect_statement_heading_type, normalize_title


KINDS = {"BalanceSheet", "IncomeStatement", "CashFlowStatement"}
PREFIXES = ("", "consolidated ", "condensed ", "condensed consolidated ", "combined ")
CASH_TITLES = ("statement of cash flow", "statements of cash flow")


def _glyphs(text):
    return re.sub(r"\s+", "", text)


COMPACT_TITLES = {
    _glyphs(prefix + title).casefold(): kind
    for kind in KINDS
    for title in (*STATEMENT_TITLES[kind], *(CASH_TITLES if kind == "CashFlowStatement" else ()))
    for prefix in PREFIXES
}


def _heading_kind(text):
    # The singular source heading is accepted only inside this recovery path.
    return detect_statement_heading_type(text) or (
        "CashFlowStatement" if normalize_title(text) in CASH_TITLES else None)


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
        kinds = {COMPACT_TITLES.get(_glyphs(row.get("raw_text", "")).casefold())
                 for row in page_rows[:30]
                 if not detect_statement_heading_type(row.get("raw_text", ""))}
        kinds.discard(None)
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
            ids = tuple(dict.fromkeys(cell["table_id"] for cell in cells if cell.get("source_page") == page.page))
            partial.append(PartialExtractionIssue(
                code="statement_spacing_unresolved_page", section="Unclassified selected page",
                detail="A safe upright statement heading and unchanged line content could not be established. "
                       "This page is excluded from formatted statements and analytical mappings. "
                       "Original text and table candidates remain in raw output; review the source page.",
                pages=(page.page,), table_ids=ids))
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
