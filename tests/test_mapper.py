import pytest

from financial_statement_extract.mapper import map_concept


def test_deferred_tax_asset_uses_context():
    result = map_concept("BalanceSheet", "Deferred income taxes", "NONCURRENT_ASSET")
    assert result.standard_item == "Deferred Income Taxes (Assets)"
    assert result.confidence >= 0.9


def test_deferred_tax_liability_uses_context():
    result = map_concept("BalanceSheet", "Deferred income taxes", "NONCURRENT_LIABILITY")
    assert result.standard_item == "Deferred Income Taxes (Liabilities)"
    assert result.confidence >= 0.9


def test_gross_margin_is_not_gross_profit():
    result = map_concept("IncomeStatement", "Gross margin", "GENERAL")
    assert result.standard_item == "Gross Margin"


@pytest.mark.parametrize(("statement", "label", "standard", "category", "subcategory"), [
    ("BalanceSheet", "Stockholders' equity", "Total Equity", "Equity", "Total Equity"),
    ("BalanceSheet", "Shareholders’ equity", "Total Equity", "Equity", "Total Equity"),
    ("BalanceSheet", "Total net assets", "Total Equity", "Equity", "Net Assets"),
    ("BalanceSheet", "Net assets", "Total Equity", "Equity", "Net Assets"),
    ("BalanceSheet", "Total net assets (Note 7)", "Total Equity", "Equity", "Net Assets"),
    ("BalanceSheet", "Net assets (NOTE 12)", "Total Equity", "Equity", "Net Assets"),
    ("BalanceSheet", "Total assets", "Total Assets", "Assets", "Total Assets"),
    ("BalanceSheet", "Total liabilities and net assets", "Total Liabilities and Net Assets",
     "Summary", "Total Liabilities and Net Assets"),
    ("BalanceSheet", "Total liabilities and total net assets", "Total Liabilities and Net Assets",
     "Summary", "Total Liabilities and Net Assets"),
    ("BalanceSheet", "Deferred revenue", "Deferred Revenue", "Liabilities", "Current Liability"),
    ("IncomeStatement", "Net investment income", "Net Investment Income (Loss)",
     "Investment Results", "Net Investment Income"),
    ("IncomeStatement", "Net investment loss", "Net Investment Income (Loss)",
     "Investment Results", "Net Investment Income"),
    ("IncomeStatement", "Net investment income (Note 4)", "Net Investment Income (Loss)",
     "Investment Results", "Net Investment Income"),
    ("IncomeStatement", "Net investment income (loss) (NOTE 12)", "Net Investment Income (Loss)",
     "Investment Results", "Net Investment Income"),
    ("IncomeStatement", "Net income", "Net Income (Loss)", "Profit", "Net Income"),
    ("IncomeStatement", "Revenue", "Revenue", "Revenue", "Revenue"),
    ("IncomeStatement", "Total revenues", "Total Revenues", "Revenue", "Total Revenue"),
    ("IncomeStatement", "Cost of revenues", "Cost of Revenues", "Cost of Sales", "COGS"),
])
def test_exact_statement_concepts(statement, label, standard, category, subcategory):
    result = map_concept(statement, label)
    assert result.raw_item == label
    assert (result.standard_item, result.category, result.subcategory) == (standard, category, subcategory)
    assert (result.relationship, result.rule, result.confidence) == ("exact_concept", "exact_alias", 1.0)


