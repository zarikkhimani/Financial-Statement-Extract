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


@pytest.mark.parametrize("nine_months_first", [False, True], ids=["three-months-first", "nine-months-first"])
def test_split_duration_headings_keep_both_years_and_all_amounts(tmp_path, nine_months_first):
    groups = [("Three Months Ended", (25, 20), (5, 4)), ("Nine Months Ended", (75, 60), (15, 12))]
    if nine_months_first:
        groups.reverse()
    dates = ("September 30, 2025", "September 30, 2024")
    durations = "".join(f'<th colspan="2">{name}</th>' for name, _, _ in groups)
    headings = "".join(f"<th>{date}</th>" for date in dates * 2)
    revenues = [value for _, revenue, _ in groups for value in revenue]
    earnings = [value for _, _, net_income in groups for value in net_income]
    result, output = extract_income(tmp_path, f"""<table>
<tr><th rowspan="2">Description</th>{durations}</tr><tr>{headings}</tr>
<tr><td>Revenue</td>{''.join(f'<td>{v}</td>' for v in revenues)}</tr>
<tr><td>Net income</td>{''.join(f'<td>{v}</td>' for v in earnings)}</tr></table>""")

    periods = [f"{duration} {date}" for duration, _, _ in groups for date in dates]
    frame = result.statements["IncomeStatement"].set_index("RawItem")
    assert frame.attrs["period_labels"] == periods
    for label, values in (("Revenue", revenues), ("Net income", earnings)):
        assert amounts(result, label) == [(p, str(v), "NUMERIC", v) for p, v in zip(periods, values)]
        assert frame.loc[label, periods].tolist() == values
    assert not alignment_warnings(result)
    with closing(load_workbook(output, read_only=True)) as book:
        rows = [r[2:7] for r in book.worksheets[0].values]
        assert ("Description", groups[0][0], None, groups[1][0], None) in rows
        assert (None, *dates, *dates) in rows
        assert ("Revenue", *revenues) in rows
        assert ("Net income", *earnings) in rows


def test_split_duration_month_day_and_year_follow_unequal_spans(tmp_path):
    result, _ = extract_income(tmp_path, """<table>
<tr><th rowspan="3">Description</th><th rowspan="3">Note</th><th>Three months ended</th>
<th colspan="2">Nine months ended</th></tr>
<tr><td>Mar. 31,</td><td colspan="2">September 30,</td></tr>
<tr><th>2025</th><th>2025</th><th>2024</th></tr>
<tr><td>Revenue</td><td>7</td><td>25</td><td>75</td><td>60</td></tr></table>""")
    assert amounts(result, "Revenue") == [
        ("Three months ended Mar. 31, 2025", "25", "NUMERIC", 25),
        ("Nine months ended September 30, 2025", "75", "NUMERIC", 75),
        ("Nine months ended September 30, 2024", "60", "NUMERIC", 60),
    ]
    assert result.statements["IncomeStatement"].set_index("RawItem").loc["Revenue", "Note"] == "7"
    assert not alignment_warnings(result)


def test_split_date_crossing_duration_groups_only_withholds_that_amount(tmp_path):
    result, output = extract_income(tmp_path, """<table>
<tr><th rowspan="2">Description</th><th>Three months ended</th><th colspan="2">Nine months ended</th></tr>
<tr><th colspan="2">September 30, 2025</th><th>September 30, 2024</th></tr>
<tr><td>Revenue</td><td colspan="2">90</td><td>60</td></tr></table>""")
    assert amounts(result, "Revenue") == [("Nine months ended September 30, 2024", "60", "NUMERIC", 60)]
    warning, = alignment_warnings(result)
    assert warning["Scope"] == "HTML_0001 row 3"
    assert "September 30, 2025" in warning["Detail"] and "columns 2-3" in warning["Detail"]
    with closing(load_workbook(output, read_only=True)) as book:
        assert any(row[2:6] == ("Revenue", 90, None, 60) for row in book.worksheets[0].values)
        assert any(row[2:6] == ("WARN", warning["Check"], warning["Scope"], warning["Detail"])
                   for row in book["Review"].values)


