from types import SimpleNamespace

import pandas as pd
from openpyxl import load_workbook

from financial_statement_extract.excel_writer import _write_statement_sheet
from financial_statement_extract.equity_layout import _ruled_equity_blocks, recover_pdf_equity_tables
from financial_statement_extract.models import StatementPage, StatementPagePlan


def _page_with_wrapped_equity_rows(with_header, *, shift=False):
    edges = [10, 85, 135, 185, 235, 285]
    values = [
        ["Balance as of March 31", "100", "200", "300", "400"],
        ["Shares issued through\nreinvestment", "12", "", "27,473", "27,484"],
        ["Conversion of stock", "", "15", "18", "20"],
    ]
    headings = ["Shares", "Par", "Capital", "Total"]
    words = []

    def add(text, x, top):
        words.append(dict(text=text, x0=x, x1=x+len(text)*2, top=top, bottom=top+5))

    top = 20
    if with_header:
        for i, heading in enumerate(headings):
            add(heading, edges[i+1]+4, 10)
    rules = []
    for i, row in enumerate(values):
        y = top + 22*i
        cells = [(left, y, right, y+22) for left, right in zip(edges, edges[1:])]
        rules.append(SimpleNamespace(cells=cells, bbox=(edges[0], y, edges[-1], y+22)))
        for j, text in enumerate(row):
            for line_no, line in enumerate(text.splitlines()):
                add(line, edges[j]+3 + (50 if shift and i == 1 and j == 3 else 0), y+2+line_no*6)
    page = SimpleNamespace(extract_words=lambda **_: words)
    table = SimpleNamespace(rows=rules, extract=lambda **_: values, bbox=(edges[0], top, edges[-1], top+66))
    return page, table


def test_ruled_equity_preserves_sparse_components_and_continuation_headers():
    page, table = _page_with_wrapped_equity_rows(True)
    first, = _ruled_equity_blocks(page, [table], None)
    other, grid = _page_with_wrapped_equity_rows(False)
    continuation, = _ruled_equity_blocks(other, [grid], first)
    assert continuation["rows"][0] == ["", "Shares", "Par", "Capital", "Total"]
    assert continuation["rows"][2] == ["Shares issued through reinvestment", "12", "", "27,473", "27,484"]
    assert not _ruled_equity_blocks(other, [grid], None)


def test_ruled_equity_rejects_an_amount_in_a_different_printed_column():
    page, table = _page_with_wrapped_equity_rows(True, shift=True)
    assert not _ruled_equity_blocks(page, [table], None)


def test_ruled_equity_exports_context_from_title_only_page_and_original_table(monkeypatch, tmp_path):
    title = "Changes in Net Assets"
    unit = "(in thousands, except share data)"
    period = "For the fiscal years ending on the last Saturday of June"
    front = SimpleNamespace(extract_words=lambda **_: [], find_tables=lambda: [],
                            extract_text=lambda: "\n".join([title, period, unit]))
    page, table = _page_with_wrapped_equity_rows(True)
    page.width = 300
    page.find_tables = lambda: [table]
    page.extract_text = lambda: "(Unaudited)"

    class PDF:
        pages = [front, page]
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass

    monkeypatch.setattr("financial_statement_extract.equity_layout.pdfplumber.open", lambda _: PDF())
    kind = "PartnersCapital"
    plan = StatementPagePlan("file.pdf", "manual", (1, 2), (1, 2), (1, 2), (
        StatementPage(1, "title", kind, title), StatementPage(2, "data", kind, title)))
    originals = [dict(table_id="raw", source_order=0, source_page=2, statement_type=kind,
                      rows=[["Balance as of March 31", "100", "200", "300", "400"]],
                      source_context=["(Unaudited)"])]
    frame = pd.DataFrame()
    frame.attrs.update(statement_type=kind, statement_title=title)
    tables, _ = recover_pdf_equity_tables("file.pdf", originals, {kind: frame}, plan)
    assert tables[0]["flavor"] == "equity_ruled"
    assert tables[0]["source_context"] == [period, unit, "(Unaudited)"]
    path = tmp_path / "captions.xlsx"
    with pd.ExcelWriter(path, engine="xlsxwriter") as writer:
        _write_statement_sheet(writer, kind, frame)
    book = load_workbook(path, read_only=True)
    try:
        sheet = book["Changes in Net Assets"]
        assert [sheet[f"C{row}"].value for row in range(8, 11)] == [period, unit, "(Unaudited)"]
        assert sheet["D13"].value == 12 and sheet["F13"].value == 27473
    finally:
        book.close()
