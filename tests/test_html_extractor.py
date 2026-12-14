from openpyxl import load_workbook

from financial_statement_extract.html_extractor import extract_html_filing
from financial_statement_extract.pipeline import extract_filing_to_workbook


SEC_HTML = """<!doctype html>
<html>
<head><title>acme-20261231</title><script>ignore me</script></head>
<body>
<ix:hidden>
  <ix:nonNumeric name="dei:EntityRegistrantName">Wrong Hidden Company</ix:nonNumeric>
</ix:hidden>
<div>
  <ix:nonNumeric name="dei:EntityRegistrantName">Acme Corporation</ix:nonNumeric>
  <ix:nonNumeric name="dei:DocumentType">10-K</ix:nonNumeric>
  <ix:nonNumeric name="dei:DocumentFiscalYearFocus">2026</ix:nonNumeric>
  <ix:nonNumeric name="dei:DocumentFiscalPeriodFocus">FY</ix:nonNumeric>
</div>
<h2>Consolidated Statements of Income</h2>
<table>
<tr><th>Years Ended December 31</th><th>2026</th><th>2025</th></tr>
<tr><td>Revenue</td><td><ix:nonfraction name="us-gaap:Revenue">300</ix:nonfraction></td><td>250</td></tr>
<tr><td>Cost of sales</td><td>180</td><td>150</td></tr>
<tr><td>Gross profit</td><td>120</td><td>100</td></tr>
<tr><td>Operating income</td><td>50</td><td>40</td></tr>
<tr><td>Net income</td><td>30</td><td>20</td></tr>
<tr><td>Diluted earnings per share</td><td>1.50</td><td>1.10</td></tr>
</table>
<h2>Consolidated Statements of Cash Flows</h2>
<table>
<tr><th>Years Ended December 31</th><th>2026</th><th>2025</th></tr>
<tr><td>Net income</td><td>30</td><td>20</td></tr>
<tr><td>Depreciation and amortization</td><td>10</td><td>8</td></tr>
<tr><td>Net cash provided by operating activities</td><td>40</td><td>28</td></tr>
<tr><td>Capital expenditures</td><td>(15)</td><td>(12)</td></tr>
<tr><td>Net cash used for investing activities</td><td>(15)</td><td>(12)</td></tr>
<tr><td>Net cash provided by financing activities</td><td>5</td><td>4</td></tr>
<tr><td>Cash and cash equivalents at beginning of period</td><td>70</td><td>50</td></tr>
<tr><td>Cash and cash equivalents at end of period</td><td>100</td><td>70</td></tr>
</table>
<h2>Consolidated Balance Sheets</h2>
<table>
<tr><th>As of December 31</th><th>2026</th><th>2025</th></tr>
<tr><td>Assets</td><td></td><td></td></tr>
<tr><td>Cash and cash equivalents</td><td>100</td><td>70</td></tr>
<tr><td>Total assets</td><td>500</td><td>450</td></tr>
<tr><td>Liabilities</td><td></td><td></td></tr>
<tr><td>Total liabilities</td><td>300</td><td>280</td></tr>
<tr><td>Stockholders' equity</td><td>200</td><td>170</td></tr>
<tr><td>Total liabilities and equity</td><td>500</td><td>450</td></tr>
</table>
</body>
</html>
"""


