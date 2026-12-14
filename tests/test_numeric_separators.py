from openpyxl import load_workbook
import pandas as pd
import pytest

from financial_statement_extract.excel_writer import write_extraction_workbook
from financial_statement_extract import extract_filing
from financial_statement_extract.detection import financial_rows
from financial_statement_extract.table_layout import grid_has_data
from financial_statement_extract.normalization import parse_numeric_token
from financial_statement_extract.pipeline import parse_text_to_result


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


@pytest.mark.parametrize(("amount", "expected_status", "expected_value"), [
    pytest.param("1.250,50", "PARSE_ERROR", None, id="unsupported-separators"),
    pytest.param("1,250.50", "NUMERIC", 1250.50, id="supported-separators"),
])
def test_html_note_column_and_blank_period_keep_revenue_under_its_year(tmp_path, amount, expected_status, expected_value):
    source = tmp_path / "income-with-notes.htm"
    source.write_text(f"""<h2>Statements of Income</h2><table>
<tr><th>Years ended December 31</th><th>Note</th><th>2025</th><th>2024</th></tr>
<tr><td>Revenue</td><td>7</td><td>{amount}</td><td></td></tr>
<tr><td>Net income</td><td></td><td>30</td><td>25</td></tr></table>""", encoding="utf-8")

    result, _ = extract_filing(source, output_dir=tmp_path)
    source_table, = result.statement_tables
    assert source_table["rows"][:2] == [
        ["Years ended December 31", "Note", "2025", "2024"],
        ["Revenue", "7", amount, ""],
    ]
    revenue_cells = [
        (cell["period"], cell["raw_value"], cell["parse_status"], cell["parsed_value"])
        for cell in result.parsed_cells if cell["raw_item"] == "Revenue"
    ]
    assert revenue_cells == [
        ("2025", amount, expected_status, expected_value),
        ("2024", "", "BLANK", None),
    ]
    income = result.statements["IncomeStatement"]
    assert income.loc[income["RawItem"] == "Revenue", "Note"].tolist() == ["7"]
    warning_scopes = [row["Scope"] for row in result.financial_audit_rows
                      if row["Check"] == "Numeric parsing" and row["Status"] == "WARN"]
    assert warning_scopes == (["IncomeStatement: Revenue / 2025"] if expected_status == "PARSE_ERROR" else [])


def test_html_additional_table_uses_its_own_years_and_note_column(tmp_path):
    source = tmp_path / "two-income-tables.htm"
    source.write_text("""<h2>Statements of Income</h2><p>Year ended December 31, 2025</p>
<table><tr><th></th><th>Note</th><th>2024</th><th>2025</th></tr>
<tr><td>Revenue</td><td>7</td><td>2023</td><td>2022</td></tr>
<tr><td>Net income</td><td></td><td>60</td><td>50</td></tr></table>
<table><tr><th>Description</th><th>2025</th><th>2024</th><th>2023</th><th>Notes</th></tr>
<tr><td>Cost of sales</td><td>35</td><td>40</td><td>45</td><td>8(a)</td></tr>
<tr><td>Operating expenses</td><td>10</td><td>12</td><td>15</td><td></td></tr></table>""", encoding="utf-8")

    result, _ = extract_filing(source, output_dir=tmp_path)
    income = result.statements["IncomeStatement"]
    first, second = result.statement_tables
    assert first["rows"][0] == ["", "Note", "2024", "2025"]
    assert second["rows"][0] == ["Description", "2025", "2024", "2023", "Notes"]
    assert income.attrs["period_labels"] == ["2024", "2025", "2023"]
    assert income.set_index("RawItem").loc["Cost of sales", "Note"] == "8(a)"
    assert [(c["period"], c["parsed_value"]) for c in result.parsed_cells if c["raw_item"] == "Revenue"] == [
        ("2024", 2023), ("2025", 2022),
    ]
    assert [(c["period"], c["parsed_value"]) for c in result.parsed_cells if c["raw_item"] == "Cost of sales"] == [
        ("2025", 35), ("2024", 40), ("2023", 45),
    ]


def test_html_period_cells_preserve_a_missing_marker_and_reject_two_printed_amounts(tmp_path):
    source = tmp_path / "period-cells.htm"
    source.write_text("""<h2>Statements of Income</h2><table>
<tr><th>Description</th><th>Note</th><th></th><th>2025</th><th>2024</th></tr>
<tr><td>Revenue</td><td>7</td><td></td><td>10<br>20</td><td>7</td></tr>
<tr><td>Cost of sales</td><td>8</td><td>$</td><td>N/A</td><td>15</td></tr></table>""", encoding="utf-8")

    result, _ = extract_filing(source, output_dir=tmp_path)
    assert [(c["raw_value"], c["parse_status"], c["parsed_value"]) for c in result.parsed_cells] == [
        ("10 20", "PARSE_ERROR", None), ("7", "NUMERIC", 7),
        ("N/A", "NA", None), ("15", "NUMERIC", 15),
    ]
    stacked, = (c for c in result.normalized_table_cells if c["raw_text"] == "10 20")
    assert (stacked["parse_status"], stacked["parsed_value"]) == ("PARSE_ERROR", None)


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
