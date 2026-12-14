"""An empty PDF result can recover whitespace without altering working exports."""
from copy import deepcopy

from openpyxl import load_workbook
import pytest

from financial_statement_extract import pipeline
from financial_statement_extract import extract_filing
from financial_statement_extract import statement_spacing as spacing
from financial_statement_extract.page_selection import build_page_plan
from financial_statement_extract.statements import parse_financial_statements
from test_schedule_recovery import cells_for, grid


INCOME = ["Example Company", "CONSOLIDATED STATEMENTS OF OPERATIONS", "(in millions)",
          "Year Ended December 31,", "2026 2025", "Revenue 300 250", "Net income 30 20"]


def text_rows(lines, page=1, *, compact=True):
    return [dict(source_page=page, line_no=i, raw_text=line.replace(" ", "") if compact else line,
                 machine_readable=True, page_status="TEXT_EXTRACTED") for i, line in enumerate(lines, 1)]


class FakePage:
    def __init__(self, lines, upright=True):
        self.lines = lines
        self.chars = [{"upright": upright}]

    def extract_text(self, *, x_tolerance):
        assert x_tolerance == 1
        return "\n".join(self.lines)


class FakePDF:
    def __init__(self, *pages):
        self.pages = pages

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def prepare(monkeypatch, rows, *pages, cells=()):
    plan = build_page_plan("synthetic.pdf", rows, list(range(1, len(pages) + 1)), "manual")
    monkeypatch.setattr(spacing.pdfplumber, "open", lambda _path: FakePDF(*pages))
    return spacing.prepare_statement_spacing_recovery("synthetic.pdf", rows, list(cells), plan)


def test_recovery_keeps_glyphs_line_numbers_original_rows_and_selected_scope(monkeypatch):
    rows = text_rows(INCOME) + text_rows(["Sideways unknown values 99 88"], 2)
    original = deepcopy(rows)
    cells = cells_for([grid("unknown", [["Unclassified", "99", "88"]], page=2)])
    recovered = prepare(monkeypatch, rows, FakePage(INCOME), FakePage([], upright=False), cells=cells)
    assert rows == original
    assert recovered.plan.selected_pages == recovered.plan.requested_pages == (1, 2)
    assert recovered.recovered_pages == {1}
    assert recovered.plan.pages[0].statement_type == "IncomeStatement"
    assert recovered.plan.pages[1].statement_type == ""
    assert recovered.plan.pages[1].statement_types == ()
    assert recovered.partial_issues[0].pages == (2,)
    assert recovered.partial_issues[0].table_ids == ("unknown",)
    for before, after in zip(rows, recovered.rows):
        assert before["line_no"] == after["line_no"]
        assert spacing._glyphs(before["raw_text"]) == spacing._glyphs(after["raw_text"])
    statements, parsed, _, _ = parse_financial_statements(recovered.rows)
    assert set(statements) == {"IncomeStatement"}
    assert statements["IncomeStatement"].attrs["period_labels"] == ["2026", "2025"]
    assert set(row["source_page"] for row in parsed) == {1}
    assert recovered.audit[0]["Check"] == "Statement text spacing recovery"


@pytest.mark.parametrize("lines,upright", [
    ([*INCOME[:-1], "Net income 31 20"], True),  # A changed amount is not whitespace recovery.
    ([*INCOME, "Extra row 1 2"], True),
    (INCOME, False),
    ([], True),
    ([line.replace(" ", "") for line in INCOME], True),
])
def test_changed_content_unreadable_rotated_or_unrecovered_text_is_rejected(monkeypatch, lines, upright):
    assert prepare(monkeypatch, text_rows(INCOME), FakePage(lines, upright)) is None


@pytest.mark.parametrize("heading", [
    "See the consolidated statements of operations for more information.",
    "CONSOLIDATED STATEMENTS OF OPERATIONS 20",
    "CONSOLIDATED STATEMENTS OF EQUITY",  # Component layout requires another workflow.
    "Unrecognized financial report",
])
def test_narrative_toc_and_unsupported_headings_do_not_open_pdf(monkeypatch, heading):
    rows = text_rows([heading, "2026 2025", "Value 10 20"])
    plan = build_page_plan("synthetic.pdf", rows, [1], "manual")

    def forbidden(_path):
        pytest.fail("No compact supported statement heading justified another PDF read")

    monkeypatch.setattr(spacing.pdfplumber, "open", forbidden)
    assert spacing.prepare_statement_spacing_recovery("synthetic.pdf", rows, [], plan) is None