@pytest.mark.parametrize("heading", ["Three months ended / Nine months ended", "Three and nine months ended"])
def test_split_heading_naming_two_durations_only_withholds_its_own_amount(tmp_path, heading):
    result, _ = extract_income(tmp_path, f"""<table>
<tr><th rowspan="2">Description</th><th>{heading}</th><th>Year ended</th></tr>
<tr><th>September 30, 2025</th><th>September 30, 2025</th></tr>
<tr><td>Revenue</td><td>25</td><td>100</td></tr></table>""")
    assert amounts(result, "Revenue") == [("Year ended September 30, 2025", "100", "NUMERIC", 100)]
    warning, = alignment_warnings(result)
    assert "column 2" in warning["Detail"] and "duration" in warning["Detail"]


def test_split_headings_with_duplicate_periods_identify_each_conflicting_column(tmp_path):
    result, output = extract_income(tmp_path, """<table>
<tr><th rowspan="2">Description</th><th colspan="2">Three months ended</th><th>Nine months ended</th></tr>
<tr><th>September 30, 2025</th><th>September 30, 2025</th><th>September 30, 2025</th></tr>
<tr><td>Revenue</td><td>25</td><td>24</td><td>75</td></tr></table>""")
    assert amounts(result, "Revenue") == [("Nine months ended September 30, 2025", "75", "NUMERIC", 75)]
    warning, = alignment_warnings(result)
    assert warning["Scope"] == "HTML_0001 row 3" and "multiple columns (2, 3)" in warning["Detail"]
    with closing(load_workbook(output, read_only=True)) as book:
        assert any(r[2:6] == ("Revenue", 25, 24, 75) for r in book.worksheets[0].values)
        assert any(r[2:6] == ("WARN", warning["Check"], warning["Scope"], warning["Detail"])
                   for r in book["Review"].values)


@pytest.mark.parametrize("unresolved", ["2024", ""], ids=["missing-month-and-day", "missing-date"])
def test_split_duration_never_borrows_a_date_from_the_next_column(tmp_path, unresolved):
    result, output = extract_income(tmp_path, f"""<table>
<tr><th rowspan="2">Description</th><th colspan="2">Three months ended</th><th>Nine months ended</th></tr>
<tr><th>{unresolved}</th><th>September 30, 2025</th><th>September 30, 2025</th></tr>
<tr><td>Revenue</td><td>20</td><td>25</td><td>75</td></tr></table>""")
    assert amounts(result, "Revenue") == [
        ("Three months ended September 30, 2025", "25", "NUMERIC", 25),
        ("Nine months ended September 30, 2025", "75", "NUMERIC", 75),
    ]
    warning, = alignment_warnings(result)
    assert warning["Scope"] == "HTML_0001 row 3" and "column 2" in warning["Detail"]
    with closing(load_workbook(output, read_only=True)) as book:
        assert any(r[2:6] == ("Revenue", 20, 25, 75) for r in book.worksheets[0].values)


@pytest.mark.parametrize("quarter_end", ["March 31, 2025", "December 31, 2024"],
                         ids=["different-end-dates", "same-end-date"])
@pytest.mark.parametrize("annual_first", [False, True], ids=["quarter-first", "year-first"])
def test_quarter_and_year_keep_their_own_periods(tmp_path, quarter_end, annual_first):
    columns = [(f"Three months ended {quarter_end}", 25, 5), ("Year ended December 31, 2024", 100, 20)]
    if annual_first:
        columns.reverse()
    periods, revenue, net_income = zip(*columns)
    result, output = extract_income(tmp_path, f"""<table>
<tr><th>Description</th><th>{periods[0]}</th><th>{periods[1]}</th></tr>
<tr><td>Revenue</td><td>{revenue[0]}</td><td>{revenue[1]}</td></tr>
<tr><td>Net income</td><td>{net_income[0]}</td><td>{net_income[1]}</td></tr></table>""")

    frame = result.statements["IncomeStatement"].set_index("RawItem")
    assert frame.attrs["period_labels"] == list(periods)
    for label, values in (("Revenue", revenue), ("Net income", net_income)):
        assert amounts(result, label) == [(p, str(v), "NUMERIC", v) for p, v in zip(periods, values)]
        assert frame.loc[label, list(periods)].tolist() == list(values)
    assert not alignment_warnings(result)
    with closing(load_workbook(output, read_only=True)) as book:
        rows = [row[2:5] for row in book.worksheets[0].values]
        assert ("Description", *periods) in rows
        assert ("Revenue", *revenue) in rows
        assert ("Net income", *net_income) in rows


