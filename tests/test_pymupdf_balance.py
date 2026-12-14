"""A second reader may append only a complete, source-matched balance-sheet suffix."""
from copy import deepcopy
from types import SimpleNamespace
import sys

import pandas as pd
import pytest
from openpyxl import load_workbook

from financial_statement_extract.pymupdf_balance import _verified_extension, recover_balance_suffix


DATES = ["December 31, 2023", "December 31, 2022"]
HEADER = ["", *DATES]
PREFIX = [HEADER, ["Assets", "", ""], ["Cash", "25.5", "20"], ["Liabilities", "", ""], ["Debt", "5", "4"]]
EXTRA = [["Equity", "", ""], ["Common stock, 50 shares outstanding", "10", "9"],
         ["Accumulated loss", "(2.5)", "(3)"], ["Other equity", "13", "10"], ["Total equity", "20.5", "16"]]
SOURCE = [" ".join(DATES), "Assets", "Cash 25.5 20", "Liabilities", "Debt 5 4", "Equity",
          "Common stock, 50 shares", "outstanding 10 9", "Accumulated loss (2.5) (3)",
          "Other equity 13 10", "Total equity 20.5 16", "See accompanying notes."]


def test_accepts_only_trailing_rows_and_preserves_independent_label_spacing():
    grid = deepcopy(PREFIX + EXTRA)
    grid[6][0] = "Common stock, 50 sharesoutstanding"
    assert _verified_extension(PREFIX, DATES, grid, SOURCE) == EXTRA


def test_american_tower_nine_amount_rows_keep_signs_dates_and_currency_columns():
    # Source transcription, 2023 10-K, PDF page 96, December 2023 then December 2022.
    rows = [
        ["EQUITY (shares in thousands):", "", "", "", ""],
        ["Common stock", "", "4.8", "", "4.8"],
        ["Additional paid-in capital", "", "14,872.9", "", "14,689.0"],
        ["Distributions in excess of earnings", "", "(3,638.8)", "", "(2,101.9)"],
        ["Accumulated other comprehensive loss", "", "(5,739.5)", "", "(5,718.3)"],
        ["Treasury stock (11,004 shares at cost)", "", "(1,301.2)", "", "(1,301.2)"],
        ["Total American Tower Corporation equity", "", "4,198.2", "", "5,572.4"],
        ["Noncontrolling interests", "", "6,667.2", "", "6,836.1"],
        ["Total equity", "", "10,865.4", "", "12,408.5"],
        ["TOTAL", "$", "66,027.6", "$", "67,194.5"],
    ]
    prefix = [["", "", DATES[0], "", DATES[1]], ["ASSETS", "", "", "", ""],
              ["Total liabilities", "", "55,162.2", "", "54,786.0"]]
    lines = [" ".join(filter(None, row)) for row in prefix + rows] + ["See accompanying notes."]
    assert _verified_extension(prefix, DATES, prefix + rows, lines) == rows
    cells = deepcopy(rows)
    cells[-1][2], cells[-1][4] = cells[-1][4], cells[-1][2]
    assert _verified_extension(prefix, DATES, prefix + cells, lines) == []


@pytest.mark.parametrize("mutation", ["header", "date_order", "prefix", "missing", "extra", "repeat",
                                      "period_shift", "sign", "wrong_label", "split_number", "missing_notes"])
def test_rejects_ambiguous_or_incomplete_grids(mutation):
    rows, source = deepcopy(PREFIX + EXTRA), SOURCE.copy()
    if mutation == "header":
        source[0] = "Other dates"
    elif mutation == "date_order":
        rows[0][1:] = reversed(DATES)
    elif mutation == "prefix":
        rows[2][1] = "26.5"
    elif mutation == "missing":
        rows.pop(-2)
    elif mutation == "extra":
        rows.append(["Other item", "3", "3"])
    elif mutation == "repeat":
        rows.insert(-1, rows[-2])
    elif mutation == "period_shift":
        rows[-1][1:] = reversed(rows[-1][1:])
    elif mutation == "sign":
        rows[-3][1] = "2.5"
    elif mutation == "wrong_label":
        rows[-1][0] = "Total debt"
    elif mutation == "split_number":
        rows[-2][1:] = ["1", "310"]
    else:
        source.pop()
    assert _verified_extension(PREFIX, DATES, rows, source) == []


def setup_table():
    table = dict(table_id="raw", source_page=1, statement_type="BalanceSheet", rows=deepcopy(PREFIX),
                 row_bounds=[None] * len(PREFIX), spans=[], flavor="stream")
    frame = pd.DataFrame()
    frame.attrs.update(source_tables=[table], period_labels=DATES)
    plan = SimpleNamespace(selected_pages=(1,), pages=[SimpleNamespace(
        page=1, statement_type="BalanceSheet", statement_types=("BalanceSheet",))])
    return [table], frame, plan, [dict(source_page=1, raw_text=line) for line in SOURCE]