FUND_HTML = """<!doctype html>
<html><body>
<ix:nonNumeric name="dei:EntityRegistrantName">Example Fund, L.P.</ix:nonNumeric>
<ix:nonNumeric name="dei:DocumentType">10-K</ix:nonNumeric>
<ix:nonNumeric name="dei:DocumentFiscalYearFocus">2025</ix:nonNumeric>
<ix:nonNumeric name="dei:DocumentFiscalPeriodFocus">FY</ix:nonNumeric>
<table>
  <tr><th></th><th>December 31, 2025</th><th>December 31, 2024</th></tr>
  <tr><td>Assets</td><td></td><td></td></tr>
  <tr><td>Investments, at fair value</td><td>980</td><td>-</td></tr>
  <tr><td>Cash and cash equivalents</td><td>369</td><td>100</td></tr>
  <tr><td>Total Assets</td><td>1,349</td><td>100</td></tr>
  <tr><td>Liabilities</td><td></td><td></td></tr>
  <tr><td>Total Liabilities</td><td>64</td><td>-</td></tr>
  <tr><td>Net Assets</td><td>1,285</td><td>100</td></tr>
</table>
<table>
  <tr><th></th><th>December 31, 2025</th><th>December 31, 2024</th></tr>
  <tr><td>Investment Income</td><td></td><td></td></tr>
  <tr><td>Interest income</td><td>8</td><td>-</td></tr>
  <tr><td>Expenses</td><td></td><td></td></tr>
  <tr><td>Total Expenses</td><td>50</td><td>-</td></tr>
  <tr><td>Net Investment Loss</td><td>(42)</td><td>-</td></tr>
  <tr><td>Net Increase in Net Assets Resulting from Operations</td><td>141</td><td>-</td></tr>
</table>
<table>
  <tr><th>Class A-B</th><th>Class A-I</th><th>Total</th></tr>
  <tr><td>Net Assets at December 31, 2024</td><td>-</td><td>100</td><td>100</td></tr>
  <tr><td>Capital Unit Transactions</td><td></td><td></td><td></td></tr>
  <tr><td>Contributions for units issued</td><td>228</td><td>648</td><td>876</td></tr>
  <tr><td>Net increase in net assets resulting from operations</td><td>27</td><td>78</td><td>105</td></tr>
  <tr><td>Net Assets at December 31, 2025</td><td>255</td><td>726</td><td>981</td></tr>
</table>
<table>
  <tr><th></th><th>December 31, 2025</th><th>December 31, 2024</th></tr>
  <tr><td>Operating Activities</td><td></td><td></td></tr>
  <tr><td>Net increase in net assets resulting from operations</td><td>141</td><td>-</td></tr>
  <tr><td>Net cash used in operating activities</td><td>(793)</td><td>-</td></tr>
  <tr><td>Financing Activities</td><td></td><td></td></tr>
  <tr><td>Net cash provided by financing activities</td><td>1,162</td><td>100</td></tr>
  <tr><td>Cash and cash equivalents, end of period</td><td>369</td><td>100</td></tr>
</table>
<table>
  <tr><th>Investment</th><th>Asset</th><th>Geography</th><th>Fair Value</th><th>Fair Value as a Percentage of Net Assets</th></tr>
  <tr><td>Portfolio Companies</td><td></td><td></td><td></td><td></td></tr>
  <tr><td>Company A</td><td>Equity</td><td>Americas</td><td>600</td><td>46.7</td><td>%</td></tr>
  <tr><td>Company B</td><td>Equity</td><td>Europe</td><td>380</td><td>29.6</td><td>%</td></tr>
</table>
<table>
  <tr><th>Cash Equivalents</th><th>Geography</th><th>Fair Value</th><th>Fair Value as a Percentage of Net Assets</th></tr>
  <tr><td>Money Market Fund</td><td>N/A</td><td>369</td><td>28.7</td><td>%</td></tr>
  <tr><td>Total Investments and Cash Equivalents</td><td></td><td>1,349</td><td>105.1</td><td>%</td></tr>
</table>
<table>
  <tr><th>Investments</th><th>Fair Value</th><th>Valuation Techniques</th><th>Unobservable Inputs</th></tr>
  <tr><td>Portfolio Companies</td><td>980</td><td>Discounted Cash Flow</td><td>13.0%</td></tr>
  <tr><td>Other</td><td>50</td><td>Transaction Price</td><td>5.0%</td></tr>
</table>
</body></html>
"""


def test_html_extractor_detects_ixbrl_metadata_and_statement_tables(tmp_path):
    source = tmp_path / "acme-20261231.htm"
    source.write_text(SEC_HTML, encoding="utf-8")

    text_rows, raw_cells, normalized_cells, audit, metadata = extract_html_filing(source)

    assert metadata == {
        "client_name": "Acme Corporation",
        "document_type": "10-K",
        "year": "2026",
        "period": "Annual",
    }
    assert "Wrong Hidden Company" not in {row["raw_text"] for row in text_rows}
    assert {row["table_id"] for row in raw_cells} == {"HTML_0001", "HTML_0002", "HTML_0003"}
    assert len(normalized_cells) == len(raw_cells)
    assert audit[0]["Status"] == "PASS"