def test_an_explicit_date_does_not_inherit_the_adjacent_quarter(tmp_path):
    result, _ = extract_income(tmp_path, """<table>
<tr><th>Description</th><th>Three months ended March 31, 2025</th><th>March 31, 2025</th></tr>
<tr><td>Revenue</td><td>25</td><td>40</td></tr></table>""")
    assert amounts(result, "Revenue") == [
        ("Three months ended March 31, 2025", "25", "NUMERIC", 25),
        ("March 31, 2025", "40", "NUMERIC", 40),
    ]
    assert not alignment_warnings(result)


def test_shared_quarter_caption_respects_printed_column_dates(tmp_path):
    result, _ = extract_income(tmp_path, """<p>Quarter ended Mar. 31, 2025</p><table>
<tr><th>Description</th><th>March 31, 2025</th><th>Fiscal year ended December 31, 2024</th>
<th>June 30, 2025</th></tr><tr><td>Revenue</td><td>25</td><td>100</td><td>40</td></tr></table>""")
    assert amounts(result, "Revenue") == [
        ("Quarter ended Mar. 31, 2025", "25", "NUMERIC", 25),
        ("Fiscal year ended December 31, 2024", "100", "NUMERIC", 100),
        ("June 30, 2025", "40", "NUMERIC", 40),
    ]
    assert not alignment_warnings(result)


def test_bare_year_with_competing_interim_durations_still_needs_review(tmp_path):
    result, _ = extract_income(tmp_path, """<table>
<tr><th>Description</th><th>Three months ended June 30, 2025</th><th>Six months ended June 30, 2025</th>
<th>2025</th></tr><tr><td>Revenue</td><td>25</td><td>40</td><td>60</td></tr></table>""")
    assert amounts(result, "Revenue") == [
        ("Three months ended June 30, 2025", "25", "NUMERIC", 25),
        ("Six months ended June 30, 2025", "40", "NUMERIC", 40),
    ]
    warning, = alignment_warnings(result)
    assert "2025 has no unique reporting duration" in warning["Detail"]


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


@pytest.mark.parametrize("second_period", ["June 30, 2025", "March 31, 2025", "2025"],
                         ids=["distinct-dates", "same-date", "year-only"])
@pytest.mark.parametrize("reverse_tables", [False, True], ids=["source-order", "reversed"])
def test_separate_tables_preserve_each_printed_period_and_source_row(tmp_path, second_period, reverse_tables):
    tables = [("March 31, 2025", 25, 5), (second_period, 40, 9)]
    if reverse_tables:
        tables.reverse()
    result, output = extract_income(tmp_path, "".join(f"""<table>
<tr><th>Description</th><th>{period}</th></tr>
<tr><td>Revenue</td><td>{revenue}</td></tr>
<tr><td>Net income</td><td>{net_income}</td></tr></table>""" for period, revenue, net_income in tables))

    frame = result.statements["IncomeStatement"]
    periods = list(dict.fromkeys(period for period, _, _ in tables))
    assert frame.attrs["period_labels"] == periods
    table_by_line = {r["line_no"]: r["source_table_id"] for r in result.raw_text_rows if "source_table_id" in r}
    expected_cells = []
    expected_sheet = []
    for index, (period, revenue, net_income) in enumerate(tables, 1):
        expected_sheet.append(("Description", period))
        for label, value in (("Revenue", revenue), ("Net income", net_income)):
            expected_cells.append((f"HTML_{index:04d}", label, period, value))
            expected_sheet.append((label, value))

    assert [(table_by_line[c["source_line"]], c["raw_item"], c["period"], c["parsed_value"])
            for c in result.parsed_cells] == expected_cells
    data = frame[frame["RawItem"].isin(["Revenue", "Net income"])]
    assert [(row["RawItem"], row[periods].dropna().to_dict()) for _, row in data.iterrows()] == [
        (label, {period: value}) for _, label, period, value in expected_cells
    ]
    assert not alignment_warnings(result)
    with closing(load_workbook(output, read_only=True)) as book:
        rows = [(r[2], str(r[3]) if r[2] == "Description" else r[3]) for r in book.worksheets[0].values
                if r[2] in {"Description", "Revenue", "Net income"}]
        assert rows == expected_sheet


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
