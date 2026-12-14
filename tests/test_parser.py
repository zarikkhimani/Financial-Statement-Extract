from financial_statement_extract.statements import parse_financial_statements


def test_wrapped_weighted_average_share_label_stays_with_its_figures():
    text = ("Consolidated Statements of Operations\nYears ended December 31, 2023 2022 2021\n"
            "Revenue 100 90 80\nWEIGHTED-AVERAGE SHARES\n"
            "OUTSTANDING-BASIC AND DILUTED 81,916,663 74,482,176 68,960,923")
    _, cells, _, _ = parse_financial_statements(text)
    shares = [c for c in cells if c["raw_item"] == "WEIGHTED-AVERAGE SHARES OUTSTANDING-BASIC AND DILUTED"]
    assert [(c["period"], c["parsed_value"], c["internal_id"]) for c in shares] == [
        ("2023", 81916663, ""), ("2022", 74482176, ""), ("2021", 68960923, ""),
    ]


def test_two_year_cash_flow_does_not_invent_third_year():
    text = """Example Company
Statements of Cash Flows
Years Ended December 31, 2026 2025
Operating Activities
Net income 100 90
Net increase in cash and cash equivalents 20 10
Cash and cash equivalents at beginning of period 30 20
Cash and cash equivalents at end of period 50 30
"""
    statements, cells, issues, unmapped = parse_financial_statements(text)
    df = statements["CashFlowStatement"]
    assert df.attrs["period_labels"] == ["2026", "2025"]
    assert "2024" not in df.columns


def test_three_year_statement_reads_three_source_years():
    text = """Example Company
Income Statements
Years Ended December 31, 2026 2025 2024
Revenue 300 250 200
Net income 30 20 10
"""
    statements, *_ = parse_financial_statements(text)
    df = statements["IncomeStatement"]
    assert df.attrs["period_labels"] == ["2026", "2025", "2024"]


def test_interim_statement_preserves_repeated_year_columns_and_sec_company_name():
    text = """Table of Contents
Part I. FINANCIAL INFORMATION
Item 1. Financial Statements
CONSOLIDATED STATEMENTS OF COMPREHENSIVE INCOME (unaudited)
Comerica Incorporated and Subsidiaries
Three Months Ended June 30, Six Months Ended June 30,
(in millions) 2025 2024 2025 2024
INTEREST INCOME
Interest income 30 28 60 55
Net income 15 14 30 27
"""
    statements, *_ = parse_financial_statements(text)
    df = statements["IncomeStatement"]

    assert df.attrs["company_name"] == "Comerica Incorporated and Subsidiaries"
    assert df.attrs["period_labels"] == [
        "Three Months Ended June 30, 2025",
        "Three Months Ended June 30, 2024",
        "Six Months Ended June 30, 2025",
        "Six Months Ended June 30, 2024",
    ]
    net_income = df[df["RawItem"] == "Net income"].iloc[0]
    assert list(net_income[df.attrs["period_labels"]]) == [15, 14, 30, 27]
    assert "INTEREST INCOME" in set(df.loc[df["RowType"] == "Section", "RawItem"])
    assert "Interest income" in set(df.loc[df["RowType"] == "Data", "RawItem"])


def test_missing_period_header_causes_no_invention():
    text = """Example Company
Income Statements
Revenue 300 250
Net income 30 20
"""
    statements, cells, issues, unmapped = parse_financial_statements(text)
    assert "IncomeStatement" not in statements
    assert any(row["Check"] == "Statement period detection" and row["Status"] == "FAIL" for row in issues)


def test_private_equity_partner_capital_statement_supported():
    text = """Example Fund LP
Statement of Changes in Partners' Capital
Years Ended December 31, 2026 2025
Capital contributions 100 80
Distributions (20) (10)
Ending balance 500 420
"""
    statements, *_ = parse_financial_statements(text)
    assert "PartnersCapital" in statements
    assert "Capital Contributions" in set(statements["PartnersCapital"]["StandardItem"])


def test_schedule_of_investments_uses_cost_and_fair_value_columns():
    text = """Example Fund LP
Schedule of Investments
December 31, 2026
Cost Fair Value
Company A 100 120
Company B 50 45
"""
    statements, *_ = parse_financial_statements(text)
    df = statements["ScheduleOfInvestments"]
    assert df.attrs["period_labels"] == ["Cost", "Fair Value"]
    assert list(df["StandardItem"]) == ["Company A", "Company B"]
    assert list(df["Fair Value"]) == [120.0, 45.0]


