from openpyxl import load_workbook
import pandas as pd
import pytest

from excel_writer import write_extraction_workbook
from financial_statement_extract import extract_filing
from financial_statement_extract.detection import financial_rows
from financial_statement_extract.table_layout import grid_has_data
from normalization import parse_numeric_token
from pipeline import parse_text_to_result


@pytest.mark.parametrize("source", [
    "1.250,50", "1250,50", "1.234.567,89", "12,34,567", "1,,250", "1,25.50",
    "12,", ",50", "1.234.567", "1\u202f250,50", "(€1.250,50)", "12,50%", "1,25x",
])
def test_unsupported_separators_preserve_source_without_a_numeric_value(source):
    token = parse_numeric_token(source)
    assert (token.raw_text, token.status, token.value) == (source, "PARSE_ERROR", None)
    assert token.unsupported_separators


@pytest.mark.parametrize(("source", "retain_grid"), [
    ("49.2 \n49.2", False), ("10.47 6.75", False), ("16,649,534\n1,427,950", True),
    ("9,680\n0.4\n9,711", True), ("$\n$ 3,865,956\n221.15%", True),
])
def test_stacked_amounts_stay_literal_and_preserve_existing_source_grid_coverage(source, retain_grid):
    token = parse_numeric_token(source)
    assert (token.status, token.value, token.is_numeric_candidate) == ("PARSE_ERROR", None, False)
    assert grid_has_data({"rows": [["Portfolio investment", source]]}) is retain_grid


@pytest.mark.parametrize(("source", "status", "value"), [
    ("1,250.50", "NUMERIC", 1250.50), ("(1,250.50)", "NUMERIC", -1250.50),
    ("($1,234,567.00)", "NUMERIC", -1234567), ("1,250", "NUMERIC", 1250),
    ("1.250", "NUMERIC", 1.25), ("12.50%", "NUMERIC", 0.125), ("0", "NUMERIC", 0),
    ("-", "DASH", None), ("N/A", "NA", None),
])
def test_supported_numbers_and_missing_markers(source, status, value):
    token = parse_numeric_token(source)
    assert (token.raw_text, token.status, token.value) == (source, status, value)


@pytest.mark.parametrize("source_type", ["html", "parsed_text"])
def test_separator_errors_keep_their_rows_and_periods_through_export(tmp_path, source_type):
    rows = [
        ("Revenue", "1.250,50", "1,250.50"),
        ("Cost of sales", "(1,250.50)", "N/A"),
        ("Other income", "-", "12,50"),
        ("Other income", "12,34,567", "9,25"),
    ]
    if source_type == "html":
        source = tmp_path / "example.html"
        body = "".join("<tr>" + "".join(f"<td>{v}</td>" for v in row) + "</tr>" for row in rows)
        source.write_text("<h2>Statements of Income</h2><table><tr><th>Years ended December 31</th>"
                          f"<th>2026</th><th>2025</th></tr>{body}</table>", encoding="utf-8")
        result, output = extract_filing(source, output_dir=tmp_path)
        normalized = {c["raw_text"]: c for c in result.normalized_table_cells}
        for raw in ("1.250,50", "12,50", "12,34,567", "9,25"):
            assert (normalized[raw]["parse_status"], normalized[raw]["parsed_value"]) == ("PARSE_ERROR", None)
    else:
        text = "Statements of Income\nYears ended December 31, 2026 2025\n"
        result = parse_text_to_result(text + "\n".join(" ".join(row) for row in rows))
        output = write_extraction_workbook(result, tmp_path / "example.xlsx")

    frame = result.statements["IncomeStatement"]
    data = frame.loc[frame.RowType == "Data"]
    assert list(data.RawItem) == [row[0] for row in rows]
    assert pd.isna(data.iloc[0]["2026"])
    assert data.iloc[0]["2025"] == 1250.5
    expected_statuses = ["PARSE_ERROR", "NUMERIC", "NUMERIC", "NA", "DASH", "PARSE_ERROR", "PARSE_ERROR", "PARSE_ERROR"]
    assert [c["parse_status"] for c in result.parsed_cells] == expected_statuses
    assert [c["parsed_value"] for c in result.parsed_cells] == [None, 1250.5, -1250.5, None, None, None, None, None]
    assert [c["raw_value"] for c in result.parsed_cells] == [v for row in rows for v in row[1:]]

    book = load_workbook(output, read_only=True)
    try:
        saved = [r[2:5] for r in book.worksheets[0].values if r[2] in {row[0] for row in rows}]
        assert saved == [
            ("Revenue", "1.250,50", 1250.5),
            ("Cost of sales", -1250.5, "N/A" if source_type == "html" else None),
            ("Other income", "-" if source_type == "html" else None, "12,50"),
            ("Other income", "12,34,567", "9,25"),
        ]
        review = [r[4:6] for r in book["Review"].values if r[2:4] == ("WARN", "Numeric parsing")]
        for label, period, source in [("Revenue", "2026", "1.250,50"), ("Other income", "2025", "12,50"),
                                      ("Other income", "2026", "12,34,567"), ("Other income", "2025", "9,25")]:
            assert any(label in scope and period in scope and source in detail for scope, detail in review)
    finally:
        book.close()


