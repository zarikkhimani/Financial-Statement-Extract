from dataclasses import replace
from types import SimpleNamespace

import pandas as pd
from openpyxl import load_workbook

from financial_statement_extract.excel_writer import _write_statement_sheet
from financial_statement_extract.schedule_source_rows import retain_missing_schedule_rows
from financial_statement_extract.models import StatementPage, StatementPagePlan


def test_gridless_pages_keep_only_corroborated_literal_rows_with_source_coordinates(tmp_path):
    kind = "ScheduleOfInvestments"
    first = dict(source_page=1, source_order=0, table_id="P1", statement_type=kind, source_title="Schedule of Investments",
                 flavor="pdfplumber", rows=[["Alpha", "87"]], spans=[], source_context=[])
    last = {**first, "source_page": 6, "table_id": "P6", "rows": [["Omega", "65"]]}
    sheet = pd.DataFrame()
    sheet.attrs.update(source_tables=[first, last], statement_title=first["source_title"], company_name="Test Fund")
    tables = [first, last]
    pages = tuple(StatementPage(n, "data", kind, first["source_title"], statement_types=(kind,)) for n in range(1, 7))
    pages = tuple(replace(p, statement_types=(kind, "CashFlowStatement")) if p.page == 5 else p for p in pages)
    plan = StatementPagePlan("fund.pdf", "manual", tuple(range(1, 7)), tuple(range(1, 7)), (), pages)
    words = ["(in thousands)", "Middle Fund Preferred 5/2032 -", "LLC equity $ 90 4.0 %", "80 3.5%",
             "27,51 26,881 56.8%", "0", "(2) At December 31, the reference rate was 3.2 percent.",
             "Unconfirmed holding 47 9.8%"]
    source = [dict(source_page=p, line_no=i, raw_text=text) for p in range(1, 7)
              for i, text in enumerate(words if p != 4 else [words[6]], 1)]
    rows = [["Middle Fund\nLLC", "Preferred\nequity", "5/2032 -", "$", "90", "4.0", "%"],
            ["", "80", "3.5%"], ["", "27,51\n0", "26,881", "56.8", "%"],
            ["(2) At December 31, the reference rate was 3.2 percent.", "", ""]]
    raw = [dict(source_page=p, row_index=r, column_index=c, raw_text=text, table_id=f"P{p}_{flavor}",
                selected=False, flavor=flavor) for p in range(1, 7) for flavor in ("pdfplumber", "lattice")
           for r, row in enumerate(rows) for c, text in enumerate(row)]
    before = [dict(r) for r in raw]
    partial = [SimpleNamespace(pages=(3,))]
    issues = retain_missing_schedule_rows(tables, {kind: sheet}, plan, source, raw, partial)
    assert raw == before
    assert first is tables[0] and last is tables[-1]
    assert [g["source_page"] for g in tables] == [1, 2, 6]
    assert sheet.attrs["source_tables"] == tables
    retained = tables[1]
    assert retained["rows"] == [[s] for s in words[1:6]]
    assert retained["row_sources"] == [[{"source_page": 2, "line_no": i}] for i in range(2, 7)]
    assert retained["source_table_ids"] == ["P2_lattice", "P2_pdfplumber"]
    assert retained["source_context"] == ["PDF page 2. Source lines retained. Review column assignments.", "(in thousands)"]
    assert len(issues) == 1 and issues[0]["Status"] == "WARN" and issues[0]["Scope"] == "Page 2"
    assert not retain_missing_schedule_rows(tables, {kind: sheet}, plan, source, raw, partial)

    path = tmp_path / "schedule.xlsx"
    with pd.ExcelWriter(path, engine="xlsxwriter") as writer:
        _write_statement_sheet(writer, kind, sheet)
    workbook = load_workbook(path, read_only=True)
    try:
        out = list(workbook.worksheets[0].values)
        assert [r[2] for r in out if r[2] in words[1:6]] == words[1:6]
        assert all(all(v is None for v in r[3:]) for r in out if r[2] in words[1:6])
        assert any(r[2] == retained["source_context"][0] for r in out)
        assert any(r[2:] == ("Alpha", 87) for r in out)
        assert any(r[2:] == ("Omega", 65) for r in out)
    finally:
        workbook.close()