def test_singular_cash_flow_heading_is_source_bound_without_global_alias_changes(monkeypatch):
    from financial_statement_extract.structure import detect_statement_heading_type

    title = "CONSOLIDATED STATEMENTS OF CASH FLOW"
    lines = ["Example Company", title, "Year Ended December 31,", "2026 2025",
             "Cash provided by operating activities 10 9"]
    recovered = prepare(monkeypatch, text_rows(lines), FakePage(lines))
    assert detect_statement_heading_type(title) is None
    assert recovered.plan.pages[0].statement_type == "CashFlowStatement"
    frame = parse_financial_statements(recovered.rows)[0]["CashFlowStatement"]
    assert frame.attrs["statement_title"] == title
    assert list(frame["2026"]) == [10]


def test_pdf_read_errors_are_not_suppressed(monkeypatch):
    rows = text_rows(INCOME)
    plan = build_page_plan("synthetic.pdf", rows, [1], "manual")

    def broken(_path):
        raise ValueError("Unexpected PDF error")

    monkeypatch.setattr(spacing.pdfplumber, "open", broken)
    with pytest.raises(ValueError, match="Unexpected PDF error"):
        spacing.prepare_statement_spacing_recovery("synthetic.pdf", rows, [], plan)


def fake_pipeline(tmp_path, monkeypatch, *, compact=True):
    source = tmp_path / "synthetic.pdf"
    source.write_bytes(b"Synthetic source; table extraction is stubbed")
    rows = text_rows(INCOME, compact=compact) + text_rows(["Sideways unknown values 99 88"], 2)
    raw = cells_for([grid("income", [["Revenue", "300", "250"], ["Net income", "30", "20"]], page=1),
                     grid("unknown", [["Unclassified", "99", "88"]], page=2)])
    for cell in raw:
        cell.update(statement_type_hint="", source_title="")
    monkeypatch.setattr(pipeline, "get_page_count", lambda _path: 2)
    monkeypatch.setattr(pipeline, "get_pdf_document_type", lambda _path: "10K")
    monkeypatch.setattr(pipeline, "extract_page_text_pdfplumber", lambda *_args: (deepcopy(rows), []))
    monkeypatch.setattr(pipeline, "extract_tables_pdfplumber", lambda *_args: ([], [], []))
    monkeypatch.setattr(pipeline, "extract_tables_pdfplumber_experimental", lambda *_args: ([], [], []))
    monkeypatch.setattr(pipeline, "extract_tables_camelot", lambda *_args: (deepcopy(raw), deepcopy(raw), []))
    monkeypatch.setattr(spacing.pdfplumber, "open", lambda _path: FakePDF(FakePage(INCOME), FakePage([], False)))
    return source, rows, raw


def test_empty_result_retries_without_raw_changes_or_unclassified_page_leakage(tmp_path, monkeypatch):
    source, rows, raw = fake_pipeline(tmp_path, monkeypatch)
    result, path = extract_filing(source, pages="1-2", page_policy="exact", output_dir=tmp_path / "recovered")
    assert result.status == "partial"
    assert result.raw_text_rows == rows
    assert result.raw_table_cells == result.normalized_table_cells == raw
    assert set(result.statements) == {"IncomeStatement"}
    assert {row["source_page"] for row in result.parsed_cells} == {1}
    assert {table["source_page"] for table in result.statement_tables} == {1}
    book = load_workbook(path)
    try:
        assert book["Review"]["C4"].value == "PARTIAL EXPORT; source review required"
        values = {cell.value for row in book["Income Statement"] for cell in row}
        assert {"Revenue", "Net income", 300, 250, 30, 20} <= values
        assert "Unclassified" not in values
        assert "Unclassified" in {cell.value for row in book["Stream"] for cell in row}
    finally:
        book.close()


def test_working_extraction_does_not_call_recovery(tmp_path, monkeypatch):
    source, _, _ = fake_pipeline(tmp_path, monkeypatch, compact=False)

    def forbidden(*args):
        pytest.fail("A working extraction must not use spacing recovery")

    monkeypatch.setattr(spacing, "prepare_statement_spacing_recovery", forbidden)
    result, path = extract_filing(source, pages="1", output_dir=tmp_path)
    assert path.is_file() and result.status == "completed"


def test_unrecovered_input_still_fails_without_workbook(tmp_path, monkeypatch):
    source, _, _ = fake_pipeline(tmp_path, monkeypatch)
    monkeypatch.setattr(spacing.pdfplumber, "open", lambda _path: FakePDF(FakePage([], False), FakePage([], False)))
    with pytest.raises(ValueError, match="No financial statements were extracted"):
        extract_filing(source, pages="1-2", output_dir=tmp_path)
    assert not list(tmp_path.glob("*.xlsx"))


def test_existing_geometry_recovery_finishes_before_spacing_retry(tmp_path, monkeypatch):
    from financial_statement_extract import balance_layout

    source, _, _ = fake_pipeline(tmp_path, monkeypatch)
    original_frame = parse_financial_statements(text_rows(INCOME, compact=False))[0]["IncomeStatement"]

    def existing_geometry(_path, tables, statements, _plan):
        assert not statements
        statements["IncomeStatement"] = original_frame
        return tables, []

    def forbidden(*args):
        pytest.fail("Existing geometry recovery already produced a usable statement")

    monkeypatch.setattr(balance_layout, "recover_pdf_balance_tables", existing_geometry)
    monkeypatch.setattr(spacing, "prepare_statement_spacing_recovery", forbidden)
    result, path = extract_filing(source, pages="1", output_dir=tmp_path)
    assert path.is_file() and result.status == "completed"
    assert result.statements["IncomeStatement"] is original_frame