def test_html_filing_runs_through_existing_excel_pipeline(tmp_path):
    source = tmp_path / "acme-20261231.htm"
    source.write_text(SEC_HTML, encoding="utf-8")

    result, output = extract_filing_to_workbook(str(source), metadata={"period": "Auto"}, output_dir=str(tmp_path))

    assert output.name == "FY26_10K_Acme_Corporation.xlsx"
    assert set(result.statements) == {"IncomeStatement", "CashFlowStatement", "BalanceSheet"}
    assert result.statements["IncomeStatement"].attrs["period_labels"] == ["2026", "2025"]
    eps = result.statements["IncomeStatement"].set_index("RawItem").loc["Diluted earnings per share"]
    assert (eps.StandardItem, eps["2026"], eps["2025"]) == ("Diluted Earnings Per Share", 1.50, 1.10)
    assert [(c["period"], c["raw_value"], c["precision"]) for c in result.parsed_cells
            if c["standard_item"] == eps.StandardItem] == [("2026", "1.50", 2), ("2025", "1.10", 2)]
    assert result.metadata["input_type"] == "HTML"
    balance = result.statements["BalanceSheet"].set_index("RawItem")
    equity = balance.loc["Stockholders' equity"]
    assert (equity.RowType, equity.StandardItem, equity.Category, equity.Context) == (
        "Data", "Total Equity", "Equity", "EQUITY",
    )
    assert (equity["2026"], equity["2025"]) == (200, 170)

    workbook = load_workbook(output, read_only=True)
    try:
        assert workbook.sheetnames == ["Statement 1", "Statement 2", "Consolidated Balance Sheets", "Review"]
        assert workbook["Statement 1"]["C4"].value == "Acme Corporation"
        assert workbook["Statement 1"]["C5"].value == "Consolidated Statements of Income"
        assert any(row[2:5] == ("Diluted earnings per share", 1.5, 1.1) for row in workbook["Statement 1"].values)
        assert workbook["Statement 2"]["C5"].value == "Consolidated Statements of Cash Flows"
        balance_rows = workbook["Consolidated Balance Sheets"].values
        assert any(row[2:5] == ("Stockholders' equity", 200, 170) for row in balance_rows)
    finally:
        workbook.close()


def test_eps_heading_does_not_supply_a_basis_row_in_another_table(tmp_path):
    source = tmp_path / "tables.htm"
    source.write_text("""<h2>Statements of Income</h2>
<table><tr><th>Years ended December 31</th><th>2025</th><th>2024</th></tr>
<tr><td>Earnings (loss) per share:</td><td></td><td></td></tr>
<tr><td>Basic</td><td>1</td><td>0.9</td></tr></table>
<table><tr><td>Diluted</td><td>100</td><td>90</td></tr></table>""", encoding="utf-8")
    result, _ = extract_filing_to_workbook(str(source), output_dir=str(tmp_path))
    assert [(c["raw_item"], c["mapping_rule"], c["parsed_value"]) for c in result.parsed_cells if c["period"] == "2025"] == [
        ("Basic", "eps_heading", 1), ("Diluted", "unmapped", 100)]


