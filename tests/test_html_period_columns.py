from contextlib import closing
from zipfile import ZipFile

from openpyxl import load_workbook
import pytest

from financial_statement_extract import extract_filing
from scripts.regression_gate import layout_issues


def extract_income(tmp_path, table):
    source = tmp_path / "income.htm"
    source.write_text('<meta charset="utf-8"><h2>Statements of Income</h2>' + table, encoding="utf-8")
    return extract_filing(source, output_dir=tmp_path)


def amounts(result, label):
    return [(cell["period"], cell["raw_value"], cell["parse_status"], cell["parsed_value"])
            for cell in result.parsed_cells if cell["raw_item"] == label]


def alignment_warnings(result):
    return [row for row in result.extraction_audit_rows
            if row["Check"] == "HTML reporting-period alignment" and row["Status"] == "WARN"]


@pytest.mark.parametrize("blank", [0, 1, 2], ids=["first-year-blank", "middle-year-blank", "last-year-blank"])
def test_spanning_years_keep_blanks_zero_and_currency_in_place(tmp_path, blank):
    years = ["2025", "2024", "2023"]
    printed = ["0", "(1,250.50)"]
    printed.insert(blank, "")
    body = "".join(f"<td>$</td><td></td><td>{value}</td>" for value in printed)
    result, output = extract_income(tmp_path, f"""<table><thead>
<tr><th rowspan="2">Description</th><th rowspan="2">Note</th><th colspan="9">Years ended December 31</th></tr>
<tr><th colspan="3">2025</th><th colspan="3">2024</th><th colspan="3">2023</th></tr></thead>
<tr><td>Revenue</td><td>7</td>{body}</tr></table>""")
    expected = [("$ 0", "NUMERIC", 0), ("$ (1,250.50)", "NUMERIC", -1250.5)]
    expected.insert(blank, ("", "BLANK", None))
    assert amounts(result, "Revenue") == [(year, *value) for year, value in zip(years, expected)]
    assert result.statements["IncomeStatement"].set_index("RawItem").loc["Revenue", "Note"] == "7"
    assert not alignment_warnings(result)
    with ZipFile(output) as archive:
        assert layout_issues(archive) == []


def test_ambiguous_amounts_are_withheld_only_in_the_affected_year(tmp_path):
    result, output = extract_income(tmp_path, """<table>
<tr><th>Description</th><th>Notes</th><th colspan="2">2025</th><th colspan="2">2024</th></tr>
<tr><td>Revenue</td><td>7</td><td>30</td><td>40</td><td>$</td><td>0</td></tr>
<tr><td>Net income</td><td>9</td><td>$</td><td>12</td><td></td><td>9</td></tr></table>""")
    assert amounts(result, "Revenue") == [("2024", "$ 0", "NUMERIC", 0)]
    assert amounts(result, "Net income") == [("2025", "$ 12", "NUMERIC", 12), ("2024", "9", "NUMERIC", 9)]
    warning, = alignment_warnings(result)
    assert warning["Scope"] == "HTML_0001 row 2"
    assert "Revenue" in warning["Detail"] and "2025" in warning["Detail"]
    with closing(load_workbook(output, read_only=True)) as book:
        assert any(row[2:8] == ("Revenue", 7, 30, 40, "$", 0) for row in book.worksheets[0].values)
        assert any(row[2:6] == ("WARN", warning["Check"], warning["Scope"], warning["Detail"])
                   for row in book["Review"].values)


def test_a_body_cell_crossing_years_cannot_supply_either_year(tmp_path):
    result, _ = extract_income(tmp_path, """<table>
<tr><th>Description</th><th>Note</th><th>2025</th><th>2024</th><th>2023</th></tr>
<tr><td>Revenue</td><td>7</td><td colspan="2">90</td><td>45</td></tr>
<tr><td>Net income</td><td></td><td>12</td><td>11</td><td>10</td></tr></table>""")
    assert amounts(result, "Revenue") == [("2023", "45", "NUMERIC", 45)]
    warning, = alignment_warnings(result)
    assert warning["Scope"] == "HTML_0001 row 2"
    assert "2025" in warning["Detail"] and "2024" in warning["Detail"]


