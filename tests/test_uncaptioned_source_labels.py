from types import SimpleNamespace

import pytest

from financial_statement_extract.table_layout import organize_source_tables
from financial_statement_extract.workbook_validation import audit_balance_completeness
from financial_statement_extract.statements import _parse_statement_section


@pytest.mark.parametrize("printed,displayed", [("Assets", "Assets"), ("Other", "A\nssets")])
def test_indented_balance_grid_restores_only_an_independently_printed_section(printed, displayed):
    raw = [["", "A\nssets", ""], ["", "Cash", "12"], ["", "Liabilities", "3"], ["", "Net assets", "9"]]
    text = [printed, "Cash 12", "Liabilities 3", "Net assets 9", "See Notes to Financial Statements."]
    cells = [
        dict(selected=True, table_id="P1", source_page=1, flavor="stream", statement_type_hint="BalanceSheet",
             row_index=r, column_index=c, raw_text=value)
        for r, row in enumerate(raw) for c, value in enumerate(row)
    ]
    lines = [dict(source_page=1, raw_text=line) for line in text]
    page = SimpleNamespace(page=1, statement_type="BalanceSheet")
    plan = SimpleNamespace(pages=[page], selected_pages=[1])
    frames = {}
    grids, _ = organize_source_tables(cells, lines, frames, plan)
    assert grids[0]["rows"][0][1] == displayed
    assert cells[1]["raw_text"] == "A\nssets"
    if printed == "Assets":
        result = SimpleNamespace(raw_text_rows=lines)
        assert audit_balance_completeness(result, frames["BalanceSheet"], 1)["Status"] == "PASS"
        grids[0]["rows"].pop()
        assert audit_balance_completeness(result, frames["BalanceSheet"], 1)["Status"] == "FAIL"


def test_untitled_income_keeps_first_financial_label_separate_from_navigation_and_issuer():
    lines = ["Table of Contents", "Example Fund, L.P.", "Three Months Ended Six Months Ended",
             "June 30, 2025 June 30, 2025", "Investment Income", "Interest income 12 19"]
    rows = [dict(raw_text=line, line_no=i, source_page=1) for i, line in enumerate(lines, 1)]
    frame, _, _ = _parse_statement_section("IncomeStatement", rows, "Example Fund, L.P.")
    assert frame["RawItem"].tolist() == ["Investment Income", "Interest income"]
    assert list(frame.loc[1, frame.attrs["period_labels"]]) == [12, 19]
