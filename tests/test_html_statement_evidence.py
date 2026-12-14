from openpyxl import load_workbook

from financial_statement_extract import extract_filing
from financial_statement_extract.html_extractor import extract_html_filing


def test_one_period_unknown_title_balance_uses_its_amount_rows(tmp_path):
    source = tmp_path / "report.html"
    source.write_text("""<h2>What we owned and owed</h2>
        <table><tr><th>Description</th><th>2027</th></tr>
        <tr><td>Cash and cash equivalents</td><td>7</td></tr>
        <tr><td>Total assets</td><td>10</td></tr>
        <tr><td>Total liabilities</td><td>6</td></tr>
        <tr><td>Stockholders' equity</td><td>4</td></tr>
        <tr><td>Total liabilities and equity</td><td>10</td></tr></table>""")
    result, output = extract_filing(source, output_dir=tmp_path)
    assert list(result.statements) == ["BalanceSheet"]
    book = load_workbook(output, read_only=True)
    try:
        values = list(book.worksheets[0].values)
        assert any("What we owned and owed" in row for row in values)
        assert any("Total liabilities" in row and 6 in row for row in values)
    finally:
        book.close()


def test_unfamiliar_schedule_replaces_prior_cash_flow_context(tmp_path):
    source = tmp_path / "report.html"
    source.write_text("""<h2>Statement of Cash Flows</h2>
        <table><tr><th>Years ended</th><th>2027</th><th>2026</th></tr>
        <tr><td>Operating activities</td><td>20</td><td>15</td></tr>
        <tr><td>Net cash used in financing activities</td><td>(5)</td><td>(4)</td></tr></table>
        <h2>Portfolio at quarter close</h2>
        <table><tr><td colspan="3"></td></tr>
        <tr><th>Investment</th><th>Fair Value</th><th>Percentage of Net Assets</th></tr>
        <tr><td>Central Software</td><td>25</td><td>50%</td></tr>
        <tr><td>West Systems</td><td>10</td><td>20%</td></tr></table>
        <h2>Notes to Financial Statements</h2>
        <table><tr><th>Investment</th><th>Fair Value</th><th>Percentage of Net Assets</th></tr>
        <tr><td>Note-only illustration</td><td>21</td><td>42%</td></tr>
        <tr><td>Total estimate</td><td>30</td><td>60%</td></tr></table>""")
    rows, _, _, _, _ = extract_html_filing(source)
    row = next(row for row in rows if "Central Software" in row["raw_text"])
    assert row["statement_type_hint"] == "ScheduleOfInvestments"
    assert row["source_title"] == "Portfolio at quarter close"
    assert not any("illustration" in row["raw_text"] for row in rows)


def test_linked_contents_with_financial_labels_does_not_supply_amounts(tmp_path):
    source = tmp_path / "contents.html"
    source.write_text("""<h2>Table of Contents</h2><table>
        <tr><th></th><th>Page</th></tr>
        <tr><td><a href="#assets">Total assets</a></td><td>7</td></tr>
        <tr><td><a href="#liabilities">Total liabilities</a></td><td>8</td></tr>
        <tr><td><a href="#equity">Stockholders' equity</a></td><td>9</td></tr></table>""")
    rows, cells, _, _, _ = extract_html_filing(source)
    assert not cells and not rows


def test_inline_anchors_do_not_leave_statements_in_the_auditors_section(tmp_path):
    source = tmp_path / "report.html"
    source.write_text("""<h2>Report of Independent Registered Public Accounting Firm</h2>
        <p><span>Consolidated Statem</span><span id="operations"></span><span>ents of Operations</span></p>
        <table><tr><th>Description</th><th>2027</th><th>2026</th></tr>
        <tr><td>Revenue</td><td>100</td><td>90</td></tr>
        <tr><td>Net income</td><td>10</td><td>9</td></tr></table>
        <h2><span>Notes to Financial State</span><span id="notes"></span><span>ments</span></h2>
        <table><tr><td>Revenue</td><td>777</td><td>666</td></tr>
        <tr><td>Net income</td><td>222</td><td>111</td></tr></table>""")
    rows, _, _, _, _ = extract_html_filing(source)
    assert {r["source_title"] for r in rows} == {"Consolidated Statements of Operations"}
    assert [r["raw_text"] for r in rows if r["raw_text"].startswith("Revenue")] == ["Revenue 100 90"]


def test_financial_tables_with_different_unknown_captions_keep_their_own_grids(tmp_path):
    source = tmp_path / "report.html"
    grid = """<table><tr><th>Description</th><th>2027</th></tr>
        <tr><td>Opening reserves</td><td>$90</td></tr>
        <tr><td>Premiums received</td><td>$30</td></tr>
        <tr><td>Benefits paid</td><td>($10)</td></tr>
        <tr><td>Total funds available</td><td>$110</td></tr></table>"""
    source.write_text("<h2>Statement of Cash Flows</h2><table><tr><td>Net cash from operating activities</td>"
                      "<td>20</td><td>10</td></tr></table><h2>Available balances</h2>" + grid
                      + "<table><tr><td>Divider</td></tr></table><h2>Restricted balances</h2>" + grid)
    rows, _, _, _, _ = extract_html_filing(source)
    captions = [row["source_title"] for row in rows if row["statement_type_hint"] == "FinancialStatement"
                and "Total funds" in row["raw_text"]]
    assert captions == ["Available balances", "Restricted balances"]