@pytest.mark.parametrize("heading", [
    '<th colspan="2">2025 and 2024</th>',
    '<th>2025</th><th>2025</th>',
    '<th colspan="2">Years ended December 31</th>',
])
def test_unresolved_headers_never_parse_note_numbers_or_borrow_another_tables_years(tmp_path, heading):
    result, output = extract_income(tmp_path, f"""<table>
<tr><th>Description</th><th>Note</th><th>2025</th><th>2024</th></tr>
<tr><td>Net income</td><td>6</td><td>12</td><td>11</td></tr></table>
<table><tr><th>Description</th><th>Note</th>{heading}</tr>
<tr><td>Revenue</td><td>7</td><td>80</td><td></td></tr></table>""")
    assert amounts(result, "Revenue") == []
    assert len(amounts(result, "Net income")) == 2
    warning, = alignment_warnings(result)
    assert warning["Scope"] == "HTML_0002 row 2" and "Revenue" in warning["Detail"]
    assert result.statement_tables[1]["rows"][1] == ["Revenue", "7", "80", ""]
    with closing(load_workbook(output, read_only=True)) as book:
        assert any(row[2:6] == ("Revenue", 7, 80, None) for row in book.worksheets[0].values)


def test_rowspanned_year_and_unequal_interim_groups_own_their_columns(tmp_path):
    result, _ = extract_income(tmp_path, """<table><thead>
<tr><th rowspan="3">Note</th><th rowspan="3">Description</th><th>Three Months Ended June 30</th>
<th colspan="2">Six Months Ended June 30</th><th rowspan="3">Change</th></tr>
<tr><th rowspan="2">2025</th><th colspan="2">Years presented</th></tr>
<tr><th>2025</th><th>2024</th></tr></thead>
<tr><td>7</td><td>Revenue</td><td>20</td><td>40</td><td>36</td><td>4</td></tr></table>""")
    assert [(period, value) for period, _, _, value in amounts(result, "Revenue")] == [
        ("Three Months Ended June 30, 2025", 20), ("Six Months Ended June 30, 2025", 40),
        ("Six Months Ended June 30, 2024", 36),
    ]
    assert not alignment_warnings(result)


def test_unheaded_number_under_a_table_title_stays_on_the_statement(tmp_path):
    result, output = extract_income(tmp_path, """<table>
<tr><th colspan="4">Statements of Income</th></tr>
<tr><th>Description</th><th></th><th>2025</th><th>2024</th></tr>
<tr><td>Revenue</td><td>7</td><td>80</td><td></td></tr>
<tr><td>Net income</td><td>$</td><td>0</td><td>12</td></tr></table>""")
    assert amounts(result, "Revenue") == []
    assert amounts(result, "Net income") == [("2025", "$ 0", "NUMERIC", 0), ("2024", "12", "NUMERIC", 12)]
    warning, = alignment_warnings(result)
    assert warning["Scope"] == "HTML_0001 row 3" and "column 2" in warning["Detail"]
    with closing(load_workbook(output, read_only=True)) as book:
        assert any(row[2:6] == ("Revenue", 7, 80, None) for row in book.worksheets[0].values)


def test_amount_spanning_two_body_rows_is_not_reused_for_either_label(tmp_path):
    result, _ = extract_income(tmp_path, """<table>
<tr><th>Description</th><th>2025</th><th>2024</th></tr>
<tr><td>Revenue</td><td rowspan="2">80</td><td>20</td></tr>
<tr><td>Net income</td><td>10</td></tr></table>""")
    assert amounts(result, "Revenue") == [("2024", "20", "NUMERIC", 20)]
    assert amounts(result, "Net income") == [("2024", "10", "NUMERIC", 10)]
    assert [(w["Scope"], "2025" in w["Detail"]) for w in alignment_warnings(result)] == [
        ("HTML_0001 row 2", True), ("HTML_0001 row 3", True),
    ]


def test_a_ragged_row_has_no_reported_blank_for_an_absent_cell(tmp_path):
    result, _ = extract_income(tmp_path, """<table>
<tr><th>Description</th><th>2025</th><th>2024</th><th>2023</th></tr>
<tr><td>Revenue</td><td>70</td><td></td></tr></table>""")
    assert amounts(result, "Revenue") == [("2025", "70", "NUMERIC", 70), ("2024", "", "BLANK", None)]
    warning, = alignment_warnings(result)
    assert warning["Scope"] == "HTML_0001 row 2" and "2023" in warning["Detail"]


def test_single_table_with_no_resolvable_years_still_exports_source_and_warning(tmp_path):
    result, output = extract_income(tmp_path, """<table>
<tr><td>Description</td><td>Note</td><td colspan="2">2025 and 2024</td></tr>
<tr><td>Revenue</td><td>7</td><td>80</td><td></td></tr></table>""")
    assert result.parsed_cells == []
    warning, = alignment_warnings(result)
    assert warning["Scope"] == "HTML_0001 row 2"
    with closing(load_workbook(output, read_only=True)) as book:
        assert any(row[2:6] == ("Revenue", 7, 80, None) for row in book.worksheets[0].values)
        assert any(row[2:6] == ("WARN", warning["Check"], warning["Scope"], warning["Detail"])
                   for row in book["Review"].values)


