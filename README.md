# Financial Statement Extract

FinExtract turns a local PDF or HTML filing into an Excel workbook. Analysts can
trace statement figures back to the filing, check the reported periods and units,
and see which rows need review.

> **Early access (0.2.0a1).** Reconcile each workbook with its source filing
> before using the figures.

## Start here

### Install and run

On Windows, install 64-bit Python 3.14.10 and download or clone this repository.
Open PowerShell in the project folder and run the two commands in order.

```powershell
.\install_dependencies.bat
.\run.bat
```

The installer downloads the dependencies into the project's `.venv`. On later
visits, open **run.bat** from your unlocked Windows desktop.

For unattended setup, run `.\install_dependencies.bat --no-pause` and check
its exit code before continuing.

The installer rejects Python versions missing the certificate security fix,
including an outdated Python inside an existing `.venv`. See
[runtime requirements and migration](docs/INSTALLATION.md) for other eligible
versions, explicit interpreter selection and a safe upgrade procedure.

### Extract your first filing

The project includes Equinix's 2023 Form 10-K. Its income statement is on
**PDF page 93**, numbered **F-5** in the filing. [Open the filing](examples/equinix-2023/filing.pdf)

1. Select **Choose filing** and open `examples\equinix-2023\filing.pdf`, or drag it into the app.
2. Select **Folder…** beside **Output folder** and choose where to save the workbook. Enter `93` under **PDF pages**. If the field is collapsed, select **Show setup** first.
3. Select **Extract to Excel**. Keep the app open until the job finishes, then select **Open workbook**.
4. On **Income Statement**, check these four rows in the **2023** column against page 93.

| Line in the filing | 2023 | Reported unit |
| --- | ---: | --- |
| Basic EPS | $10.35 | Dollars per share |
| Weighted-average shares for basic EPS | 93,615 | Thousands of shares |
| Diluted EPS | $10.31 | Dollars per share |
| Weighted-average shares for diluted EPS | 94,009 | Thousands of shares |

Open **Review**. This extraction completes with two warnings. One flags the
closing footnote. The other counts ten rows whose accounting labels are unmapped
or have low confidence. You can check your workbook against the copy supplied
with the project. [Expected workbook](examples/equinix-2023/expected.xlsx) · [Source-checked labels and values](examples/equinix-2023/expected-mappings.csv)

### Use your own filing

Choose a local file and an output folder outside the repository for client work.
FinExtract can extract corporate and fund statements, including those of business
development companies, private investment companies, '40 Act funds and insurers.

| Source | How to use it |
| --- | --- |
| PDF with a text layer | Leave **PDF pages** on `auto` to find statements, or enter physical PDF pages such as `12,14-16`. For a manual selection over 50 pages, review the suggested pages before continuing. |
| Saved HTML, HTM or XHTML | Select the local file. FinExtract reads visible statement tables and uses inline XBRL tags for filing metadata. |
| Image-only PDF | Pages marked `OCR_REQUIRED` need a separate OCR step before text extraction. |

**Show details** lets you enter the client, year, period and audit status. After
extraction, the **Statements** and **Checks** tabs summarize the result.
**Show diagnostics** gives more detail, and **Open output folder** locates the
saved file. If a job fails, follow the recovery message before selecting **Retry**.

## Review the workbook

Start with the statement title, dates and units. Depending on the filing, the
workbook can include a balance sheet, income statement, cash flow statement,
statements of partners' capital or stockholders' equity, and a schedule of investments.
When a caption is unfamiliar or missing, FinExtract also looks at the table itself.
For example, portfolio-company names alongside cost and fair value can identify
an investment schedule. Reporting dates are needed to label period columns;
they are optional for recognizing the statement.

| Where to look | What to check |
| --- | --- |
| Statement sheets | Compare labels, signs and amounts under each date with the filing. Figures stay in their reported units. A period missing from the filing is left out. |
| **Review** | Where the source supports them, checks cover assets against liabilities plus equity, cash and equity roll-forwards, and cash or net income across statements. Read the evidence beside each finding. `NOT_TESTED` means the check could not be performed. |
| Raw PDF sheets | Inspect the cells on sheets such as **Stream** and **PDFPlumber** when a row appears incomplete or a figure seems to belong to another column. The `Experiential` sheet shows a separate experimental reading. [Experimental sheet guide](docs/PDFPLUMBER_EXPERIMENTAL.md) |

