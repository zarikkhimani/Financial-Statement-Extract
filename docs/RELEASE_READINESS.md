# Release readiness

**0.2.0a1 is the early-access candidate.** Prepared December 3, 2026.
This document tracks the next release; [Releasing](RELEASING.md) describes the
procedure. Update this record as evidence changes. Historical test results do not
approve a later candidate.

The candidate includes the installation changes in `ee7aae2` and regression
evidence checks in `f0e33ac`. The source archive now includes the table
completeness fixtures and the documented Eagle Point exporter patch. Both
requirements files lead to the same minimum drag-and-drop library as the package.

## Scope

- Unified installation bootstrap, patched Python requirements, unattended
  setup, and Windows Python 3.14.10/Tcl 9 compatibility.
- Partial extraction reporting and recovery with unresolved source pages retained.
- Statement, reporting-period, fund share-class and investment schedule repairs.
- Verified optional balance-sheet continuation and an offline Equinix example.
- Regression evidence restricted to approved sources and artifact locations.
- Updated Windows desktop workflow, progress reporting, results, and recovery.
- Automatic PDF page discovery and review of large manual selections.
- Improved statement layouts, source preservation, and workbook review checks.
- An experimental PDF comparison worksheet, documented separately from the
  baseline extraction output.

OCR and unattended accuracy across arbitrary filings are outside the current
capabilities. See the [README](../README.md) for user-facing limitations.

## Open release checks

| Item | Current evidence | Required before release |
| --- | --- | --- |
| Corporate 10-K balance-sheet completeness | The [Apple balance-sheet acceptance](APPLE_BALANCE_REPAIR_PHASE6.md) records the repaired sheet passing source, amount, arithmetic, and presentation checks. | Preserve this regression coverage and validate other corporate layouts. Acceptance covers the tested Apple balance sheet; unsupported layouts remain unverified. |
| Broader filing coverage | December 3 checks covered Equinix PDF page 93, synthetic corporate HTML, and invalid HTML followed by recovery. The 217-selection collection was not run for this candidate, at the maintainer's direction. | Retain this bounded validation claim. Full collection acceptance remains unverified; earlier collection passes do not approve this candidate. |
| Visual review | The installed Windows GUI completed file selection, PDF/HTML extraction, failure recovery and normal Exit. Earlier BDC review covered 640 × 700 and 150% text. | Complete wide/narrow windows, 100/150/200% text, long results and physical drag and drop. |
| Accessibility | On December 3, all 32 keyboard, text-size and desktop review tests passed. Windows UI Automation exposed the menus by name but reported the focused workspace as an unnamed pane. | Verify spoken field names, result details, status and recovery with a screen reader. Inspect focus, selection and messages with an active Windows contrast theme. |
| Final automated checks | All 1,147 tests passed from the unpacked 0.2.0a1 source distribution in 182.82 seconds on Windows Python 3.14.10. Ruff, dependency checks and builds passed. | Hosted CI and full-suite testing on other eligible Python lines remain open. |
| Clean installation | The 0.2.0a1 wheel installed with its dependencies in a fresh environment. From outside the checkout, the CLI and desktop review harness each reproduced the six-sheet Equinix workbook from page 93 and extracted the synthetic corporate HTML. Invalid HTML produced the expected desktop error and no workbook. Repeating the CLI extraction preserved the first workbook. | Repeat these checks if the package or dependencies change. |
| Compatibility and experimental output | The changelog records runtime migration, the Tcl 9 drag-and-drop minimum and partial-output exit code `3`. Optional comparison grids remain opt-in. The existing experimental PDF pass retains its documented cost. | Callers that automate extraction should handle exit code `3` and review unresolved pages. |
| Release contents and security | The installation trust paths were consolidated and regression evidence paths hardened. Tracked-file checks found no recognized private-key or credential-token patterns. Local environments, private inputs and generated outputs remain excluded; the committed filing/workbook example is public Equinix data. | This is not a complete security clearance. The December 3 audit's upstream OpenSSL and bundled GitHub Actions HTTPS-client follow-ups remain open. Parser resource limits, dependency resolution drift and external deployment configurations remain outside the completed installation work. |
| Documentation and images | README, installation instructions and changelog describe the current workflows. This record separates current tests from historical acceptance. | Review any screenshots intended for a versioned release using public or synthetic data and remove personal paths. |

