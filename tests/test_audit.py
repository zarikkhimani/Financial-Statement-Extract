import pandas as pd
import pytest

from financial_statement_extract.audit import run_financial_audits
from financial_statement_extract.pipeline import parse_text_to_result


def _df(rows):
    return pd.DataFrame(rows)


def test_balance_sheet_reconciles():
    bs = _df([
        {"StandardItem": "Total Assets", "MappingRule": "exact_alias", "Context": "ASSET", "2026": 100.0},
        {"StandardItem": "Total Liabilities", "MappingRule": "exact_alias", "Context": "LIABILITY", "2026": 60.0},
        {"StandardItem": "Total Equity", "MappingRule": "exact_alias", "Context": "EQUITY", "2026": 40.0},
    ])
    bs.attrs["unit_label"] = "millions"
    audits = run_financial_audits({"BalanceSheet": bs}, [])
    matches = [x for x in audits if x["Check"] == "Assets = liabilities + equity"]
    assert matches and matches[0]["Status"] == "PASS"


def test_missing_total_is_not_treated_as_zero():
    bs = _df([
        {"StandardItem": "Accounts Receivable, Net", "MappingRule": "exact_alias", "Context": "CURRENT_ASSET", "2026": 100.0},
    ])
    audits = run_financial_audits({"BalanceSheet": bs}, [])
    eq = [x for x in audits if x["Check"] == "Balance sheet equation"]
    assert eq and eq[0]["Status"] == "NOT_TESTED"


@pytest.mark.parametrize("fund_balance", ["Total net assets", "Total net assets (Note 7)"])
def test_fund_printed_grand_total_cannot_mask_an_incorrect_net_asset_balance(fund_balance):
    result = parse_text_to_result(f"""Example Fund
Statements of Assets and Liabilities
(in thousands)
As of December 31, 2026 2025
Total assets 500 450
Total net investment assets 225 (15)
Total liabilities 300 280
{fund_balance} 250 170
Total liabilities and net assets 500 450
""")
    balance_checks = {row["Scope"]: row["Status"] for row in result.financial_audit_rows
                      if row["Check"] == "Assets = liabilities + equity"}
    assert balance_checks == {"2026": "FAIL", "2025": "PASS"}
    assert [c["raw_item"] for c in result.parsed_cells if c["internal_id"] == "BalanceSheet:total_equity"] == [
        fund_balance, fund_balance,
    ]
    assert [row["raw_item"] for row in result.unmapped_rows] == ["Total net investment assets"]
    reviewed = [c for c in result.parsed_cells if c["raw_item"] == "Total net investment assets"]
    assert [(c["period"], c["raw_value"], c["parsed_value"], c["reported_unit_label"]) for c in reviewed] == [
        ("2026", "225", 225, "thousands"), ("2025", "(15)", -15, "thousands"),
    ]
