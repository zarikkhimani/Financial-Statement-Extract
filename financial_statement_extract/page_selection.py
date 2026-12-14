"""Lightweight page planning shared by the API, CLI and desktop preflight.

Manual preflight retains unknown pages. Automatic plans use detection.py.
"""
from __future__ import annotations

import re
from dataclasses import replace

from financial_statement_extract.models import PageSelectionReviewRequired, StatementPage, StatementPagePlan
from financial_statement_extract.detection import page_evidence

MANUAL_REVIEW_LIMIT = 50
PAGE_POLICIES = ("review", "exact", "suggested")


def strict_page_numbers(spec: str, count: int) -> list[int]:
    if spec.strip().lower() == "all":
        return list(range(1, count + 1))
    result = set()
    for part in spec.split(","):
        match = re.fullmatch(r"\s*(\d+)(?:\s*-\s*(\d+))?\s*", part)
        if not match:
            raise ValueError(f"Invalid PDF page selection: {part!r}.")
        start, end = int(match[1]), int(match[2] or match[1])
        if not 1 <= start <= end <= count:
            raise ValueError(f"PDF page range {part!r} is outside pages 1-{count} or reversed.")
        result.update(range(start, end + 1))
    return sorted(result)


def _blank(text: str, page: int) -> bool:
    # Only remove empty pages and standalone page-number/footer rules. Scans,
    # title pages and footnotes must never be discarded for low numeric density.
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    content = [line for line in lines if not re.fullmatch(r"[-–—_]+", line)]
    return not content or content == [str(page)]


def build_page_plan(source_path: str, rows: list[dict], requested: list[int], mode: str) -> StatementPagePlan:
    from financial_statement_extract.statement_spacing import compact_heading_kinds

    by_page = {page: [] for page in requested}
    for row in rows:
        page = row.get("source_page")
        if page in by_page:
            by_page[page].append(row)
    records = []
    current_type = ""
    current_title = ""
    previous = None
    in_disclosure = False
    for page, page_rows in by_page.items():
        if previous is not None and page != previous + 1:
            current_type = current_title = ""
            in_disclosure = False
        previous = page
        lines = [str(row.get("raw_text", "")) for row in page_rows]
        text = "\n".join(lines)
        unreadable = any(row.get("page_status") == "OCR_REQUIRED" for row in page_rows)
        page_data = page_evidence(page, text, unreadable)
        heading = next(iter(page_data.headings), None)
        if page_data.opens_statement_section:
            in_disclosure = False
        inferred = "" if in_disclosure else page_data.infer_owner(current_type)
        if heading:
            _, current_type, current_title = heading
        numeric = sum(bool(re.search(r"\d", line) and re.search(r"[A-Za-z]", line)) for line in lines)
        if unreadable or not page_rows:
            role, confidence, evidence = "unknown", 0.0, "No readable text; retained for review"
        elif not heading and _blank(text, page):
            role, confidence, evidence = "blank", 1.0, "Only a page number/footer rule or empty text"
        elif page_data.boundary:
            current_type = current_title = ""
            role, confidence, evidence = "supporting", 0.9, "Section boundary; retained in manual selection"
        elif heading:
            role = "data" if numeric >= 2 else "title"
            confidence, evidence = 0.9, "Source statement heading"
        elif current_type == "ScheduleOfInvestments" and page_data.schedule_explanation_only:
            records.append(StatementPage(page, "supporting", confidence=0.9,
                                         evidence=("Schedule footnote text without a holding table",)))
            continue
        elif compact_heading_kinds(lines):
            # Prefer the existing verification of the PDF glyphs and spacing to
            # guessing a section owner from either its body or a previous page.
            current_type = current_title = ""
            role, confidence, evidence = "unknown", 0.3, "Joined heading words require spacing verification"
        elif inferred:
            if inferred != current_type or page_data.inferred_title:
                current_type, current_title = inferred, page_data.inferred_title
            role, confidence, evidence = "data", 0.85, "Financial statement identified from table rows"
        else:
            role, confidence, evidence = "unknown", 0.3, "Continuation not yet confirmed; retained"
        kinds = tuple(dict.fromkeys(kind for _, kind, _ in page_data.headings)) if heading and current_type else ()
        records.append(StatementPage(page, role, current_type, current_title, confidence, (evidence,), kinds))
        if page_data.begins_disclosure:
            in_disclosure = True
            current_type = current_title = ""
    suggested = tuple(item.page for item in records if item.role != "blank")
    warnings = []
    if any(item.role == "unknown" for item in records):
        warnings.append("Some pages need classification; the suggestion retains them.")
    return StatementPagePlan(
        source_path, mode, tuple(requested), tuple(requested), suggested, tuple(records),
        mode == "manual" and len(requested) > MANUAL_REVIEW_LIMIT, tuple(warnings),
    )


def resolve_page_plan(plan: StatementPagePlan, policy: str) -> StatementPagePlan:
    if policy not in PAGE_POLICIES:
        raise ValueError(f"Unknown page policy: {policy!r}.")
    if plan.review_required and policy == "review":
        raise PageSelectionReviewRequired(plan)
    selected = plan.suggested_pages if policy == "suggested" else plan.requested_pages
    if not selected:
        raise ValueError("No pages remain in the suggested selection.")
    return replace(plan, selected_pages=selected, review_required=False)
