from contextlib import closing

from openpyxl import load_workbook
import pytest

from financial_statement_extract import extract_filing
from pdf_fixture import write_text_pdf
from financial_statement_extract.structure import detect_statement_heading_type


@pytest.mark.parametrize("pages", ["auto", "1"])
def test_unfamiliar_income_caption_without_periods_keeps_source_values(tmp_path, pages):
    source = write_text_pdf(tmp_path / "undated.pdf", [b"""BT /F1 10 Tf 20 TL 50 740 Td
        (Operating performance exhibit) Tj T*
        (Revenue) Tj 250 0 Td (150) Tj -250 -20 Td
        (Operating expenses) Tj 250 0 Td (120) Tj -250 -20 Td
        (Net income) Tj 250 0 Td (30) Tj ET"""])
    result, path = extract_filing(source, pages=pages, output_dir=tmp_path / "out")
    assert result.page_plan.selected_pages == (1,)
    assert result.page_plan.pages[0].statement_type == "IncomeStatement"
    assert result.status == "partial"
    assert result.partial_issues[0].code == "unresolved_statement_columns"
    assert not result.statements["IncomeStatement"].attrs["period_labels"]
    with closing(load_workbook(path, read_only=True, data_only=True)) as book:
        rows = [[str(v) for v in row if v is not None] for row in book["Income Statement"].values]
        assert any("Revenue" in " ".join(row) and "150" in " ".join(row) for row in rows)
        assert any("Net income" in " ".join(row) and "30" in " ".join(row) for row in rows)


def test_dated_standalone_title_rejects_reference_and_contents_entry():
    title = "Consolidated Schedule of Investments as of 2025-06-30 (Unaudited)"
    assert detect_statement_heading_type(title) == "ScheduleOfInvestments"
    assert detect_statement_heading_type(title + " 6") is None
    assert detect_statement_heading_type("See the " + title) is None


def test_company_line_immediately_before_a_title_stays_outside_the_section():
    from financial_statement_extract.detection import source_headings

    caption = "Consolidated Statements of Changes in Net Assets"
    assert source_headings(["Example and Subsidiaries", caption, "Net assets 50 40"]) == [(1, "PartnersCapital", caption)]
