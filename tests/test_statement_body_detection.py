import pytest

from financial_statement_extract.detection import detect_statement_plan


def test_navigation_and_issuer_are_separate_from_a_wrapped_statement_title():
    from financial_statement_extract.detection import source_headings

    lines = ["Table of Contents", "Example Capital and Subsidiaries", "CONSOLIDATED", "SCHEDULE OF INVESTMENTS"]
    assert source_headings(lines) == [(2, "ScheduleOfInvestments", "CONSOLIDATED\nSCHEDULE OF INVESTMENTS")]


@pytest.mark.parametrize(("expected", "body"), [
    ("IncomeStatement", "Revenue 200\nOperating expenses 130\nNet income 70"),
    ("BalanceSheet", "Cash 12\nTotal assets 80\nTotal liabilities 35"),
    ("CashFlowStatement", "Operating activities\nNet cash provided by operating activities 18\n"
                          "Investing activities\nNet cash used in investing activities (4)"),
    ("PartnersCapital", "Net assets at opening 55\nContributions for units issued 9\nNet assets at closing 64"),
    ("StockholdersEquityStatement", "Common stock Paid-in capital Retained earnings\n"
                                   "Balance at start 5 15 13\nNet income 0 0 9\nDividends 0 0 (4)"),
    ("ScheduleOfInvestments", "Investment Asset Geography Fair Value Net Assets\n"
                              "Software equity 110 44%\nRetail debt 140 56%"),
    ("FinancialStatement", "Amounts in millions\nClaims incurred 12\nBenefits paid 7\n"
                           "Administrative charges 1\nTotal insurance obligations 20"),
])
def test_types_follow_rows_without_a_recognized_caption_or_date(expected, body):
    plan = detect_statement_plan(["Table of Contents\nOriginal reporting exhibit\n" + body])
    assert plan.selected_pages == (1,)
    assert plan.pages[0].statement_type == expected
    assert plan.pages[0].source_title == ""
    assert "row and column" in " ".join(plan.pages[0].evidence)


def test_dated_caption_is_verbatim_and_navigation_allows_untitled_continuation():
    heading = "Condensed Consolidated Schedule of Investments as of June 30, 2025 (Unaudited)"
    plan = detect_statement_plan([
        f"Table of Contents\n{heading}\nInvestment Geography Fair Value % of Net Assets\nIssuer A 55 55%\nIssuer B 20 20%",
        "Table of Contents\nIssuer C 25 25%\nTotal investments 100 100%",
        "Notes to Financial Statements\nNonderivative investments 15 12\nTotal investments 40 45",
    ])
    assert plan.selected_pages == (1, 2)
    assert [page.statement_type for page in plan.pages[:2]] == ["ScheduleOfInvestments"] * 2
    assert plan.pages[0].source_title == heading


def test_disclosures_real_contents_pages_and_unrelated_tables_do_not_start_blocks():
    balance = "Unrecognized title\nAccounts payable 30\nTotal assets 120\nTotal liabilities 70"
    body = "Portfolio Company Fair Value and Cost\nCompany A 35 30\nCompany B 45 40"
    plan = detect_statement_plan([
        "Table of Contents\nPage\nBalance Sheets 3\nStatements of Operations 4",
        "Store statistics\nSpring total 40\nSummer total 50\nCustomers 300\nTotal stores 90",
        balance, "Notes to Financial Statements\n" + body, body,
        "Item 2. Management's Discussion and Analysis\nRevenue 70 80\nNet income 12 14",
        "Revenue 800 700\nNet income 50 55",
    ])
    assert plan.selected_pages == (3,)


def test_fund_income_with_space_inside_negative_parentheses_starts_a_new_block():
    plan = detect_statement_plan([
        "Cash 20\nTotal assets 100\nTotal liabilities 40",
        "Interest income 7\nTotal expenses 9\nNet investment loss (2 )",
    ])
    assert [page.statement_type for page in plan.pages] == ["BalanceSheet", "IncomeStatement"]


def test_unheaded_statement_above_notes_keeps_only_preceding_data():
    plan = detect_statement_plan([
        "Table of Contents\nCash 10\nTotal assets 80\nTotal liabilities 35\nNotes to Financial Statements\nRevenue 60\nNet income 12",
        "Total assets 900\nTotal liabilities 500",
    ])
    assert plan.selected_pages == (1,)
    assert plan.pages[0].statement_type == "BalanceSheet"


