# Release readiness

Status: **In preparation.** Version and release date are not yet selected.
This document tracks the next release; [Releasing](RELEASING.md) describes the
procedure. Update this record as evidence changes. Historical test results do not
approve a later candidate.

The December 3, 2026 review prepares the accumulated source updates for GitHub.
The application version remains `0.1.0`; no push, release or tag was made during
preparation. The code candidate is `f0e33ac`, including installation commit
`ee7aae2`. The accompanying changelog and readiness edits are documentation only.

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
| Accessibility | Earlier inspection found unnamed workspace panes. | Verify core tasks with Narrator or NVDA and an actual Windows contrast theme; resolve failures. |
| Final automated checks | All 1,147 tests passed in 196.79 seconds on Windows Python 3.14.10. Ruff, dependency consistency, CLI startup and distribution builds passed. Source hashes matched the tested snapshot before documentation updates. | Hosted CI has not run on these commits. Other eligible Python lines were not run through the full suite. Repeat affected checks if code or dependencies change. |
| Clean installation | Fresh source installation with dependencies and a built-wheel installation passed. The wheel imported from site-packages and its CLI worked outside the checkout. Representative desktop extraction passed in the rebuilt working environment. | A complete GUI/PDF/HTML run from the installed wheel outside the checkout remains distinct from the working-environment checks and has not been recorded. |
| Compatibility and experimental output | The changelog records runtime migration, the Tcl 9 drag-and-drop minimum and partial-output exit code `3`. Optional comparison grids remain opt-in; the existing experimental PDF pass retains its documented cost. | Review downstream callers and workbook consumers for a versioned release. No new version or experimental-output contract has been selected. |
| Release contents and security | The installation trust paths were consolidated and regression evidence paths hardened. Tracked-file checks found no recognized private-key or credential-token patterns. Local environments, private inputs and generated outputs remain excluded; the committed filing/workbook example is public Equinix data. | This is not a complete security clearance. The December 3 audit's upstream OpenSSL and bundled GitHub Actions HTTPS-client follow-ups remain open. Parser resource limits, dependency resolution drift and external deployment configurations remain outside the completed installation work. |
| Documentation and images | README, installation instructions and changelog describe the current workflows. This record separates current tests from historical acceptance. | Review any screenshots intended for a versioned release using public or synthetic data and remove personal paths. |

## Accepted evidence and its limits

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