def test_a_single_printed_zero_is_evidence_for_a_sparse_year_table(tmp_path):
    result, _ = extract_income(tmp_path, """<table><tr><th></th><th>2025</th><th>2024</th><th>2023</th></tr>
<tr><td>Revenue</td><td></td><td>0</td><td></td></tr></table>""")
    assert amounts(result, "Revenue") == [
        ("2025", "", "BLANK", None), ("2024", "0", "NUMERIC", 0), ("2023", "", "BLANK", None),
    ]
    assert not alignment_warnings(result)


def test_full_date_headings_distinguish_two_dates_in_one_year(tmp_path):
    result, _ = extract_income(tmp_path, """<table>
<tr><th>Description</th><th>As of June 30, 2025</th><th>As of March 31, 2025</th></tr>
<tr><td>Revenue</td><td>30</td><td>12</td></tr></table>""")
    assert [(p, v) for p, _, _, v in amounts(result, "Revenue")] == [
        ("June 30, 2025", 30), ("March 31, 2025", 12),
    ]
    assert not alignment_warnings(result)


def test_note_before_years_and_description_is_a_statement_header(tmp_path):
    result, _ = extract_income(tmp_path, """<table>
<tr><th>Note</th><th colspan="2">2025</th><th>2024</th><th>Description</th></tr>
<tr><td>7</td><td>$</td><td>80</td><td>0</td><td>Revenue</td></tr></table>""")
    assert amounts(result, "Revenue") == [("2025", "$ 80", "NUMERIC", 80), ("2024", "0", "NUMERIC", 0)]
    assert result.statements["IncomeStatement"].set_index("RawItem").loc["Revenue", "Note"] == "7"


def test_note_header_covering_two_physical_cells_keeps_both_out_of_amounts(tmp_path):
    result, _ = extract_income(tmp_path, """<table>
<tr><th>Description</th><th colspan="2">Notes</th><th colspan="2">2025</th><th>2024</th></tr>
<tr><td>Revenue</td><td>7</td><td>(a)</td><td>$</td><td>80</td><td>0</td></tr>
<tr><td>Net income</td><td colspan="2">9</td><td></td><td>12</td><td>10</td></tr></table>""")
    assert amounts(result, "Revenue") == [("2025", "$ 80", "NUMERIC", 80), ("2024", "0", "NUMERIC", 0)]
    frame = result.statements["IncomeStatement"].set_index("RawItem")
    assert frame.loc[["Revenue", "Net income"], "Note"].tolist() == ["7 (a)", "9"]
    assert not alignment_warnings(result)


def test_unresolved_dates_after_a_note_heading_keep_the_original_table(tmp_path):
    result, output = extract_income(tmp_path, """<table>
<tr><th>Note</th><th colspan="2">2025 and 2024</th><th>Description</th></tr>
<tr><td>7</td><td>80</td><td></td><td>Revenue</td></tr></table>""")
    assert amounts(result, "Revenue") == []
    warning, = alignment_warnings(result)
    assert warning["Scope"] == "HTML_0001 row 2" and "Revenue" in warning["Detail"]
    with closing(load_workbook(output, read_only=True)) as book:
        sheet = book.worksheets[0]
        assert sheet["C4"].value != "7 80 Revenue"
        assert any(row[2:6] == ("7", 80, None, "Revenue") for row in sheet.values)


def test_a_new_header_inside_a_table_rebinds_the_note_and_years(tmp_path):
    result, _ = extract_income(tmp_path, """<table>
<tr><th>Description</th><th>Note</th><th>2025</th><th>2024</th></tr>
<tr><td>Revenue</td><td>7</td><td>80</td><td>70</td></tr>
<tr><td>Description</td><td>2023</td><td>2024</td><td>Note</td></tr>
<tr><td>Net income</td><td>10</td><td>12</td><td>9</td></tr></table>""")
    assert amounts(result, "Revenue") == [("2025", "80", "NUMERIC", 80), ("2024", "70", "NUMERIC", 70)]
    assert amounts(result, "Net income") == [("2023", "10", "NUMERIC", 10), ("2024", "12", "NUMERIC", 12)]
    income = result.statements["IncomeStatement"]
    assert income.attrs["period_labels"] == ["2025", "2024", "2023"]
    assert income.set_index("RawItem").loc["Net income", "Note"] == "9"
    assert not alignment_warnings(result)