def test_schedule_withholds_an_amount_column_that_received_a_percentage():
    text = ("Example Fund\nSchedule of Investments\nCost Fair Value\n"
            "Company A 100 120\nTotal First Lien Senior Secured 041 037 ,630 224.3%")
    frame, cells, issues, _ = parse_financial_statements(text)
    assert list(frame["ScheduleOfInvestments"]["RawItem"]) == ["Company A"]
    assert [(c["period"], c["parsed_value"]) for c in cells] == [("Cost", 100), ("Fair Value", 120)]
    warning = next(i for i in issues if i["Check"] == "Investment schedule column alignment")
    assert warning["Status"] == "WARN" and "Fair Value" in warning["Detail"]
    assert "Total First Lien Senior Secured 041 037 ,630 224.3%" in warning["Detail"]


def test_schedule_matches_stated_currency_and_percentage_units_to_their_columns():
    text = ("Example Fund\nSchedule of Investments\nCost Fair Value % of Net Assets\n"
            "Company A $95 $100 4.8%\nCompany B $80 $90 $5")
    frame, cells, issues, _ = parse_financial_statements(text)
    assert list(frame["ScheduleOfInvestments"]["RawItem"]) == ["Company A"]
    assert [(c["period"], c["parsed_value"]) for c in cells] == [
        ("Cost", 95), ("Fair Value", 100), ("% of Net Assets", .048),
    ]
    warning = next(i for i in issues if i["Check"] == "Investment schedule column alignment")
    assert "Currency amount '$5'" in warning["Detail"] and "% of Net Assets" in warning["Detail"]


def test_section_header_is_not_merged_into_line_item():
    text = """Example Company
Income Statements
Years Ended December 31, 2026 2025
Other income (expense):
Interest expense (10) (8)
Net income 90 80
"""
    statements, *_ = parse_financial_statements(text)
    df = statements["IncomeStatement"]

    assert "Other income (expense):" in set(df.loc[df["RowType"] == "Section", "RawItem"])
    interest = df[df["RawItem"] == "Interest expense"].iloc[0]
    assert interest["2026"] == -10
    assert interest["2025"] == -8


def test_equity_row_with_years_in_description_is_not_dropped():
    text = """Example Company
Balance Sheets
As of December 31,
2026 2025
Assets
Cash and cash equivalents 100 90
Total assets 100 90
Liabilities and Stockholders' Equity
Stockholders' equity:
Common stock, shares outstanding at December 31, 2026 and December 31, 2025 60 50
Total stockholders' equity 60 50
Total liabilities and stockholders' equity 100 90
"""
    statements, *_ = parse_financial_statements(text)
    df = statements["BalanceSheet"]

    common_stock = df[df["RawItem"].str.startswith("Common stock", na=False)]
    assert len(common_stock) == 1
    periods = df.attrs["period_labels"]
    assert common_stock.iloc[0][periods[0]] == 60
    assert common_stock.iloc[0][periods[1]] == 50

def test_statement_of_income_loss_title_is_supported():
    text = """Telesat Corporation
Consolidated Statements of Income (Loss)
For the years ended December 31,
(in thousands of Canadian dollars) Notes 2022 2021 2020
(Note 3) (Note 3)
Revenue 759169 758212 820468
Net income (loss) (80117) 155025 244820
(80117) 155025 244820
Net income (loss) per common share
Basic (1.90) 1.89 4.95
"""
    statements, *_ = parse_financial_statements(text)
    df = statements["IncomeStatement"]
    assert df.attrs["period_labels"] == ["2022", "2021", "2020"]
    assert df.attrs["raw_unit_note"] == "(in thousands of Canadian dollars)"
    assert "Revenue" in set(df["StandardItem"])
    assert not any(str(label).startswith("(Note") or str(label).startswith("(80117)") for label in df["RawItem"])


def test_formation_date_is_not_an_extra_reporting_period():
    text = """VistaOne, L.P.
Consolidated Statements of Operations
Period from
September 30, 2024
Year Ended (Date of Formation) to
December 31, 2025 December 31, 2024
Interest income 7546772 -
Net investment loss (41851656) -
"""
    statements, *_ = parse_financial_statements(text)
    df = statements["IncomeStatement"]
    assert df.attrs["period_labels"] == ["December 31, 2025", "December 31, 2024"]
    assert len(df[df["RowType"] == "Data"]) == 2


