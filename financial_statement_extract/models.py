from __future__ import annotations

from dataclasses import dataclass, asdict, field
from typing import Optional


@dataclass(frozen=True)
class ParsedToken:
    raw_text: str
    normalized_text: str
    value: Optional[float]
    status: str
    currency: str = ""
    is_percent: bool = False
    is_ratio: bool = False
    precision: Optional[int] = None
    unsupported_separators: bool = False

    @property
    def is_numeric_candidate(self) -> bool:
        """A source amount can occupy a column even when its separators prevent conversion."""
        return self.status == "NUMERIC" or self.unsupported_separators

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class MappingResult:
    raw_item: str
    standard_item: str
    category: str
    subcategory: str
    confidence: float
    rule: str
    internal_id: str = ""
    analytical_family: str = ""
    relationship: str = "unmapped"

    @property
    def is_mapped(self) -> bool:
        return self.rule != "unmapped"


@dataclass(frozen=True)
class StatementPage:
    page: int
    role: str
    statement_type: str = ""
    source_title: str = ""
    confidence: float = 0.0
    evidence: tuple[str, ...] = ()
    statement_types: tuple[str, ...] = ()


@dataclass(frozen=True)
class StatementPagePlan:
    source_path: str
    detection_source: str
    requested_pages: tuple[int, ...]
    selected_pages: tuple[int, ...]
    suggested_pages: tuple[int, ...]
    pages: tuple[StatementPage, ...]
    review_required: bool = False
    warnings: tuple[str, ...] = ()
    include_investment_schedules: bool = True
    guidance_source: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


class PageSelectionReviewRequired(ValueError):
    def __init__(self, plan: StatementPagePlan):
        self.plan = plan
        super().__init__(
            f"Review the {len(plan.requested_pages)} selected PDF pages before extraction. "
            + (" ".join(plan.warnings) if plan.detection_source.startswith("auto") else
               "The suggested selection preserves schedules and removes only clearly blank/footer-only pages.")
        )


@dataclass(frozen=True)
class PartialExtractionIssue:
    """An explicitly unresolved section, distinct from ordinary audit warnings."""

    code: str
    section: str
    detail: str
    pages: tuple[int, ...] = ()
    table_ids: tuple[str, ...] = ()

    def __post_init__(self):
        for name in ("code", "section", "detail"):
            if not isinstance(getattr(self, name), str) or not getattr(self, name).strip():
                raise ValueError(f"Partial extraction requires a nonempty {name}")
        if (not isinstance(self.pages, tuple)
                or any(type(page) is not int or page < 1 for page in self.pages)
                or len(set(self.pages)) != len(self.pages)):
            raise ValueError("Partial extraction pages must be distinct positive PDF page numbers")
        if (not isinstance(self.table_ids, tuple)
                or any(not isinstance(value, str) or not value.strip() for value in self.table_ids)
                or len(set(self.table_ids)) != len(self.table_ids)):
            raise ValueError("Partial extraction table IDs must be distinct nonempty strings")

    @property
    def scope(self) -> str:
        pages = ", ".join(map(str, self.pages))
        return f"{self.section}; PDF pages {pages}" if pages else self.section

    def review_row(self) -> dict:
        detail = self.detail
        if self.table_ids:
            detail += " Source tables: " + ", ".join(self.table_ids) + "."
        return dict(Status="PARTIAL", Check="Partial extraction", Scope=self.scope, Detail=detail)


@dataclass
class ExtractionResult:
    metadata: dict
    raw_text_rows: list[dict]
    raw_table_cells: list[dict]
    normalized_table_cells: list[dict]
    extraction_audit_rows: list[dict]
    statements: dict
    parsed_cells: list[dict]
    financial_audit_rows: list[dict]
    unmapped_rows: list[dict]
    page_plan: StatementPagePlan | None = field(default=None)
    statement_tables: list[dict] = field(default_factory=list)
    experimental_raw_table_cells: list[dict] = field(default_factory=list)
    experimental_normalized_table_cells: list[dict] = field(default_factory=list)
    experimental_audit_rows: list[dict] = field(default_factory=list)
    pymupdf_comparison: dict = field(default_factory=dict)
    partial_issues: list[PartialExtractionIssue] = field(default_factory=list)

    @property
    def status(self) -> str:
        """Execution outcome only. Completed does not certify financial accuracy.

        Failed extraction raises an exception instead of returning a result.
        Recovery code must record explicit issues before publishing partial output.
        """
        self.partial_review_rows()  # Reject malformed issues rather than report a false outcome.
        return "partial" if self.partial_issues else "completed"

    def partial_review_rows(self) -> list[dict]:
        if not isinstance(self.partial_issues, list) or any(
                not isinstance(issue, PartialExtractionIssue) for issue in self.partial_issues):
            raise ValueError("Partial extraction issues must be PartialExtractionIssue records")
        if self.partial_issues and (self.page_plan is not None or self.metadata.get("input_type") == "PDF"):
            selected = set(self.page_plan.selected_pages) if self.page_plan is not None else None
            for issue in self.partial_issues:
                if not issue.pages or (selected is not None and not set(issue.pages) <= selected):
                    raise ValueError("Partial extraction must identify affected selected PDF pages")
        return [issue.review_row() for issue in self.partial_issues]