def test_incomplete_balance_is_partial_even_when_text_parser_has_equity(monkeypatch):
    import pandas as pd

    lines = ["Example Company", "CONSOLIDATED BALANCE SHEETS", "December 31, 2026 December 31, 2025",
             "Assets", "Cash 10 8", "Liabilities", "Debt 4 3", "Equity", "Stock 6 5", "See accompanying Notes"]
    recovery = prepare(monkeypatch, text_rows(lines), FakePage(lines))
    frame = pd.DataFrame()
    frame.attrs["source_tables"] = [dict(table_id="truncated", source_page=1,
                                        rows=[["Assets"], ["Cash", "10", "8"], ["Liabilities"], ["Debt", "4", "3"]])]
    audit, partial = spacing.audit_recovered_balance(recovery, {"BalanceSheet": frame})
    assert audit[0]["Status"] == "FAIL"
    assert partial[0].section == "Balance Sheet" and partial[0].pages == (1,)
    assert "equity/net assets" in partial[0].detail
    frame.attrs["source_tables"][0]["rows"].extend([["Equity"], ["Stock", "6", "5"]])
    audit, partial = spacing.audit_recovered_balance(recovery, {"BalanceSheet": frame})
    assert audit[0]["Status"] == "PASS" and partial == []


def test_missing_balance_grid_is_not_reported_complete(monkeypatch):
    lines = ["Example Company", "CONSOLIDATED BALANCE SHEETS", "2026 2025", "Assets", "Cash 10 8"]
    recovery = prepare(monkeypatch, text_rows(lines), FakePage(lines))
    audit, partial = spacing.audit_recovered_balance(recovery, {})
    assert audit[0]["Status"] == "FAIL" and partial[0].table_ids == ()


def test_missing_cash_flow_page_is_scoped_to_its_displayed_grid(monkeypatch):
    lines = ["CONSOLIDATED STATEMENTS OF CASH FLOWS", "Year Ended December 31,", "2026 2025",
             "Net cash from operating activities 10 9"]
    rows = text_rows(lines) + text_rows(lines, page=2)
    recovery = prepare(monkeypatch, rows, FakePage(lines), FakePage(lines))
    statements = parse_financial_statements(recovery.rows)[0]
    cash = statements["CashFlowStatement"]
    assert set(cash["SourcePage"]) == {1, 2}
    header = ["Year ended December 31,", "2026", "2025"]
    cash.attrs["source_tables"] = [
        dict(table_id="first", source_page=1, rows=[header, ["December 31,", "2026", "2025"]]),
        dict(table_id="second", source_page=2, rows=[header, ["Net cash from operating activities", "-", "N/A"]]),
    ]
    cells = [dict(table_id="first", source_page=1)] * 2 + [dict(table_id="second", source_page=2)]
    coverage, _, partial = spacing.reconcile_recovered_statements(recovery, statements, cells)
    assert statements["CashFlowStatement"] is cash
    assert coverage == {(1, "CashFlowStatement"): False, (2, "CashFlowStatement"): True}
    assert [(issue.section, issue.pages, issue.table_ids) for issue in partial] == [
        ("Cash Flow Statement", (1,), ("first",))]


def test_income_grid_without_parsed_periods_preserves_usable_cash_flow(monkeypatch):
    import pandas as pd

    income = ["CONSOLIDATED STATEMENTS OF OPERATIONS"]
    cash = ["CONSOLIDATED STATEMENTS OF CASH FLOWS", "Year Ended December 31,", "2026 2025",
            "Net cash from operating activities 10 9"]
    rows = text_rows(income) + text_rows(cash, page=2)
    recovery = prepare(monkeypatch, rows, FakePage(income), FakePage(cash))
    statements = parse_financial_statements(recovery.rows)[0]
    income_grid = dict(table_id="income", source_page=1, rows=[["Revenue", "300", "250"]])
    income_frame = pd.DataFrame([{"RawItem": "Revenue", "RowType": "Data"}])
    income_frame.attrs.update(source_tables=[income_grid], period_labels=[])
    statements["IncomeStatement"] = income_frame
    coverage, _, partial = spacing.reconcile_recovered_statements(recovery, statements, [])
    assert set(statements) == {"CashFlowStatement"}
    assert coverage == {(1, "IncomeStatement"): False, (2, "CashFlowStatement"): True}
    assert [(issue.section, issue.pages) for issue in partial] == [("Income Statement", (1,))]
