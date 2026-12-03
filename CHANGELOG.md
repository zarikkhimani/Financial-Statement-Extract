# Changelog

## 0.2.0a1 (early-access candidate prepared December 3, 2026)

FinExtract can now save the usable statements from a partially recovered PDF
and identify which pages still need review. The Windows setup uses a patched
Python runtime. See [release readiness](docs/RELEASE_READINESS.md) for the
tested filings and remaining checks.

### Added

- Explicit partial extraction results in the API, CLI, desktop and workbook.
  Unresolved pages remain visible for review; the CLI returns exit code `3`
  when it saves a partial workbook.
- An offline Equinix 2023 filing, expected workbook and accounting-mapping
  checks for a reproducible public example.
- An installation guide with a shared, checksum-verified pip bootstrap,
  unattended setup and an isolated environment migration procedure.
- An AI agent usage guide covering installation, CLI and Python workflows,
  page-selection review, output inspection, and recovery.
- A desktop workspace with contextual PDF settings, extraction-stage progress,
  statement and check summaries, and recovery guidance with Retry.
- Keyboard help, session text scaling from 100–200%, and Windows system colors.
- Automatic PDF statement discovery and a review step for manual selections
  over 50 pages. Large selections can retain the entered pages or use a
  conservative suggestion.
- Workbook checks for supported source layouts, financial relationships, and
  extraction coverage, with warnings and untested checks retained for review.
- An experimental PDF comparison worksheet, currently named `Experiential`.
  It runs separately from the baseline extraction and adds processing time.

### Improved

- PDF table extraction uses an adaptive strategy, with an option to run all
  table methods for comparison.
- Statement presentation preserves source labels, dates, equity components,
  and investment schedule fields for supported layouts.
- Recover supported statement headings, fund share classes, investment
  schedule rows and affiliate rollforwards while retaining source evidence.
- Optional PyMuPDF balance-sheet recovery adds trailing rows only when both
  readers agree on reporting periods, existing rows and the continuation.
- Regression reports verify approved source digests, reject redirected
  artifact paths and accept explicitly selected, identical relocated PDFs.
  Mapping comparisons require the approved reference and its complete run list.
- Setup retains draft values during a session and identifies changes since the
  last successful extraction. Results provide workbook and output-folder actions.
- Every exported sheet reserves three blank top rows and two width-1 left
  columns. Worksheets use no merged cells, hidden rows or columns, or freeze panes.

### Fixed

- Include the fixtures needed to run the table completeness tests from the
  source archive, along with the documented exporter patch and requirements files.
- Keep HTML footnotes out of reporting-period amounts and preserve fund
  balances with their originating share classes.
- Distinguish basic and diluted EPS, fund balances and investment income in
  accounting mappings. Keep ambiguous source fields visible for review.
- Preserve the Eagle Point Q1 2026 exporter corrections in a separately
  documented patch for the original exporter.
- Apply the verified pip bootstrap before dependency installation in the
  Windows installer, CI, contributor, agent and release-smoke workflows.
- Reject unpatched Python runtimes before setup and return a failure status
  from unsuccessful unattended installation.
- Repaired selected BDC statement layouts, including amount alignment, wrapped
  disclosures, schedule fields, and separation of per-share section headings.
  Validation covers selected statement pages, not full-filing completeness.
- Recovered omitted liabilities and equity rows in a supported corporate
  balance-sheet layout and added checks for incomplete extraction. Acceptance
  remains limited to the source and page scope recorded in release readiness.
- Hardened desktop startup and shutdown behavior: the app refuses hidden-desktop
  startup, shows its main window, and warns before closing a pending extraction.

### Compatibility

- Windows installation and CI target Python 3.14.10 x64. Other eligible Python
  lines must meet the patch minimums in [installation](docs/INSTALLATION.md).
  Existing environments with an older interpreter must be recreated.
- Drag and drop now requires `tkinterdnd2>=0.7.0` for Tcl/Tk 9 compatibility.
- CLI callers must handle partial-output exit code `3` and review the saved
  workbook's unresolved issues before using its values.

### Known limitations

- The December 3 installation validation passed 1,147 tests and representative
  PDF, HTML and desktop error-recovery checks. The full 217-selection collection
  was not rerun for this candidate; hosted CI and remaining security follow-ups
  are recorded in [release readiness](docs/RELEASE_READINESS.md).
- Unsupported layouts and coverage warnings remain. Successful comparisons
  for selected pages do not establish completeness for other filings.
- Windows accessibility inspection found that the source and output fields and
  the extraction button lack accessible names. Keyboard and text-size tests
  passed. Narrator speech and rendering under an active contrast theme still
  need verification.
- Image-only PDFs require external OCR. Parser resource limits remain a known
  security limitation, as described in [SECURITY.md](SECURITY.md).

## 0.1.0 - 2026-09-10

- Prepared the repository for its first public release with an MIT license, a streamlined quick start, release guidance, and GitHub contribution templates.
- Added built-wheel installation smoke testing to CI and completed the package's public metadata links.
- Added an installable package, public Python API, command-line entry point, package metadata, and automated CI checks.
- Kept document-derived Excel text literal and disabled automatic formula and URL conversion.
- Rejected file URL authorities, UNC paths, and Windows device paths by default before filesystem access.
- Added contributor and architecture documentation plus security regression tests.
- Replaced the original monolithic script with focused extraction, normalization, mapping, audit, Excel, pipeline, and UI modules.
- Removed the embedded Base64 image, hardcoded desktop path, bundled Tabula JAR, and Java dependency.
- Added local PDF and HTML/iXBRL extraction, automatic statement-page detection, presentation-ready Excel output, explicit OCR-required reporting, and automated tests.
- Improved interim-statement workbook headers and recognition of banking income-statement sections.
- Preserved source values and provenance; missing values are not converted to zero and reporting periods are not invented.