def test_sec_browser_header_is_not_used_as_company_name():
    text = """8/16/23, 6:38 PM sec.gov/Archives/example.htm
Table of Contents
Telesat Corporation
Consolidated Balance Sheets
December 31, 2022 December 31, 2021
Assets
Cash and cash equivalents 100 90
Total assets 100 90
"""
    statements, *_ = parse_financial_statements(text)
    assert statements["BalanceSheet"].attrs["company_name"] == "Telesat Corporation"

def test_section_label_without_colon_is_not_merged_into_first_line_item():
    text = """Example Fund
Statements of Operations
Years Ended December 31, 2026 2025
Investment Income
Interest income 10 9
Expenses
Professional fees 2 1
"""
    statements, *_ = parse_financial_statements(text)
    df = statements["IncomeStatement"]
    assert {"Investment Income", "Expenses"}.issubset(set(df.loc[df["RowType"] == "Section", "RawItem"]))
    assert {"Interest income", "Professional fees"}.issubset(set(df.loc[df["RowType"] == "Data", "RawItem"]))


def test_per_share_heading_stays_separate_from_earnings_and_share_counts():
    text = """Example Fund
Statements of Operations
Three months ended June 30, Nine months ended June 30,
2026 2025 2026 2025
Net income 10 9 30 27
Per Common Share Data
Basic and diluted earnings (loss) per common share (Note 10) 0.22 0.34 0.29 1.05
Dividends and distributions declared per common share 0.33 0.39 1.05 1.26
Basic and diluted weighted average common shares outstanding (Note 10) 260,446,791 266,844,118 262,271,073 265,882,773
"""
    statements, *_ = parse_financial_statements(text)
    frame = statements['IncomeStatement']
    heading = frame[frame.RawItem == 'Per Common Share Data'].iloc[0]
    assert heading.RowType == 'Section'
    data = frame[frame.RowType == 'Data']
    assert data.iloc[1].RawItem == 'Basic and diluted earnings (loss) per common share (Note 10)'
    periods = frame.attrs['period_labels']
    assert list(data.iloc[1][periods]) == [0.22, 0.34, 0.29, 1.05]
    assert list(data.iloc[-1][periods]) == [260446791, 266844118, 262271073, 265882773]
    assert data.iloc[1].StandardItem == "Basic and Diluted Earnings Per Share"
    assert data.iloc[-1].MappingRule == "unmapped"


def test_bare_eps_bases_require_the_earnings_heading_and_stop_at_share_counts():
    text = """Statements of Income
Years ended December 31, 2025 2024
Net income 25 20
Net income (loss) per common share
Basic (1.00) 0.50
Diluted (1.00) 0.48
Weighted-average shares outstanding
Basic 100 95
Diluted 105 96"""
    _, cells, _, _ = parse_financial_statements(text)
    data = [c for c in cells if c["period"] == "2025" and c["raw_item"] in {"Basic", "Diluted"}]
    assert [(c["standard_item"], c["parsed_value"]) for c in data] == [
        ("Basic Earnings Per Share", -1), ("Diluted Earnings Per Share", -1), ("Basic", 100), ("Diluted", 105)]
    assert [c["mapping_rule"] for c in data] == ["eps_heading", "eps_heading", "unmapped", "unmapped"]


def test_equinix_eps_amounts_and_share_counts_have_distinct_units():
    # Equinix 2023 Form 10-K, Consolidated Statements of Operations, F-5.
    text = """Consolidated Statements of Operations
(in thousands, except per share data)
Years Ended December 31,
2023 2022 2021
Earnings per share ("EPS") attributable to common shareholders:
Basic EPS $ 10.35 $ 7.69 $ 5.57
Weighted-average shares for basic EPS 93,615 91,569 89,772
Diluted EPS $ 10.31 $ 7.67 $ 5.53
Weighted-average shares for diluted EPS 94,009 91,828 90,409"""
    frames, cells, _, _ = parse_financial_statements(text)
    eps = frames["IncomeStatement"].set_index("StandardItem")
    assert eps.loc["Basic Earnings Per Share", ["2023", "2022", "2021"]].tolist() == [10.35, 7.69, 5.57]
    assert eps.loc["Diluted Earnings Per Share", ["2023", "2022", "2021"]].tolist() == [10.31, 7.67, 5.53]
    assert {c["reported_scale_factor"] for c in cells if c["standard_item"].endswith("Earnings Per Share")} == {1}
    shares = [c for c in cells if c["raw_item"].startswith("Weighted-average")]
    assert len(shares) == 6 and all(c["reported_scale_factor"] == 1000 and c["mapping_rule"] == "unmapped" for c in shares)


