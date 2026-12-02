from financial_statement_extract.detection import infer_statement_type
from financial_statement_extract.page_selection import build_page_plan


def test_credit_note_summary_across_an_unselected_page_is_not_a_new_statement():
    source = {
        273: ["NOTE 9 - CREDIT FACILITY", "The lender provides a secured credit facility."],
        275: ["Table of Contents",
              "Interest is paid quarterly. The following table summarizes the interest expense",
              "and amortized loan fees on the Credit Facility for the years ended:",
              "Interest expense $ 156 $ 116", "Loan fee amortization 10 9",
              "Total interest and financing expenses $ 166 $ 125",
              "Average debt outstanding $ 2,010 $ 1,900"],
    }
    lines = [dict(source_page=page, raw_text=text) for page, items in source.items() for text in items]
    plan = build_page_plan("filing.pdf", lines, [273, 275], "manual")
    assert tuple(plan.selected_pages) == (273, 275)
    assert all(page.statement_type != "FinancialStatement" for page in plan.pages)


def test_uncaptioned_primary_and_generic_amount_tables_survive_a_loan_reference():
    primary = ["The following table presents interest expense on our credit facility as an expense below.",
               "Revenue $ 90 $ 75", "Cost of sales 15 10", "Interest expense 5 4", "Net income 70 61"]
    assert infer_statement_type(primary) == "IncomeStatement"
    generic = ["Amounts in dollars", "Accrued claims $ 50 $ 45", "Policy reserves 20 17",
               "Insurance benefits 30 28", "Total obligations 100 90",
               "The following table summarizes the interest expense on separate borrowings."]
    assert infer_statement_type(generic) == "FinancialStatement"


def test_split_portfolio_headers_route_real_instruments_with_their_amounts():
    holding = ["Index Interest Maturit Principal/Sh Market % of",
               "Portfolio Company Investment Type (1) Spread (1) Rate y Date ares Cost Value NAV (4)",
               "First Lien Senior Secured Loan", "Example Borrower SOFR 5.90% 3/15/2030 $ 100 95 94",
               "Other Borrower Equity Interest 40 36 39"]
    assert infer_statement_type(holding) == "ScheduleOfInvestments"
    foreign = ["Fair value hierarchy", "Estimated Market % of net assets",
               "Portfolio company investment type Cost Value",
               "Level 1 financial assets $ 26 $ 25", "Level 2 financial assets 32 24"]
    assert infer_statement_type(foreign) != "ScheduleOfInvestments"


def test_derivative_subtable_and_mixed_single_holding_page_survive_note_exclusion():
    from financial_statement_extract.detection import page_evidence

    swap = ["Company Settlement Notional Payments/Receipts Unrealized",
            "Description Hedged Items Receives Company Pays Counterparty Date Amount Appreciation",
            "Interest Rate Swap Notes SOFR 4.2% Bank A 3/15/2030 $ 400 $ 0 $ 12",
            "Interest Rate Swap Notes SOFR 5.2% Bank B 8/14/2029 $ 150 $ 0 $ (3)"]
    assert infer_statement_type(swap) == "ScheduleOfInvestments"
    explanation = ["(14) The investments shown in this category carry the stated interest rate floor."]
    assert page_evidence(2, "\n".join(explanation), False).schedule_explanation_only
    mixed = explanation + ["Example Borrower First Lien Loan 2/15/2021 100 95 0.6%"]
    assert not page_evidence(2, "\n".join(mixed), False).schedule_explanation_only



def test_schedule_acquisition_date_table_with_a_footnote_is_preserved_without_amounts():
    from financial_statement_extract.detection import page_evidence

    lines = ["Portfolio Company Type of Investment Acquisition Date",
             "Example Holdings Common Stock 10/11/2013", "Another Company Preferred Equity 11/14/2016",
             "(24) This investment was renamed during the three months ended December 31, 2025."]
    assert not page_evidence(35, "\n".join(lines), False).schedule_explanation_only
