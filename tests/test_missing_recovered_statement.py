"""Saved workbooks and public outcomes for recovered statement headings."""

from contextlib import closing
import json
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile

from openpyxl import load_workbook
import pytest

from pdf_fixture import write_text_pdf
from scripts.regression_gate import layout_issues


# At 10 pt, -200 leaves a 2 pt gap. Only the spacing retry separates these headings.
INCOME_PAGE = b"""BT /F1 10 Tf 50 740 Td 20 TL
        (Example Company) Tj T*
        [(CONSOLIDATED) -200 (STATEMENTS) -200 (OF) -200 (OPERATIONS)] TJ T*
        (Year Ended December 31,) Tj T*
        (2026 2025) Tj T*
        (Revenue 300 250) Tj T*
        (Net income 30 20) Tj ET"""
CASH_HEADING = b"""BT /F1 10 Tf 50 740 Td
        [(CONSOLIDATED) -200 (STATEMENTS) -200 (OF) -200 (CASH) -200 (FLOWS)] TJ"""
CASH_PAGE = CASH_HEADING + br""" 20 TL T*
        (Year Ended December 31,) Tj T*
        (2026 2025) Tj T*
        (Net cash from operating activities 45 35) Tj T*
        (Net cash used in investing activities \(12\) 0) Tj ET"""
RAW_SHEETS = {"Stream", "PDFPlumber", "Experiential", "Lattice"}


@pytest.fixture
def missing_cash_flow_pdf(tmp_path):
    return write_text_pdf(tmp_path / "two-page.pdf", [INCOME_PAGE, CASH_HEADING + b" ET"])


def run_api(source, pages, output_dir):
    # Run the native PDF engines outside the shared Windows Tk test process.
    script = """
from dataclasses import asdict
import json
import sys
from financial_statement_extract import extract_filing
result, path = extract_filing(sys.argv[1], pages=sys.argv[2], page_policy="exact", output_dir=sys.argv[3])
print(json.dumps({
    "path": str(path),
    "headings": [(page.page, page.statement_type) for page in result.page_plan.pages],
    "statements": list(result.statements),
    "status": result.status,
    "issues": [asdict(issue) for issue in result.partial_issues],
    "review": result.partial_review_rows(),
    "raw_text": [(row["source_page"], row["raw_text"]) for row in result.raw_text_rows],
    "raw_tables": sorted({(cell["source_page"], cell["table_id"]) for cell in result.raw_table_cells}),
}))
"""
    return subprocess.run(
        [sys.executable, "-c", script, str(source), pages, str(output_dir)],
        capture_output=True, text=True, timeout=60,
    )


def run_cli(source, pages, output_dir):
    return subprocess.run(
        [sys.executable, "-m", "financial_statement_extract", str(source),
         "--pages", pages, "--page-policy", "exact", "--output-dir", str(output_dir)],
        capture_output=True, text=True, timeout=60,
    )


def printed_workbook(run, output_dir):
    files = list(output_dir.glob("*.xlsx"))
    assert len(files) == 1, (run.stdout, run.stderr)
    assert run.stdout.splitlines() == [str(files[0])]
    return files[0]


def assert_income_rows(book):
    income = book["Income Statement"].iter_rows(min_col=3, max_col=5, values_only=True)
    assert {(None, "2026", "2025"), ("Revenue", 300, 250), ("Net income", 30, 20)} <= set(income)


def assert_cash_rows(book):
    sheet_name, = set(book.sheetnames) - RAW_SHEETS - {"Income Statement", "Review"}
    rows = list(book[sheet_name].iter_rows(min_col=3, max_col=5, values_only=True))
    assert ("CONSOLIDATED STATEMENTS OF CASH FLOWS", None, None) in rows
    assert (None, "2026", "2025") in rows
    assert [row for row in rows if str(row[0]).startswith("Net cash")] == [
        ("Net cash from operating activities", 45, 35),
        ("Net cash used in investing activities", -12, 0),
    ]


def assert_partial_workbook(path, table_ids=(), *, usable_cash_page=None):
    with ZipFile(path) as archive:
        assert layout_issues(archive) == []
    with closing(load_workbook(path, read_only=True, data_only=True)) as book:
        assert RAW_SHEETS <= set(book.sheetnames)
        assert_income_rows(book)
        review = book["Review"]
        assert review["C4"].value.startswith("PARTIAL EXPORT")
        rows = list(review.iter_rows(min_col=3, max_col=6, values_only=True))
        checks = {row[:3] for row in rows}
        assert ("PASS", "Selected statement page coverage", "Page 1 / IncomeStatement") in checks
        assert ("FAIL", "Selected statement page coverage", "Page 2 / CashFlowStatement") in checks
        if usable_cash_page is None:
            assert set(book.sheetnames) == RAW_SHEETS | {"Income Statement", "Review"}
        else:
            assert_cash_rows(book)
            assert ("PASS", "Selected statement page coverage", f"Page {usable_cash_page} / CashFlowStatement") in checks
        issue, = [row for row in rows if row[0] == "PARTIAL"]
        assert issue[:3] == ("PARTIAL", "Partial extraction", "Cash Flow Statement; PDF pages 2")
        assert "CONSOLIDATED STATEMENTS OF CASH FLOWS" in issue[3]
        assert "no financial rows" in issue[3].lower()
        if table_ids:
            raw_lines = [" ".join(str(value) for value in row if value is not None)
                         for name in RAW_SHEETS for row in book[name].values]
            assert any("".join(line.split()) == "CONSOLIDATEDSTATEMENTSOFCASHFLOWS" for line in raw_lines)
            for table_id in table_ids:
                assert any(line.startswith(f"Table: {table_id} ") for line in raw_lines)
                assert table_id in issue[3]
        return issue[2], issue[3]


