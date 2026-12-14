# Equinix 2023 Form 10-K

The example uses the Consolidated Statements of Operations on PDF page 93
(printed F-5). The complete 208-page filing is included for context. Equinix
filed it on February 16, 2024. [Issuer PDF](https://investor.equinix.com/sec-filings/annual-reports/content/0001628280-24-005350/0001628280-24-005350.pdf) · [SEC filing record](https://www.sec.gov/Archives/edgar/data/1101239/000162828024005350/0001628280-24-005350-index.htm)

From the repository root, complete the
[development setup](../../docs/CONTRIBUTING.md#development-setup) to prepare the
project environment, then run the offline check.

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_public_example.py
```

The test verifies the PDF's SHA-256, extracts page 93 into a temporary
directory, and compares every populated cell in all six sheets with
[expected.xlsx](expected.xlsx). The income statement has 21 financial rows,
each with amounts for 2023, 2022 and 2021. The comparison includes cell
addresses, types, number formats and the project's workbook layout rules.

The [expected mappings](expected-mappings.csv) give independent figures and
accounting labels for eight rows. For 2023, basic EPS is $10.35 and diluted
EPS is $10.31. The adjacent share counts are 93,615 and 94,009, in thousands.
The signed interest expense is (402,022), also in thousands. The test checks
the units and values as reported, including the two share-count rows which
retain their source labels for review.

The expected Review sheet has two warnings. One concerns the closing
footnote, and the other records ten unmapped or low-confidence rows.
