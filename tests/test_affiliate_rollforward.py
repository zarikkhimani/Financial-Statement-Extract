from types import SimpleNamespace

import pandas as pd
from openpyxl import load_workbook

from financial_statement_extract.excel_writer import _write_statement_sheet
from financial_statement_extract.affiliate_rollforward import _amount, restore_affiliate_grids
from financial_statement_extract.detection import page_evidence
from financial_statement_extract.models import StatementPage, StatementPagePlan


def test_affiliate_movement_columns_keep_reported_dashes_and_wrapped_amounts(tmp_path):
    kind = "ScheduleOfInvestments"
    caption = "Controlled, Affiliated Investments during the six months ended June 30, 2025"
    columns = ["Company", "Fair Value at December 31, 2024", "Gross Additions", "Gross Reductions",
               "Net Change In Unrealized Gain/(Loss)", "Fair Value at June 30, 2025", "Dividend Income", "Other Income"]
    amounts = ["$ 3,500", "$ 40", "$ -", "$ (24)", "3,51\n$ 6", "$ -", "$ 14"]
    lines = [caption, "Fair Fair Value Value Gross Gross Additions Reductions Unrealized",
             "Company Beginning End Dividend Income Other Income", "3,51",
             "Issuer A $ 3,500 $ 40 $ - $ (24) $ 6 $ - $ 14", "3,51",
             "Total $ 3,500 $ 40 $ - $ (24) $ 6 $ - $ 14"]
    assert page_evidence(2, "\n".join(lines), False).inferred_type == kind
    assert page_evidence(2, "Note 8. Valuation\n" + "\n".join(lines), False).inferred_type == ""
    assert page_evidence(2, "\n".join(lines[:3]), False).inferred_type == ""
    assert _amount(["24", "12"]) is None and _amount(["12,43", "5"]) == "12,435"
    printed_unit = "(Amounts in thousands)"
    source = [dict(source_page=1, line_no=i, raw_text=s) for i, s in enumerate(["Schedule of Investments", printed_unit], 1)]
    source += [dict(source_page=2, line_no=i, raw_text=s) for i, s in enumerate(lines, 1)]
    table = [columns, ["Issuer A", *amounts], ["Total", *amounts]]
    raw = [dict(table_id="P_TEST", source_page=2, row_index=r, column_index=c, raw_text=value,
                selected=False, flavor="pdfplumber") for r, row in enumerate(table) for c, value in enumerate(row)]
    pages = tuple(StatementPage(n, "data", kind, "Schedule of Investments", statement_types=(kind,)) for n in (1, 2))
    plan = StatementPagePlan("fund.pdf", "manual", (1, 2), (1, 2), (), pages)
    blocks, audit = restore_affiliate_grids([], raw, source, plan, [])
    assert len(blocks) == len(audit) == 1
    grid = blocks[0]
    assert grid["rows"][1][1:] == ["$ 3,500", "$ 40", "$ -", "$ (24)", "$ 3,516", "$ -", "$ 14"]
    assert [r["line_no"] for r in grid["row_sources"][1]] == [4, 5]
    assert grid["unit_source_page"] == 1 and grid["source_context"] == [caption, printed_unit]
    assert grid["source_table_ids"] == ["P_TEST"]
    assert restore_affiliate_grids([], raw, source, plan, [SimpleNamespace(pages=(2,))]) == ([], [])
    bad = [dict(c, raw_text="$ 15") if c["row_index"] == 1 and c["column_index"] == 7 else c for c in raw]
    assert restore_affiliate_grids([], bad, source, plan, []) == ([], [])
    extra = dict(source_page=2, line_no=8, raw_text="Another investment 400 20 10 8")
    assert restore_affiliate_grids([], raw, [*source, extra], plan, []) == ([], [])
    sheet = pd.DataFrame()
    sheet.attrs.update(source_tables=blocks, statement_title="Schedule of Investments", company_name="Fund")
    dest = tmp_path / "test.xlsx"
    with pd.ExcelWriter(dest, engine="xlsxwriter") as writer:
        _write_statement_sheet(writer, kind, sheet)
    with dest.open("rb") as file:
        book = load_workbook(file, read_only=True)
        displayed = list(book.worksheets[0].values)
        book.close()
    for label in ("Issuer A", "Total"):
        row = next(r for r in displayed if label in r)
        assert row[2:] == (label, 3500, 40, "$ -", -24, 3516, "$ -", 14)