def test_api_reports_partial_when_recovered_cash_flow_has_no_rows(missing_cash_flow_pdf, tmp_path):
    output_dir = tmp_path / "api"
    run = run_api(missing_cash_flow_pdf, "1-2", output_dir)
    assert run.returncode == 0, run.stderr
    result = json.loads(run.stdout)
    assert result["headings"] == [[1, "IncomeStatement"], [2, "CashFlowStatement"]]
    assert result["statements"] == ["IncomeStatement"]
    assert result["status"] == "partial"
    issue, = result["issues"]
    assert (issue["code"], issue["section"], issue["pages"]) == (
        "statement_spacing_missing_rows", "Cash Flow Statement", [2])
    assert [2, "CONSOLIDATEDSTATEMENTSOFCASHFLOWS"] in result["raw_text"]
    assert set(issue["table_ids"]) == {table_id for page, table_id in result["raw_tables"] if page == 2}
    path = Path(result["path"])
    assert path.parent == output_dir
    scope, detail = assert_partial_workbook(path, issue["table_ids"])
    assert result["review"] == [dict(Status="PARTIAL", Check="Partial extraction", Scope=scope, Detail=detail)]


def assert_partial_cli(run, output_dir, *, usable_cash_page=None):
    assert run.returncode == 3, run.stderr
    scope, detail = assert_partial_workbook(printed_workbook(run, output_dir), usable_cash_page=usable_cash_page)
    assert "PARTIAL: Workbook saved" in run.stderr
    reported = [line for line in run.stderr.splitlines() if "; PDF pages " in line]
    assert reported == [f"{scope}: {detail}"]


def test_cli_saves_income_and_exits_partial_when_cash_flow_is_missing(missing_cash_flow_pdf, tmp_path):
    output_dir = tmp_path / "cli"
    assert_partial_cli(run_cli(missing_cash_flow_pdf, "1-2", output_dir), output_dir)


def test_missing_cash_flow_page_preserves_rows_from_its_next_page(tmp_path):
    source = write_text_pdf(tmp_path / "continued.pdf", [INCOME_PAGE, CASH_HEADING + b" ET", CASH_PAGE])
    output_dir = tmp_path / "cli"
    assert_partial_cli(run_cli(source, "1-3", output_dir), output_dir, usable_cash_page=3)


@pytest.mark.parametrize(("pages", "cash_page", "expected"), [
    pytest.param("1", CASH_HEADING + b" ET", {"IncomeStatement"}, id="unselected-empty-page"),
    pytest.param("1-2", CASH_PAGE, {"IncomeStatement", "CashFlowStatement"}, id="both-statements-recovered"),
])
def test_recovery_completes_when_all_selected_statements_have_rows(tmp_path, pages, cash_page, expected):
    source = write_text_pdf(tmp_path / "selection.pdf", [INCOME_PAGE, cash_page])
    api = run_api(source, pages, tmp_path / "api")
    assert api.returncode == 0, api.stderr
    result = json.loads(api.stdout)
    assert result["status"] == "completed" and result["issues"] == result["review"] == []
    assert set(result["statements"]) == expected

    cli = run_cli(source, pages, tmp_path / "cli")
    assert cli.returncode == 0, cli.stderr
    assert "PARTIAL" not in cli.stderr
    for path in (Path(result["path"]), printed_workbook(cli, tmp_path / "cli")):
        with closing(load_workbook(path, read_only=True, data_only=True)) as book:
            assert_income_rows(book)
            review = book["Review"]
            assert not review["C4"].value.startswith("PARTIAL")
            rows = list(review.iter_rows(min_col=3, max_col=5, values_only=True))
            assert all(status != "PARTIAL" for status, _, _ in rows)
            assert {(status, scope) for status, check, scope in rows if check == "Selected statement page coverage"} == {
                ("PASS", f"Page {page} / {kind}") for page, kind in result["headings"]}
            if "CashFlowStatement" in expected:
                assert_cash_rows(book)
            else:
                assert set(book.sheetnames) == RAW_SHEETS | {"Income Statement", "Review"}


def assert_failed_extraction(source, pages, output_dir, exception, message):
    api = run_api(source, pages, output_dir)
    assert api.returncode != 0 and not api.stdout
    assert f"{exception}:" in api.stderr and message in api.stderr
    cli = run_cli(source, pages, output_dir)
    assert cli.returncode == 2 and not cli.stdout
    assert message in cli.stderr and "PARTIAL:" not in cli.stderr
    assert not list(source.parent.rglob("*.xlsx"))


def test_only_a_recovered_heading_fails_without_a_workbook(missing_cash_flow_pdf, tmp_path):
    assert_failed_extraction(missing_cash_flow_pdf, "2", tmp_path / "output",
                             "ValueError", "No financial statements were extracted")


def test_write_error_remains_a_failure_on_a_partial_extraction(missing_cash_flow_pdf, tmp_path):
    occupied = tmp_path / "occupied-output"
    occupied.write_bytes(b"existing file")
    assert_failed_extraction(missing_cash_flow_pdf, "1-2", occupied, "FileExistsError", occupied.name)
    assert occupied.read_bytes() == b"existing file"