def test_missing_optional_engine_preserves_the_grid_and_explains_why(monkeypatch):
    tables, frame, plan, rows = setup_table()
    monkeypatch.setitem(sys.modules, "pymupdf", None)
    result, audit = recover_balance_suffix("unused.pdf", tables, frame, plan, rows)
    assert result is tables and frame.attrs["source_tables"][0] is tables[0]
    assert audit[0]["Status"] == "INFO" and "unavailable" in audit[0]["Detail"]
    tables[0]["rows"].extend(EXTRA)
    assert recover_balance_suffix("unused.pdf", tables, frame, plan, rows) == (tables, [])


def test_ruled_pdf_supplies_the_suffix_and_cell_positions(tmp_path, monkeypatch):
    pymupdf = pytest.importorskip("pymupdf")
    path = tmp_path / "balance.pdf"
    grid = PREFIX + EXTRA
    columns = [40, 296, 432, 570]
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text((40, 18), "Example Corporation", fontsize=9)
        page.insert_text((40, 33), "CONSOLIDATED BALANCE SHEETS", fontsize=9)
        page.insert_text((40, 47), "(In millions)", fontsize=9)
        for i, row in enumerate(grid):
            y = 55 + i * 26
            page.draw_line((columns[0], y), (columns[-1], y))
            for x, value in zip(columns, row):
                page.insert_text((x + 4, y + 16), value, fontsize=9)
        bottom = 55 + len(grid) * 26
        page.draw_line((columns[0], bottom), (columns[-1], bottom))
        for x in columns:
            page.draw_line((x, 55), (x, bottom))
        page.insert_text((40, bottom + 22), "See accompanying notes.", fontsize=9)
        doc.save(path)
    tables, frame, plan, rows = setup_table()
    recovered, audit = recover_balance_suffix(path, tables, frame, plan, rows)
    assert audit[0]["Status"] == "INFO"
    assert recovered[0]["rows"] == grid and tables[0]["rows"] == PREFIX
    assert frame.attrs["source_tables"][0] is recovered[0]
    origin = recovered[0]["pymupdf_extension"]
    assert origin["first_row_index"] == len(PREFIX) and origin["source_page"] == 1
    assert len(origin["cell_boxes_top_left"]) == len(EXTRA)

    # Exercise the public export with a deliberately truncated primary table.
    # The PDF, page text, second reader, completeness audit and Excel writer are real.
    from financial_statement_extract import balance_layout, extract_filing
    from financial_statement_extract import pipeline
    primary = [dict(table_id="primary", source_page=1, selected=True, flavor="stream",
                    source_title="CONSOLIDATED BALANCE SHEETS", statement_type_hint="BalanceSheet",
                    row_index=i, column_index=j, raw_text=value)
               for i, row in enumerate(PREFIX) for j, value in enumerate(row)]
    monkeypatch.setattr(pipeline, "extract_tables_pdfplumber", lambda *_: ([], [], []))
    monkeypatch.setattr(pipeline, "extract_tables_camelot", lambda *_: (primary, [], []))
    monkeypatch.setattr(balance_layout, "recover_pdf_balance_tables", lambda _, tables, *args: (tables, []))
    exported, saved = extract_filing(path, pages="1", output_dir=tmp_path)
    assert exported.statement_tables[0]["rows"] == grid
    assert exported.raw_table_cells == primary
    book = load_workbook(saved, read_only=True)
    try:
        amounts = list(book["CONSOLIDATED BALANCE SHEETS"].values)
        assert any(row[2:5] == ("Accumulated loss", -2.5, -3) for row in amounts)
        assert any("PyMuPDF balance-sheet recovery" in row for row in book["Review"].values)
    finally:
        book.close()

    original_find = pymupdf.Page.find_tables

    def duplicate(page, **kwargs):
        found = original_find(page, **kwargs)
        return SimpleNamespace(tables=found.tables * 2)

    monkeypatch.setattr(pymupdf.Page, "find_tables", duplicate)
    tables, frame, plan, rows = setup_table()
    result, audit = recover_balance_suffix(path, tables, frame, plan, rows)
    assert result is tables and audit[0]["Status"] == "WARN"
    result, audit = recover_balance_suffix(tmp_path / "unreadable.pdf", tables, frame, plan, rows)
    assert result is tables and audit[0]["Status"] == "ERROR"