def test_wrapped_equity_description_with_dates_remains_one_row():
    text = """Example Fund
Consolidated Statements of Assets and Liabilities
December 31, 2025 December 31, 2024
Assets
Cash and cash equivalents 100 90
Total Assets 100 90
Net Assets Consist of
Limited partnership units - Class A-B, unlimited units authorized (8,305,934 and
0 units issued and outstanding as of December 31, 2025 and December 31, 2024,
respectively) 247849398 -
Net Assets 247849398 100000
"""
    statements, *_ = parse_financial_statements(text)
    df = statements["BalanceSheet"]
    unit_rows = df[df["RawItem"].str.startswith("Limited partnership units", na=False)]
    assert len(unit_rows) == 1
    assert unit_rows.iloc[0]["December 31, 2025"] == 247849398
    assert not any(str(label).strip().lower() == "respectively)" for label in df["RawItem"])

def test_liabilities_and_equity_sections_are_not_merged_into_accounts_payable():
    text = """Example Company
Consolidated Balance Sheets
December 31,
2026 2025
Assets
Cash and cash equivalents 100 90
Total assets 100 90
Liabilities and equity
Current liabilities
Accounts payable 30 20
Total liabilities and equity 100 90
"""
    statements, *_ = parse_financial_statements(text)
    df = statements["BalanceSheet"]

    assert {"Liabilities and equity", "Current liabilities"}.issubset(
        set(df.loc[df["RowType"] == "Section", "RawItem"])
    )
    assert "Accounts payable" in set(df.loc[df["RowType"] == "Data", "RawItem"])


def test_unlabeled_balance_sheet_totals_are_preserved_from_source_values():
    text = """Example Company
Consolidated Balance Sheets
December 31,
2026 2025
ASSETS
Current assets
Cash and cash equivalents 60 50
Accounts receivable 40 30
100 80
Property and equipment, net 400 370
500 450
LIABILITIES AND STOCKHOLDERS' EQUITY
Current liabilities
Accounts payable 100 90
100 90
Long-term debt 200 190
300 280
Stockholders' equity
Retained earnings 200 170
200 170
500 450
"""
    statements, *_ = parse_financial_statements(text)
    df = statements["BalanceSheet"]
    heading = df.loc[df["RawItem"] == "Stockholders' equity"].iloc[0]
    assert (heading["RowType"], heading["MappingRule"]) == ("Section", "section")

    expected = {
        "Total Current Assets": (100, 80),
        "Total Assets": (500, 450),
        "Total Current Liabilities": (100, 90),
        "Total Liabilities": (300, 280),
        "Total Equity": (200, 170),
        "Total Liabilities and Equity": (500, 450),
    }
    for standard_item, values in expected.items():
        row = df[df["StandardItem"] == standard_item].iloc[0]
        assert (row["2026"], row["2025"]) == values


def test_income_statement_deferred_revenue_remains_in_the_review_list():
    text = """Example Company
Consolidated Statements of Income
(in thousands)
Years ended December 31, 2026 2025
Revenue 300 250
Service revenue 125 110
Deferred revenue 25 15
Deferred subscription revenue (12) 8
Deferred-revenue 7 -
Net income 30 20
Consolidated Balance Sheets
(in thousands)
As of December 31, 2026 2025
Current liabilities
Deferred revenue 55 40
"""
    statements, cells, _, unmapped = parse_financial_statements(text)
    labels = ["Deferred revenue", "Deferred subscription revenue", "Deferred-revenue"]
    assert [(r["statement_type"], r["raw_item"], r["proposed_item"]) for r in unmapped] == [
        ("IncomeStatement", label, label) for label in labels
    ]
    reviewed = [c for c in cells if c["mapping_rule"] == "unmapped"]
    assert [(c["raw_item"], c["period"], c["raw_value"], c["parsed_value"]) for c in reviewed] == [
        ("Deferred revenue", "2026", "25", 25), ("Deferred revenue", "2025", "15", 15),
        ("Deferred subscription revenue", "2026", "(12)", -12), ("Deferred subscription revenue", "2025", "8", 8),
        ("Deferred-revenue", "2026", "7", 7), ("Deferred-revenue", "2025", "-", None),
    ]
    assert {c["reported_unit_label"] for c in reviewed} == {"thousands"}
    income = statements["IncomeStatement"].set_index("RawItem")
    assert income.loc["Service revenue", "InternalID"] == "IncomeStatement:revenue"
    liability = statements["BalanceSheet"].set_index("RawItem").loc["Deferred revenue"]
    assert (liability.InternalID, liability.SubCategory, liability.MappingRelationship) == (
        "BalanceSheet:deferred_revenue", "Current Liability", "exact_concept",
    )