@pytest.mark.parametrize("entries", [
    "Balance Sheets 3\nSchedule of Investments as of June 30, 2025 6",
    "Balance Sheets\n3\nSchedule of Investments as of June 30, 2025\n6",
    "Balance Sheets .......... 3\nSchedule of Investments as of June 30, 2025 .......... 6",
])
def test_genuine_contents_entries_warn_for_missing_types_only(entries):
    plan = detect_statement_plan([
        "Table of Contents\nPage\n" + entries,
        "Balance Sheets\nTotal assets 85\nTotal liabilities 70",
    ])
    assert plan.selected_pages == (2,)
    assert plan.pages[0].role == "supporting"
    contents_warnings = [w for w in plan.warnings if w.startswith("Contents page ")]
    assert len(contents_warnings) == 1
    assert contents_warnings[0].startswith('Contents page 1 lists "Schedule of Investments as of June 30, 2025')
    assert "6" in contents_warnings[0]


def test_investments_line_in_nav_reconciliation_is_not_a_holdings_schedule():
    from financial_statement_extract.detection import infer_statement_type
    lines = ["Components of Transactional NAV", "Investments at fair value (cost of $500) $ 700",
             "Cash and cash equivalents 50", "Other assets 10", "Other liabilities (1)",
             "Accrued performance participation allocation (5)"]
    assert infer_statement_type(lines) != "ScheduleOfInvestments"


def test_net_asset_rollforward_keeps_equity_transaction_continuation():
    plan = detect_statement_plan([
        "Statements of Changes in Net Assets\nNet assets at beginning 90\nContributions for units issued 10",
        "Common stock Paid-in capital Retained earnings\nBalance at start 90\nIssuance of common stock 25\nDividends paid (5)\nEnding balance 110",
    ])
    assert [page.statement_type for page in plan.pages] == ["PartnersCapital", "PartnersCapital"]


def test_navigation_above_supplemental_cash_prose_is_not_a_contents_page():
    from financial_statement_extract.detection import page_evidence
    page = page_evidence(2, "Table of Contents\nSupplemental disclosures of non-cash operating activities:\n"
                            "During the year, the company restructured a loan with a $25 million cost basis.", False)
    assert not page.boundary
    assert not page.inferred_type


def test_misspelled_short_uppercase_source_caption_survives_body_classification():
    source_title = "CONSOLIDATED STEATEMENTS OF CASH FLOWS"
    plan = detect_statement_plan([source_title + "\nNet cash from operating activities 15\nNet cash from investing activities (5)"])
    assert plan.pages[0].statement_type == "CashFlowStatement"
    assert plan.pages[0].source_title == source_title


def test_holding_row_signature_starts_and_continues_a_headerless_portfolio():
    pages = [
        "Issuer A First-lien loan (USD par) 3/17/2022 SOFR + 5% 80 75 2.1%\n"
        "Issuer B Series D Preferred Shares 4/25/2023 55 62 1.6%",
        "Issuer C Class A-1 Units 12/31/2022 20 17 0.5%",
        "Investments may pay quarterly interest of 5.4%. Some loans are valued using 82.5% of par.",
    ]
    plan = detect_statement_plan(pages)
    assert plan.selected_pages == (1, 2)
    assert all(page.statement_type == "ScheduleOfInvestments" for page in plan.pages[:2])
    assert not detect_statement_plan([pages[1]]).selected_pages


def test_cash_reconciliation_to_cash_flow_statement_does_not_start_a_generic_statement():
    from financial_statement_extract.detection import infer_statement_type
    rows = ["The following table provides a reconciliation of cash, cash equivalents and restricted cash in the consolidated statements of",
            "assets and liabilities to the total amount shown at the end of the period in the consolidated statements of cash flows:",
            "Cash $ 32", "Investments in money market funds 8", "Restricted cash 2",
            "Total cash, cash equivalents and restricted cash $ 42"]
    assert infer_statement_type(rows) == ""


def test_combined_equity_title_on_separate_page_owns_following_stock_grid():
    plan = detect_statement_plan([
        "Statements of other comprehensive income\nTotal other comprehensive income 2\nTotal comprehensive income $ 14",
        "CONSOLIDATED STATEMENTS OF CHANGES IN NET ASSETS AND TEMPORARY EQUITY\n(in thousands)",
        "Common stock Paid-in capital Retained earnings\nBalance at start 90\nIssuance of common stock 25\nDividends paid (5)",
    ])
    assert plan.selected_pages[-2:] == (2, 3)
    assert plan.pages[1].statement_type == plan.pages[2].statement_type == "StockholdersEquityStatement"
    assert plan.pages[2].source_title == plan.pages[1].source_title


def test_portfolio_subtables_and_wrapped_notes_reference_keep_their_data():
    from financial_statement_extract.detection import page_evidence
    fx = ("(1) The investments were marked using pricing information. See\n"
          "Note 2 Summary of Significant Accounting Policies.\nForeign Currency Exchange Contracts\n"
          "Counterparty Currency Purchased Currency Sold Settlement (Depreciation)\n"
          "Bank A USD 375 GBP 350 3/10/2026 $ 15\nBank B USD 250 CAD 320 3/15/2026 $ (20)")
    commitments = ("Unfunded\nCommitment\nExpiration Funded Fair\n"
                   "Portfolio Company Commitment Type Date Commitment Commitment Value\n"
                   "Company A First lien senior secured loan 11/2032 180 40\n"
                   "Company B First lien senior secured loan 12/2032 90 15")
    for source in [fx, commitments]:
        page = page_evidence(1, source, False)
        assert page.inferred_type == "ScheduleOfInvestments"
        assert not page.boundary and not page.begins_disclosure
    assert page_evidence(1, "Note 2 Summary of Significant Accounting Policies.\n" + fx, False).begins_disclosure