FinExtract keeps raw values alongside their parsed forms, including currencies,
percentages, ratios and reported precision. A number in parentheses is negative.
A printed zero, a blank, a dash, `N/A` and `NM` have distinct meanings.
FinExtract reads `1,250.50` as a number. It keeps `1.250,50` as text and flags
the unsupported separators on **Review**.

Each worksheet starts below three blank rows. Columns A and B are blank and
each has width 1. All rows and columns are visible, cells are unmerged and the
sheets scroll without freeze panes.

### How FinExtract classifies line items

The statement sheet keeps the filing's wording. FinExtract uses the statement
and its headings to assign an accounting label to a reported amount.

| Label in the filing | Where it appears | FinExtract classification |
| --- | --- | --- |
| Deferred revenue | Balance sheet | Deferred Revenue, a current liability |
| Deferred revenue or deferred subscription revenue | Income statement | Unmapped. The amount stays available for review. |
| Net investment income | Income statement | Net Investment Income (Loss) |
| Total net assets | Fund balance sheet | Total Equity, under Net Assets |
| Stockholders' equity | Balance sheet | Total Equity when the row reports an amount. A heading alone marks the equity section. |

`Net investment income (Note 4)` and `Total net assets (Note 7)` also match
exactly. FinExtract leaves `Net investment-related income` and
`Total net investment assets` unmapped for review.

Basic and diluted earnings per share have separate labels. When a filing
reports a single figure for both, FinExtract records one combined figure.
On fund rollforwards, opening and closing balances must bracket the reported
activity and agree with any stated reporting interval. **Review** flags uncertain
dates. [Accounting mapping review](docs/MAPPING_REGRESSION.md)

### Review a partial workbook

A **Partial** result identifies the unresolved sections and PDF pages in the
desktop app and on **Review**. Start with those pages. If two readers disagree
about the same investment schedule rows, the raw sheets retain both readings.
If words run together in a heading on manually selected pages, FinExtract can
retry with tighter spacing. It accepts the new reading only when the letters,
digits and punctuation match the original lines. [Partial extraction outcomes](docs/PARTIAL_EXTRACTION.md)

### Enable PDF balance-sheet recovery

If a reader stops partway down a balance sheet, an optional second reader can
check the rest of the page. To enable it, run these commands from the project
folder after the standard installation.

```powershell
.\.venv\Scripts\python.exe -I scripts\bootstrap_pip.py
if ($LASTEXITCODE -ne 0) { throw "Pip or certificate setup failed." }
.\.venv\Scripts\python.exe -m pip install --editable ".[pymupdf]"
if ($LASTEXITCODE -ne 0) { throw "Optional dependency installation failed." }
```

During a normal desktop, CLI or Python extraction, PyMuPDF can append missing
rows when the existing cells, column dates and proposed rows match the source.
Look for `PyMuPDF balance-sheet recovery` on **Review**. It gives the PDF page
and reports how many rows were added or why the page still needs review.

In American Tower's 2023 10-K, the reader restored nine rows at the bottom of
PDF page 96. All 18 amounts matched the 2023 and 2022 columns. The workbook
was still partial because page 99 contains a sideways statement of equity.
[Recovery details and comparison options](docs/PYMUPDF_COMPARISON.md)

## Automate an extraction

### Command-line use

From the project folder, run the same Equinix example in PowerShell.

```powershell
.\.venv\Scripts\financial-extract.exe .\examples\equinix-2023\filing.pdf --pages 93 --output-dir .\outputs\equinix
```

The CLI prints the saved workbook path. Exit code `0` means the extraction
completed. Exit code `3` means a partial workbook was saved and stderr lists
the affected sections and pages. Use `--help` for all options. With PyMuPDF
installed, `--compare-pymupdf` adds raw comparison grids and timings.

### Python use

```python
from financial_statement_extract import extract_filing

result, workbook_path = extract_filing(
    "examples/equinix-2023/filing.pdf",
    pages="93",
    output_dir="outputs/equinix",
)
print(result.status, workbook_path)
for issue in result.partial_issues:
    print(issue.section, issue.pages, issue.detail)
```