def test_per_share_heading_qualifies_repeated_net_investment_income_label():
    text = """Example Fund
Statements of Operations
Years ended December 31, 2026 2025
Net investment income 100 80
Per share data
Net investment income 1.00 0.80
"""
    statements, _, _, unmapped = parse_financial_statements(text)
    income = statements["IncomeStatement"]
    total, per_share = income.loc[income.RawItem == "Net investment income"].itertuples(index=False)
    assert (total.StandardItem, total.MappingRelationship) == ("Net Investment Income (Loss)", "exact_concept")
    assert (per_share.Context, per_share.MappingRelationship) == ("PER_SHARE", "unmapped")
    assert [row["source_line"] for row in unmapped] == [per_share.SourceLine]


def test_footnoted_fund_income_preserves_amounts_and_routes_ambiguous_rows_to_review():
    text = """Example Fund
Statements of Operations
(in thousands, except per share data)
Years ended December 31, 2026 2025
Net investment income (Note 4) 100 (80)
Net investment-related income 15 10
Net income 30 20
Per share data
Net investment income (Note 4) 1.00 0.80
"""
    statements, cells, _, unmapped = parse_financial_statements(text)
    income = statements["IncomeStatement"]
    data = income.loc[income["RowType"] == "Data", ["RawItem", "InternalID", "MappingRelationship", "2026", "2025"]]
    footnoted = "Net investment income (Note 4)"
    ambiguous = "Net investment-related income"
    fund_id = "IncomeStatement:net_investment_income_loss"
    assert list(data.itertuples(index=False, name=None)) == [
        (footnoted, fund_id, "exact_concept", 100, -80),
        (ambiguous, "", "unmapped", 15, 10),
        ("Net income", "corporate_net_income", "exact_concept", 30, 20),
        (footnoted, "", "unmapped", 1.00, 0.80),
    ]
    assert [(c["raw_value"], c["reported_unit_label"]) for c in cells if c["internal_id"] == fund_id] == [
        ("100", "thousands"), ("(80)", "thousands"),
    ]
    assert [row["raw_item"] for row in unmapped] == [ambiguous, footnoted]


def test_stockholders_equity_heading_ends_income_statement_without_output_tab():
    text = """Example Company
Consolidated Statements of Operations and Comprehensive Income
Years Ended December 31, 2026 2025
Revenue 300 250
Net income 30 20
Consolidated Statements of Stockholders' Equity
Years Ended December 31, 2026 2025
Opening balance 100 90
Net income 30 20
Ending balance 120 110
"""
    statements, *_ = parse_financial_statements(text)

    assert set(statements) == {"IncomeStatement"}
    income = statements["IncomeStatement"]
    assert list(income.loc[income["RowType"] == "Data", "RawItem"]) == ["Revenue", "Net income"]


def test_mixed_unit_note_preserves_reported_values_and_separate_share_metadata():
    note = '(In millions, except number of shares, which are reflected in thousands, and par value)'
    statements, cells, *_ = parse_financial_statements(
        f'Example Company\nConsolidated Balance Sheets\n{note}\n2026 2025\n'
        'Cash 35,934 29,943\nTotal assets 35,934 29,943\n')
    balance = statements['BalanceSheet']
    assert balance.attrs['raw_unit_note'] == note
    assert balance.attrs['unit_label'] == 'millions'
    assert balance.attrs['scale_factor'] == 1_000_000
    assert balance.attrs['share_unit_label'] == 'thousands'
    assert balance.attrs['share_scale_factor'] == 1_000
    cash = balance[balance.RawItem == 'Cash'].iloc[0]
    assert (cash['2026'], cash['2025']) == (35934, 29943)
    assert all(c['reported_scale_factor'] == 1_000_000 for c in cells)
    assert {c['parsed_value'] for c in cells} == {35934, 29943}
