from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from financial_statement_extract import schedule_geometry
from financial_statement_extract.table_layout import organize_source_tables
from financial_statement_extract.models import StatementPage, StatementPagePlan
from financial_statement_extract.statements import parse_financial_statements


def banded_page(lines, bands, *, header=False):
    spans = [(5, 75), (80, 150), (155, 200), (205, 250), (255, 335)]
    def rect(x, y, bottom):
        return dict(x0=x[0], x1=x[1], top=y, bottom=bottom, height=bottom-y)
    rects = [rect(span, lo, hi) for lo, hi in bands for span in spans]
    if header:
        rects += [rect(span, 51, 52) for span in spans]
    words = [dict(text=t, x0=x, x1=x+min(2*len(t), 50), top=y, bottom=y+7)
             for y, entries in lines for x, t in entries]
    return SimpleNamespace(rects=rects, extract_words=lambda **_: words)


def test_banded_schedule_uses_same_columns_for_presentation_and_analysis(monkeypatch, tmp_path):
    title = "Schedule of Investments"
    first = [(5, [(60, "Example Fund, L.P.")]), (14, [(60, title)]), (22, [(20, "(in thousands)")]),
             (28, [(258, "Fair Value as a")]), (36, [(258, "Percentage of")]),
             (44, [(5, "Investment"), (90, "Asset"), (156, "Geography"), (206, "Fair Value"), (258, "Net Assets")]),
             (55, [(5, "Example Co."), (81, "Equity"), (158, "Americas"), (211, "$125"), (261, "12.5%")]),
             (68, [(5, "Second")]), (77, [(5, "Company"), (159, "APAC"), (211, "75"), (261, "7.5%")]),
             (90, [(211, "200"), (261, "20.0"), (275, "%")])]
    second = [(4, [(5, "Money Fund")]), (13, [(5, "Class A"), (157, "N/A"), (211, "50"), (261, "5.0%")]),
              (29, [(5, "Total"), (211, "$250"), (261, "25.0%")]),
              (41, [(5, "APAC Asia Pacific.")]), (58, [(157, "6")])]
    one = banded_page(first, [(52, 65), (87, 101)], header=True)
    two = banded_page(second, [(2, 23), (26, 39)])
    monkeypatch.setattr(schedule_geometry.pdfplumber, "open", lambda path: nullcontext(SimpleNamespace(pages=[one, two])))
    pages = (StatementPage(1, "data", "ScheduleOfInvestments", title),
             StatementPage(2, "data", "ScheduleOfInvestments", title))
    plan = StatementPagePlan("source.pdf", "auto", (1, 2), (1, 2), (1, 2), pages)
    original = [dict(source_page=n, line_no=i, raw_text=" ".join(v for _, v in entries))
                for n, lines in enumerate((first, second), 1) for i, (_, entries) in enumerate(lines, 1)]
    rows, grids, issues = schedule_geometry.prepare_banded_schedule("source.pdf", original, plan)
    assert [r["Status"] for r in issues] == ["PASS", "PASS"]
    assert grids[0]["rows"][2] == ["Second Company", "", "APAC", "75", "7.5%"]
    assert grids[0]["rows"][3] == ["", "", "", "200", "20.0%"]
    assert grids[1]["rows"][:2] == [["Money Fund Class A", "", "N/A", "50", "5.0%"], ["Total", "", "", "$250", "25.0%"]]
    statements, _, warnings, _ = parse_financial_statements(rows)
    organize_source_tables([], rows, statements, plan, verified_schedule_grids=grids)
    frame = statements["ScheduleOfInvestments"]
    assert frame.attrs["company_name"] == "Example Fund, L.P."
    assert frame.attrs["scale_factor"] == 1000
    assert frame.attrs["period_labels"] == ["Fair Value", "Fair Value as a Percentage of Net Assets"]
    data = frame[frame.RowType == "Data"]
    assert list(data.RawItem) == ["Example Co.", "Second Company", "Money Fund Class A", "Total"]
    assert list(data["Fair Value"]) == [125, 75, 50, 250]
    assert list(data[frame.attrs["period_labels"][-1]]) == pytest.approx([.125, .075, .05, .25])
    assert not warnings

    import pandas as pd
    from openpyxl import load_workbook
    from financial_statement_extract.excel_writer import _write_statement_sheet

    frame.attrs["statement_title"] = ""
    book_path = tmp_path / "schedule.xlsx"
    with pd.ExcelWriter(book_path, engine="xlsxwriter") as writer:
        _write_statement_sheet(writer, "ScheduleOfInvestments", frame)
    book = load_workbook(book_path, read_only=True)
    assert book.sheetnames == ["Schedule of Investments"]
    book.close()

    # A continuation whose positions disagree must keep its original records.
    two.rects = []
    retained, grids, issues = schedule_geometry.prepare_banded_schedule("source.pdf", original, plan)
    assert retained is original and not grids and issues[0]["Status"] == "WARN"
