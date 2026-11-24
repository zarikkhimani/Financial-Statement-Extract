import pytest
from openpyxl import load_workbook

from financial_statement_extract import extract_filing
from statements import parse_financial_statements


def fund_text(labels, caption=""):
    return "\n".join(["Statements of Changes in Net Assets", caption, "Total",
                      *(f"{label} {amount}" for label, amount in labels)])


def test_fiscal_quarter_uses_source_dates_and_can_close_below_opening():
    start, end = "Net assets as of Sept. 30, 2025", "Net assets at December 31, 2025"
    text = fund_text([(start, 100), ("Distributions", "(30)"), (end, 70)], "Quarter ended December 31, 2025")
    frames, cells, issues, unmapped = parse_financial_statements(text)
    fund = frames["PartnersCapital"].set_index("RawItem")
    assert fund.attrs["period_labels"] == ["Total"]
    assert (fund.loc[start, "SubCategory"], fund.loc[end, "SubCategory"]) == ("Beginning Balance", "Ending Balance")
    assert [c["parsed_value"] for c in cells] == [100, -30, 70]
    assert not unmapped
    assert not any(i["Check"] == "Dated net-asset balances" for i in issues)


@pytest.mark.parametrize(("dates", "caption"), [
    (["December 31, 2025"], ""),
    (["December 31, 2025", "December 31, 2024"], ""),
    (["December 31, 2025", "December 31, 2025"], ""),
    (["February 30, 2024", "December 31, 2025"], ""),
    (["December 31, 2023", "December 31, 2024", "December 31, 2025"], ""),
    (["December 31, 2024", "December 31, 2025"], "Year ended December 31, 2026"),
    (["December 31, 2024", "December 31, 2025"], "Year ended 2026"),
    (["December 31, 2024", "December 31, 2025"], "Year ended 06/30/2026"),
    (["December 31, 2024", "December 31, 2025"], "Years ended December 31, 2025 and December 31, 2023"),
    (["December 31, 2022", "December 31, 2025"], "Year ended December 31, 2025"),
    (["December 31, 2024", "December 31, 2025"], "Two years ended December 31, 2025"),
    (["December 31, 2024", "December 31, 2025"], "Period from July 1, 2025 to December 31, 2025"),
])
def test_ambiguous_or_conflicting_dates_retain_amounts_for_review(dates, caption):
    entries = []
    for date in dates:
        if entries:
            entries.append(("Contributions", 10))
        entries.append(("Net Assets at " + date, 100))
    frames, cells, issues, unmapped = parse_financial_statements(fund_text(entries, caption))
    rows = frames["PartnersCapital"]
    dates_only = rows[rows.RawItem.str.startswith("Net Assets at")]
    assert dates_only.StandardItem.tolist() == dates_only.RawItem.tolist()
    assert dates_only.MappingRule.tolist() == ["unmapped"] * len(dates)
    assert [r["raw_item"] for r in unmapped] == dates_only.RawItem.tolist()
    assert [c["parsed_value"] for c in cells if c["raw_item"].startswith("Net Assets at")] == [100] * len(dates)
    warning, = (i for i in issues if i["Check"] == "Dated net-asset balances")
    assert warning["Status"] == "WARN" and all(date in warning["Detail"] for date in dates)


@pytest.mark.parametrize("activity", [[], [("Distributions per common share", 2)]])
def test_two_dates_alone_do_not_establish_a_rollforward(activity):
    rows = [("Net assets at 2024-12-31", 100), *activity, ("Net assets at 2025-12-31", 102)]
    _, cells, issues, _ = parse_financial_statements(fund_text(rows))
    dates = [c for c in cells if c["raw_item"].startswith("Net assets at")]
    assert len(dates) == 2 and all(c["mapping_rule"] == "unmapped" for c in dates)
    assert any(i["Check"] == "Dated net-asset balances" and i["Status"] == "WARN" for i in issues)


@pytest.mark.parametrize("continued", [True, False])
def test_pdf_dates_can_span_an_explicit_continuation(continued):
    title = "Statements of Changes in Net Assets"
    pages = [[title, "Total", "Net assets at December 31, 2024 100", "Contributions 10"],
             [title + (" (continued)" if continued else ""), "Total", "Distributions (5)", "Net assets at December 31, 2025 105"]]
    rows = [{"source_page": p, "line_no": i, "raw_text": text} for p, page in enumerate(pages, 1)
            for i, text in enumerate(page, 1)]
    _, cells, issues, _ = parse_financial_statements(rows)
    balances = [c for c in cells if c["raw_item"].startswith("Net assets at")]
    assert [c["parsed_value"] for c in balances] == [100, 105]
    assert [c["mapping_rule"] for c in balances] == ["dated_rollforward_balance" if continued else "unmapped"] * 2
    assert any(i["Check"] == "Dated net-asset balances" for i in issues) == (not continued)


def test_dates_in_balance_labels_cannot_create_period_columns():
    text = """Statements of Changes in Net Assets
Net assets at December 31, 2024 100
Contributions 10
Net assets at December 31, 2025 110"""
    frames, cells, issues, _ = parse_financial_statements(text)
    assert "PartnersCapital" not in frames and not cells
    assert any(i["Check"] == "Statement period detection" and i["Status"] == "FAIL" for i in issues)


def test_dates_in_separate_html_tables_do_not_form_a_rollforward(tmp_path):
    source = tmp_path / "separate.htm"
    source.write_text("""<h2>Statements of Changes in Net Assets</h2>
<table><tr><th></th><th>Class A</th><th>Class B</th><th>Total</th></tr>
<tr><td>Net Assets at December 31, 2024</td><td>50</td><td>50</td><td>100</td></tr>
<tr><td>Contributions</td><td>5</td><td>5</td><td>10</td></tr></table>
<table><tr><th></th><th>Class A</th><th>Class B</th><th>Total</th></tr>
<tr><td>Distributions</td><td>(5)</td><td>(5)</td><td>(10)</td></tr>
<tr><td>Net Assets at December 31, 2025</td><td>50</td><td>50</td><td>100</td></tr></table>""", encoding="utf-8")
    result, output = extract_filing(source, output_dir=tmp_path)
    dates = [c for c in result.parsed_cells if c["raw_item"].startswith("Net Assets at")]
    assert len(dates) == 6 and all(c["mapping_rule"] == "unmapped" for c in dates)
    book = load_workbook(output, read_only=True)
    try:
        warnings = [(r[4], r[5]) for r in book["Review"].values if r[2:4] == ("WARN", "Dated net-asset balances")]
        assert len(warnings) == 2
        assert any(scope == "HTML_0001" and "2024" in detail for scope, detail in warnings)
        assert any(scope == "HTML_0002" and "2025" in detail for scope, detail in warnings)
    finally:
        book.close()