def test_html_cell_boundary_preserves_grouped_text_and_a_blank_period(tmp_path):
    source = tmp_path / "cell-boundaries.htm"
    source.write_text("""<h2>Statements of Income</h2><table>
<tr><th>Years ended December 31</th><th>2026</th><th>2025</th></tr>
<tr><td>Class 1</td><td>1 250,50</td><td></td></tr>
<tr><td>Net income</td><td>25</td><td>20</td></tr></table>""", encoding="utf-8")
    result, output = extract_filing(source, output_dir=tmp_path)
    rejected, blank = (c for c in result.parsed_cells if c["raw_item"] == "Class 1")
    assert (rejected["period"], rejected["raw_value"], rejected["parse_status"]) == ("2026", "1 250,50", "PARSE_ERROR")
    assert (blank["period"], blank["parse_status"], blank["parsed_value"]) == ("2025", "BLANK", None)
    assert all(r["Check"] != "Period-count alignment" for r in result.extraction_audit_rows)
    book = load_workbook(output, read_only=True)
    try:
        assert any(r[2:5] == ("Class 1", "1 250,50", None) for r in book.worksheets[0].values)
    finally:
        book.close()


def test_html_spacer_columns_preserve_both_periods(tmp_path):
    source = tmp_path / "spacers.htm"
    source.write_text("""<h2>Statements of Income</h2><table>
<tr><th>Years ended December 31</th><th></th><th>2026</th><th></th><th>2025</th></tr>
<tr><td>Revenue</td><td></td><td>1.250,50</td><td></td><td>20</td></tr>
<tr><td>Net income</td><td></td><td>15</td><td></td><td>10</td></tr></table>""", encoding="utf-8")
    result, _ = extract_filing(source, output_dir=tmp_path)
    rejected, valid = (cell for cell in result.parsed_cells if cell["raw_item"] == "Revenue")
    assert (rejected["period"], rejected["raw_value"], rejected["parse_status"]) == ("2026", "1.250,50", "PARSE_ERROR")
    assert (valid["period"], valid["parsed_value"]) == ("2025", 20)


def test_source_grid_with_only_rejected_amounts_reports_the_location(tmp_path):
    source = tmp_path / "equity.htm"
    source.write_text("""<h2>Statements of Stockholders' Equity</h2><table>
<tr><th></th><th>Capital</th><th>Retained earnings</th></tr>
<tr><td>Opening balance</td><td>1.250,50</td><td>2.300,25</td></tr>
<tr><td>Closing balance</td><td>1.255,55</td><td>2.310,25</td></tr></table>""", encoding="utf-8")
    result, output = extract_filing(source, output_dir=tmp_path)
    assert not result.parsed_cells  # Equity components are taken directly from the grid.
    check = next(r for r in result.extraction_audit_rows if r["Check"] == "Numeric parse errors")
    assert check["Status"] == "NOT_TESTED"
    book = load_workbook(output, read_only=True)
    try:
        assert any(r[2:5] == ("Opening balance", "1.250,50", "2.300,25") for r in book.worksheets[0].values)
        warning, = (r for r in book["Review"].values if r[2:4] == ("WARN", "Numeric separators"))
        assert warning[4] == "HTML_0001"
        assert "row 2, column 2" in warning[5] and "1.250,50" in warning[5]
    finally:
        book.close()


def test_pdf_page_detection_retains_rows_with_only_unsupported_amounts():
    line = "Revenue 1.250,50 1.280,75"
    assert financial_rows(line) == [line]