## Accepted evidence and its limits

Accessibility checks on Windows build 26300 covered five app text sizes from
100% to 200% at 640×700, 720×820 and 1120×820. The tests exercised forward and
reverse keyboard traversal, scrolling to offscreen setup fields, switching result
tabs, preserving the selected row, and reaching the primary action. Synthetic
corporate and fund extractions succeeded, and the invalid-input and retry cases
behaved as expected.

In the live 640×700 fund workspace at 200%, the accessibility tree named the File,
View, Help and Review cases menus. It supplied no accessible names for the visible
source field, output field or Extract to Excel button. Windows high contrast was
off. The app's system-color mappings passed their automated checks. Reading the
four installed contrast-theme definitions gave text-to-background ratios of at
least 10.43:1 for window text and 7.00:1 for selected text. These measurements
cover palette values only. A Windows Update restart prompt interrupted the live
review before Narrator speech and rendering under an active contrast theme
could be checked.

On December 3, 2026 the project environment moved to CPython 3.14.10 x64,
OpenSSL 3.5.9 and Tcl/Tk 9.0.4. The installed tools included pip 26.3,
certifi 2026.11.20, pip's bundled certifi 2026.10.23, cryptography 51.0.0,
tkinterdnd2 0.7.0, pandas 3.1.2 and PyMuPDF 2.2. These are tested local
versions, not a transitive dependency lock or a claim that every upstream
advisory has been resolved. The existing environment was preserved for recovery.

The Equinix 2023 Form 10-K extraction used physical PDF page 93. All populated
cells, types and number formats matched all six sheets of the committed
expected workbook, including its two existing warnings. Synthetic corporate
HTML produced three statements after an invalid HTML input had failed clearly
without creating another workbook. The worksheet margin, visibility, merge and
freeze-pane rules passed. These checks establish behavior for those inputs only.

The baseline and source inventory for the larger collection were checked for
availability and integrity. No collection extraction was started. The earlier
217-selection acceptance cited below applies to its historical candidate.

The [BDC statement repair acceptance](WORKBOOK_REPAIR_PHASE7.md) records successful
source reconciliation for selected statement pages. This bounded acceptance does
not establish full-filing completeness or resolve findings in other BDC and
corporate 10-K layouts. Accessibility, scan-memory, and broader coverage concerns
remain documented in the [UI acceptance record](UI_PHASE8.md).

The [Apple balance-sheet acceptance](APPLE_BALANCE_REPAIR_PHASE6.md) records
reconciliation of all 27 balance-sheet rows, 54 amounts, and 18 arithmetic
equations in the saved workbook from pages 32–36. It also records successful
packaged CLI extraction and an explicit completeness failure when layout
recovery was deliberately disabled. This resolves the documented Apple
balance-sheet omission; it does not establish completeness for other statements
or corporate layouts.

The reviewed BDC output retains warnings and untested checks, and its selected
investment schedule is partial. Other sample checks establish regression stability
for the documented inputs, not complete source coverage. Both acceptance records
remain bounded historical evidence and must be checked against the final release
candidate.

## Evidence to record for the final candidate

- Version, commit, review date, reviewer, Windows version, and Python version.
- Commands run and results, including clean-install extraction.
- Filing identity, exact pages, source comparison, and remaining warnings.
- Visual and accessibility outcomes, with sanitized evidence where appropriate.
- Security review scope, dependency review, and disposition of findings.
- Built artifact names and SHA-256 hashes.

Keep confidential evidence and generated workbooks outside version control.
Do not describe the release as security-audited or accessibility-approved without
the corresponding review. Publication requires an explicit request.