@pytest.mark.parametrize(("statement", "label"), [
    ("IncomeStatement", "Deferred revenue"),
    ("IncomeStatement", "Total deferred revenues"),
    ("IncomeStatement", "Deferred subscription revenue"),
    ("IncomeStatement", "Deferred-revenue"),
    ("IncomeStatement", "Total deferred subscription revenues"),
    ("IncomeStatement", "Cost of deferred-subscription revenues"),
    ("IncomeStatement", "Net investment income per share"),
    ("IncomeStatement", "Net investment-related income"),
    ("IncomeStatement", "Net investment related loss (Note 2)"),
    ("IncomeStatement", "Net investment income (Note 4) after fees"),
    ("IncomeStatement", "Net investment income (Note $4)"),
    ("BalanceSheet", "Total net assets per share"),
    ("BalanceSheet", "Total net assets per share (Note 7)"),
    ("BalanceSheet", "Change in total net assets (Note 7)"),
    ("BalanceSheet", "Total net investment assets"),
    ("BalanceSheet", "Total net-investment assets (Note 7)"),
    ("BalanceSheet", "Stockholders' equity attributable to the parent"),
    ("CashFlowStatement", "Net investment income"),
    ("PartnersCapital", "Net investment income"),
])
def test_ambiguous_amounts_keep_the_source_label_for_review(statement, label):
    result = map_concept(statement, label)
    assert result.standard_item == result.raw_item == label
    assert (result.relationship, result.rule, result.confidence, result.internal_id) == ("unmapped", "unmapped", 0.0, "")


@pytest.mark.parametrize("context", ["PER_SHARE", "EARNINGS_PER_SHARE"])
def test_footnoted_net_assets_under_a_per_share_heading_stay_unmapped(context):
    result = map_concept("BalanceSheet", "Total net assets (Note 7)", context)
    assert result.rule == "unmapped"


@pytest.mark.parametrize(("statement", "label"), [
    ("BalanceSheet", "Total liabilities and net assets $ 2,315,519"),
    ("BalanceSheet", "Total liabilities and net assets $1,197,424,182"),
    ("IncomeStatement", "Net investment income 326,387 326,387 Net realized losses (237,731) "
                        "Other Comprehensive Income (Loss): Gain (loss) on derivatives"),
])
def test_amount_inside_a_fund_label_cannot_select_a_different_concept(statement, label):
    result = map_concept(statement, label)
    assert (result.raw_item, result.standard_item) == (label, label)
    assert (result.internal_id, result.relationship) == ("", "unmapped")


@pytest.mark.parametrize(("statement", "label", "standard"), [
    ("IncomeStatement", "Service revenue", "Revenue"),
    ("IncomeStatement", "Subscription revenue", "Revenue"),
    ("PartnersCapital", "Distributions from net investment income", "Distributions"),
])
def test_qualified_labels_keep_their_supported_related_mapping(statement, label, standard):
    result = map_concept(statement, label)
    assert (result.standard_item, result.relationship) == (standard, "related")


@pytest.mark.parametrize(("label", "basis"), [
    ("Basic earnings per share", "Basic"), ("Diluted EPS", "Diluted"),
    ("Basic: Earnings per common share", "Basic"), ("Net income (loss) per common share, diluted", "Diluted"),
    ("Loss per share (basic)", "Basic"), ("Basic and diluted earnings (loss) per common share (Note 10)", "Basic and Diluted"),
])
def test_eps_basis_is_an_exact_income_statement_concept(label, basis):
    result = map_concept("IncomeStatement", label)
    assert result.raw_item == label
    assert (result.standard_item, result.category, result.relationship) == (basis + " Earnings Per Share", "Per Share", "exact_concept")
    assert result.internal_id != "corporate_net_income"


@pytest.mark.parametrize("label", [
    "Weighted-average shares for diluted EPS", "Basic weighted-average shares outstanding",
    "Dividends per common share", "Adjusted diluted earnings per share", "Net income per share",
    "Net income from continuing operations per share, diluted", "Basic", "Diluted", "Earnings per share",
])
def test_other_measures_and_unspecified_eps_bases_remain_unmapped(label):
    assert not map_concept("IncomeStatement", label, "PER_SHARE").is_mapped


def test_eps_is_scoped_to_the_income_statement():
    assert not map_concept("BalanceSheet", "Diluted EPS").is_mapped