def test_income_tax_notes_subtotal_does_not_satisfy_both_income_statement_anchors():
    from financial_statement_extract.detection import infer_statement_type
    assert infer_statement_type(["Net realized trading losses (200)", "Deferred tax liability (30)",
                                 "Accumulated undistributed net investment income 260", "Total distributable income 30"]) == ""


def test_note_with_interest_component_table_does_not_start_a_new_statement():
    from financial_statement_extract.detection import infer_statement_type
    source = [
        "Revenue Recognition",
        "The company records interest income when the related amounts are earned by the portfolio.",
        "Payment in kind interest is recorded as part of the original loan balance under the agreement.",
        "Interest that is due may be collected upon maturity or upon early repayment of the loan.",
        "The table provides a summary of interest income recorded for the years shown below.",
        "Loan interest $ 90 75", "Fee amortization 12 11", "Fee acceleration 8 6", "Total interest income 110 92",
    ]
    assert infer_statement_type(source) == ""


def test_detached_headerless_undated_schedule_complements_the_primary_statements_without_selecting_the_gap():
    primary = ["Example Inc.\nBalance Sheets\nCash 10\nTotal assets 100\nTotal liabilities 30",
               "Example Inc.\nStatements of Operations\nRevenue 20\nNet income 8"]
    gap = ["General fund information without a statement table"] * 7
    schedule = "Investment Geography Fair Value Net Assets\nSoftware equity $ 75 75%\nIndustrial debt $ 25 25%"
    plan = detect_statement_plan(primary + gap + [schedule])
    assert plan.selected_pages == (1, 2, 10)
    assert plan.pages[9].statement_type == "ScheduleOfInvestments"
    assert plan.pages[9].source_title == ""


@pytest.mark.parametrize("barrier", ["Notes to Consolidated Financial Statements", "Management's Discussion and Analysis",
                                      "Table of Contents\nPage\nStatements of Operations 6\nBalance Sheets 7"])
def test_detached_tables_across_disclosures_or_a_new_document_are_excluded(barrier):
    pages = ["Issuer One Inc.\nBalance Sheets\nTotal assets 40\nTotal liabilities 15",
             "Statements of Operations\nRevenue 20\nNet income 4", barrier] + ["General information"] * 5
    pages.append("Schedule of Investments\nIssuer Industry Fair Value Cost\nCompany A 32 30\nCompany B 22 20")
    assert detect_statement_plan(pages).selected_pages == (1, 2)


def test_do_not_attach_a_separate_issuers_missing_statement_type():
    pages = ["Alpha Corporation\nBalance Sheets\nTotal assets 40\nTotal liabilities 15",
             "Alpha Corporation\nStatements of Operations\nRevenue 20\nNet income 4"] + ["General information"] * 5
    pages += ["Beta Corporation\nSchedule of Investments\nInvestment Fair Value Cost\nA 32 30\nB 22 20"]
    assert detect_statement_plan(pages).selected_pages == (1, 2)


def test_equally_scored_different_primary_types_can_complement_each_other():
    pages = ["XYZ Fund\nBalance Sheets\nTotal assets 25\nTotal liabilities 8"] + ["General information"] * 5
    pages += ["XYZ Fund\nStatements of Operations\nRevenue 20\nNet income 9"]
    plan = detect_statement_plan(pages)
    assert plan.selected_pages == (1, 7)
    assert not plan.review_required


def test_detached_generic_financial_statement_can_be_anchored_by_its_columns_and_units():
    primary = ["ABC Inc.\nBalance Sheets\nCash 50\nTotal assets 100\nTotal liabilities 20",
               "ABC Inc.\nStatements of Operations\nRevenue 80\nNet income 12"]
    gap = ["Appendix overview"] * 5
    body = "Claims incurred 10\nBenefits payable 20\nDeferred reserves 30\nTotal insurance obligations 60"
    plan = detect_statement_plan(primary + gap + ["Amounts in millions\n" + body])
    assert plan.selected_pages == (1, 2, 8)
    assert plan.pages[-1].statement_type == "FinancialStatement"
    assert plan.pages[-1].source_title == ""
    assert detect_statement_plan(primary + gap + ["Claims incurred $ 10\n" + body]).selected_pages == (1, 2)
    assert detect_statement_plan(primary + ["Notes to the Financial Statements"] + gap +
                                 ["Amounts in millions\n" + body]).selected_pages == (1, 2)
