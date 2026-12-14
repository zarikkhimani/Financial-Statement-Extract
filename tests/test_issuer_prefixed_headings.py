import pytest

from financial_statement_extract.detection import detect_statement_plan
from financial_statement_extract.pdf_detection import statement_rows_from_plan
from financial_statement_extract.structure import detect_statement_heading_type, infer_company_name


@pytest.mark.parametrize(("part", "item"), [
    ("PART I\u2014FINANCIAL INFORMATION", "Item 1. Financial Statements (Unaudited)"),
    ("Part I. Financial Information", "Item I Financial Statements (Unaudited)"),
    ("PART I", "Item 1. Financial Statements."),
    ("Part IV", "Item 1. Condensed Consolidated Financial Statements"),
])
def test_pdf_filing_divisions_do_not_supply_the_statement_issuer(part, item):
    lines = [part, item,
             "Example Credit, L.P.", "Statements of Assets and Liabilities"]
    assert infer_company_name([{"raw_text": text} for text in lines]) == "Example Credit, L.P."


def test_prefer_printed_issuer_after_filing_introduction():
    lines = ["Part I - Financial Information", "In this Quarterly Report the Company refers to Example Credit, Inc.",
             "and its affiliated subsidiaries.", "ITEM 1. CONSOLIDATED FINANCIAL STATEMENTS", "EXAMPLE CREDIT, INC.",
             "Consolidated Statements of Assets and Liabilities"]
    assert infer_company_name([{"raw_text": text} for text in lines]) == "EXAMPLE CREDIT, INC."


@pytest.mark.parametrize(("title", "kind"), [
    ("consolidated balance sheets", "BalanceSheet"),
    ("consolidated statements\nof earnings", "IncomeStatement"),
    ("consolidated statements of\ncomprehensive income", "IncomeStatement"),
    ("consolidated statements\nof equity", "StockholdersEquityStatement"),
    ("consolidated statements of\ncash flows", "CashFlowStatement"),
])
def test_issuer_prefixed_heading_keeps_source_title_and_statement_ownership(title, kind):
    heading = "Example & Company and subsidiaries " + title
    text = heading + "\n2024 2023\nNet earnings 100 90\nCash at end of year 200 180"
    assert detect_statement_heading_type(heading) == kind
    plan = detect_statement_plan([text])
    assert plan.selected_pages == (1,)
    assert plan.pages[0].source_title == heading
    assert plan.pages[0].statement_type == kind
    rows = [{"source_page": 1, "raw_text": line} for line in text.splitlines()]
    assert infer_company_name(rows) == "Example & Company"
    hinted = statement_rows_from_plan(rows, plan)
    assert all(row["source_title"] == heading for row in hinted)
    assert all(row["statement_type_hint"] == kind for row in hinted)


@pytest.mark.parametrize("text", [
    "Refer to Example & Company and subsidiaries consolidated balance sheets",
    "The accompanying Example & Company and subsidiaries consolidated balance sheets",
    "Example & Company and subsidiaries consolidated balance sheets 44",
    "Example & Company and subsidiaries consolidated balance sheets show total assets",
])
def test_issuer_prefix_does_not_turn_prose_or_toc_entries_into_headings(text):
    assert detect_statement_heading_type(text) is None