def test_fund_html_detects_all_statements_and_preserves_structured_columns(tmp_path):
    source = tmp_path / "fund-20251231.htm"
    source.write_text(FUND_HTML, encoding="utf-8")

    result, output = extract_filing_to_workbook(str(source), output_dir=str(tmp_path))

    assert set(result.statements) == {
        "BalanceSheet",
        "IncomeStatement",
        "PartnersCapital",
        "CashFlowStatement",
        "ScheduleOfInvestments",
    }
    partners = result.statements["PartnersCapital"]
    assert partners.attrs["period_labels"] == ["Class A-B", "Class A-I", "Total"]
    assert not any(str(item).startswith("Class A-B Class A-I") for item in partners["RawItem"])
    opening_label, closing_label = (f"Net Assets at December 31, {year}" for year in (2024, 2025))
    balances = partners.set_index("RawItem").loc[[opening_label, closing_label]]
    assert balances.StandardItem.tolist() == ["Beginning Partners' Capital / Net Assets", "Ending Partners' Capital / Net Assets"]
    assert balances.Total.tolist() == [100, 981]
    assert balances.MappingRule.tolist() == ["dated_rollforward_balance"] * 2
    assert balances.MappingRelationship.tolist() == ["inferred"] * 2
    cells = [c for c in result.parsed_cells if c["raw_item"] in {opening_label, closing_label}]
    assert [(c["period"], c["raw_value"]) for c in cells] == [
        ("Class A-B", "-"), ("Class A-I", "100"), ("Total", "100"),
        ("Class A-B", "255"), ("Class A-I", "726"), ("Total", "981")]
    assert all(c["internal_id"] == balances.loc[c["raw_item"], "InternalID"] for c in cells)
    assert not any(u["raw_item"] in balances.index for u in result.unmapped_rows)

    schedule = result.statements["ScheduleOfInvestments"]
    assert schedule.attrs["period_labels"] == ["Fair Value", "Fair Value as a Percentage of Net Assets"]
    assert not any("Fair Value as a Percentage" in str(item) for item in schedule["RawItem"])
    assert "Discounted Cash Flow" not in " ".join(schedule["RawItem"])
    assert schedule.loc[schedule["RawItem"].str.contains("Total Investments"), "Fair Value"].iloc[0] == 1349

    workbook = load_workbook(output, read_only=True)
    try:
        assert workbook.sheetnames == [f"Statement {n}" for n in range(1, 6)] + ["Review"]
        fund_rows = [r[2:6] for r in workbook["Statement 4"].values if r[2] in {opening_label, closing_label}]
        assert fund_rows == [(opening_label, "-", 100, 100), (closing_label, 255, 726, 981)]
        assert all(sheet["C5"].value is None for sheet in workbook if sheet.title != "Review")
        schedule_sheet = workbook["Statement 5"]
        percent_column = next(
            cell.column
            for cell in schedule_sheet[8][2:]
            if cell.value == "Fair Value as a Percentage of Net Assets"
        )
        percent_cell = next(
            schedule_sheet.cell(row=row, column=percent_column)
            for row in range(9, schedule_sheet.max_row + 1)
            if schedule_sheet.cell(row=row, column=percent_column).value is not None
        )
        assert "%" in percent_cell.number_format
        assert percent_cell.value == 0.467
        assert schedule_sheet.cell(percent_cell.row, 4).value == "Equity"
        assert schedule_sheet.cell(percent_cell.row, 5).value == "Americas"
    finally:
        workbook.close()


def test_html_note_markers_and_duplicate_source_rows_are_not_removed(tmp_path):
    source = tmp_path / "notes.htm"
    html = SEC_HTML.replace("<td>Revenue</td>", "<td>Revenue<sup>(3)</sup></td>")
    repeated_row = "<tr><td>Other income (4)</td><td>2</td><td>1</td></tr>"
    html = html.replace("<tr><td>Cost of sales</td>", repeated_row * 2 + "<tr><td>Cost of sales</td>")
    source.write_text(html, encoding="utf-8")
    result, _ = extract_filing_to_workbook(str(source), output_dir=str(tmp_path))
    labels = list(result.statements["IncomeStatement"].RawItem)
    assert "Revenue (3)" in labels
    assert labels.count("Other income (4)") == 2


def test_html_continuation_tables_are_grouped_and_notes_are_excluded(tmp_path):
    source = tmp_path / "continuations.html"
    source.write_text("""<html><body><h2>Statements of Cash Flows</h2>
    <table><tr><td>2026</td><td>2025</td></tr>
    <tr><td>Net income</td><td>10</td><td>9</td></tr>
    <tr><td>Net cash from operating activities</td><td>20</td><td>18</td></tr></table>
    <table><tr><td>2026</td><td>2025</td></tr>
    <tr><td>Net cash from financing activities</td><td>5</td><td>4</td></tr>
    <tr><td>Cash and cash equivalents at end of period</td><td>100</td><td>90</td></tr></table>
    <h2>Notes to Financial Statements</h2>
    <table><tr><td>2026</td><td>2025</td></tr>
    <tr><td>Net income</td><td>999</td><td>888</td></tr>
    <tr><td>Revenue</td><td>9999</td><td>8888</td></tr></table>
    </body></html>""", encoding="utf-8")
    rows, cells, _, _, _ = extract_html_filing(source)
    assert {row["table_id"] for row in cells} == {"HTML_0001", "HTML_0002"}
    assert any("financing activities" in row["raw_text"] for row in rows)
    assert not any("999" in row["raw_text"] for row in rows)