Use `result.statements` for the statement tables. In `result.parsed_cells`,
each entry records the source label (`raw_item`), the assigned label
(`standard_item`), the type of match (`mapping_relationship`), the period and
the value. Set `compare_pymupdf=True` for the optional comparison grids.
New integrations should import from `financial_statement_extract`.

### AI agent use

Give the agent the project folder, the local filing and an output folder. Ask it
to report the saved path, pages extracted, statements found and checks that
need review. The usage guide covers page selection and source reconciliation.
[Agent usage guide](docs/AGENT_USAGE.md) · [Repository instructions](AGENTS.md)

## Desktop settings and updates

Use **View** to change text size (100–200%) or select Windows system colors.
**F1** opens keyboard help and **F8** shows the current status summary.
Preferences last for the session. Changes during a job apply to the next run.
You can minimize the app during extraction.
Closing a pending job requires confirmation and can leave an incomplete workbook.

To update, close the app, preserve local code changes and open the intended
release folder. Run `install_dependencies.bat` there, then `run.bat`.

## Limitations and privacy

- Compare row coverage, dates and amounts with the filing. A passing balance-sheet equation can coexist with omitted or misaligned rows.
- On Windows, keyboard navigation and text sizes up to 200% have been tested.
  The source field, output field and extraction button lacked accessible names
  during inspection. Screen-reader operation and rendering with a Windows
  contrast theme still need verification.
- Extraction runs locally. The app has no upload or telemetry integration. It writes filing text literally in Excel. If a workbook name is already in use, the new file gets a numeric suffix.
- Large or adversarial inputs can consume substantial workstation resources. Default path checks reject network shares, file URL authorities, Windows device namespaces and reserved DOS device names. Keep client data outside Git and use public, synthetic or irreversibly anonymized examples in issues. [Security policy](docs/SECURITY.md)

## Development

The standard installer includes the development tools. Run the public example
offline to compare all six worksheets with the expected workbook and check
eight source rows across three years. [Example files and test details](examples/equinix-2023/README.md)

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_public_example.py
```

Before submitting a change, run the project checks. GitHub Actions runs them on
64-bit Python 3.14.10 on Windows. The setup log records the actual Python,
OpenSSL, pip and certificate bundle versions.

```powershell
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m build
```

Changes to extraction logic also go through the local filing collection. A
previously completed export becoming partial blocks acceptance. Changes to the
unresolved sections of a partial export require a fresh source review.
[Collection acceptance procedure](docs/REGRESSION_RELEASE.md) · [Regression reference](docs/REGRESSION_PHASE7.md)

<details>
<summary>Filing collection and regression results</summary>

- The collection covered 217 selections from 113 distinct PDFs. Of those selections, 213 completed and four that had previously failed produced reviewed partial workbooks. Three additional PDFs were outside the tested selections. [Partial recovery record](docs/PARTIAL_RECOVERY_RELEASE.md)
- PyMuPDF attempted balance-sheet recovery in 45 selections and added rows only for American Tower. The recovery run passed 830 tests. The combined recovery and mapping changes passed all 962 tests, including 15 for balance-sheet recovery.
- Earlier testing verified 1,174 recovered income-statement amounts and 52 improved exports. Table repairs recovered later rows and ending balances in seven confirmed cases, including Sixth Street. [Income-statement results](docs/INCOME_PERIOD_REGRESSION.md) · [Table-completeness results](docs/TABLE_COMPLETENESS_REGRESSION.md)

</details>

Use `scripts/run_ui_review.bat` for live synthetic examples and `scripts/run_ui_preview.bat`
for the design preview. [UI review guide](docs/UI_PHASE8.md)

## Project documentation

- [Changelog](docs/CHANGELOG.md) · [Release readiness](docs/RELEASE_READINESS.md)
- [Architecture](docs/ARCHITECTURE.md) · [Contributing](docs/CONTRIBUTING.md)
- [Release procedure](docs/RELEASING.md)

## License

Financial Statement Extract is available under the [MIT License](LICENSE).
