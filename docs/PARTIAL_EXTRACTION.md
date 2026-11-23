# Partial extraction outcomes

Phase 2 established explicit partial-result reporting and regression controls.
Phase 3 adds bounded recovery when selected PDF schedule candidates disagree
at the same row coordinates. It preserves usable output while keeping the
conflicting pages explicitly unresolved.
Phase 5 adds a separate, bounded statement-heading recovery for explicitly
selected PDF pages only after the original pipeline produces no statements.

## Outcome contract

| Outcome | API | Extraction CLI | Presentation |
| --- | --- | --- | --- |
| Completed | Returns a result with `status == "completed"` and a workbook path. | Exit `0`; workbook path on stdout. | Existing result summary and findings. |
| Partial | Returns a result with `status == "partial"`, explicit `partial_issues`, and a workbook path. | Exit `3`; workbook path on stdout, partial warning and issue details on stderr. | Partial headline in the desktop and existing `Review` sheet, with unresolved sections and pages. |
| Failed | Raises an exception. | Existing error handling; validation, page-review and file-system errors exit `2`. Other exceptions may produce a traceback. | Existing error presentation. Any file left behind is unverified. |

Completed means the extraction finished, not that every source value has been
verified. Existing `WARN`, `FAIL`, `ERROR`, and `NOT_TESTED` audit findings do not
automatically change the execution outcome to partial. Partial requires an
explicit unresolved issue, and cannot be inferred from a leftover workbook.

`PartialExtractionIssue` is exported from `financial_statement_extract`. Each
record contains:

- `code`: a stable reason identifier.
- `section`: the unresolved statement or schedule.
- `detail`: a concrete description of what remains unresolved.
- `pages`: distinct 1-based PDF page positions as a tuple; required for PDF
  results and restricted to selected pages when a page plan exists.
- `table_ids`: distinct source table identifiers as a tuple when applicable.

`ExtractionResult.partial_issues` defaults to an empty list. Its derived `status`
and `partial_review_rows()` validate the records. The writer validates them
before creating the workbook. Recovery code must supply issues explicitly;
callers cannot mark an export completed while leaving unresolved issues attached.

The existing `Review` sheet receives `PARTIAL` rows. Parsed statements and source
data are not modified by reporting. No sheets, formats, merged cells, hidden
rows or columns, or freeze panes are added. Required blank margins remain.
The desktop keeps Open workbook and Extract again available for partial output.

## PDF schedule recovery

The PDF pipeline catches only the dedicated same-position schedule-content
conflict. It excludes all Schedule of Investments grids on that page from the
formatted schedule, across extraction methods. Other statement types on the
same page and unaffected schedule pages remain available. Every original raw
candidate, normalized raw cell and source-text row is retained. The selected
page plan is unchanged, and each excluded schedule page receives a partial issue
with its candidate IDs. Existing page-coverage findings remain visible.

Schedule text rows can cross page boundaries, so a partial schedule uses only
the retained source grids. Its text-derived value mappings and parsed-cell
records are withheld, preventing excluded content from reappearing through a
text fallback. Other statements' parsing and layout paths are unchanged.

The strict merger still rejects conflicts when called directly. Missing geometry
and different column schemas retain their existing warnings. Ambiguous geometry,
unsupported spans, unrelated parser errors and write failures still raise errors;
recovery does not match exception text or catch general `ValueError` instances.
No candidate wins a conflict, and no rows are deduplicated by value alone.

If nothing usable remains after excluding a conflicting schedule, the existing
no-statements error still applies. This recovery does not enable raw-only exports.

## PDF statement spacing recovery

An explicitly selected PDF that produces no statements can retry text reading
when a standalone heading exactly matches a known balance, income or cash-flow
title after whitespace removal. Previously usable exports bypass this path.
The retry uses `x_tolerance=1` only on upright text, requires unchanged line
counts and identical non-whitespace glyphs on every line, and confirms the
restored heading. The singular source title `Statements of Cash Flow` is
recognized within this recovery path without changing general detection.

Only parser copies receive restored spaces. Original text, raw table candidates,
normalized cells and selected page scope are preserved. Pages without verified
headings are excluded from formatted statements and analytical mappings, kept
in raw output, and reported as explicit partial issues. They cannot inherit a
neighboring statement's classification. A recovered balance-sheet grid that
fails completeness checking is also explicitly partial; the existing incomplete
balance-sheet warning remains visible. This does not repair the missing rows.

Recovery is recorded in `Review`. It does not perform OCR, rotate tables, guess
missing values, or suppress parser, PDF-read or write errors. If no usable
statement survives, the original no-statements failure remains. When auto
detection fails, source-supported explicit page selection is still required.

For American Tower's 2023 10-K, PDF pages 96-100 yield an explicitly partial
workbook: income and cash-flow statements, plus a balance-sheet grid ending
before equity. Page 99 is the sideways equity statement and remains raw only.
The balance-sheet text mappings contain later rows, but do not make its displayed
grid complete. Source units and periods remain unchanged; existing audit warnings
and untested reconciliations must still be reviewed.

## Collection controls

The regression worker records partial output with process exit `3`, a workbook
hash, the extraction payload and matching unresolved issues. The runner verifies
these before accepting a partial attempt as valid evidence. The runner's own
exit `3` still means an intentionally unfinished batch, such as `--max-new-runs`;
it is separate from an individual extraction worker's partial outcome.

- Completed to partial always blocks collection acceptance, even if every
  existing value still matches. This block cannot be waived by source review.
- Failed to completed or partial requires source review. For partial recovery,
  review is bound to the exact workbook, parsed content and unresolved issues.
- Reviewed partial output remains partial in reports and promoted references.
- Partial to completed, or a change in unresolved scope, requires review.
- Financial-value and workbook-rule comparisons continue for partial exports.
  Invalid evidence still fails explicitly.

Source review does not make unresolved sections complete. This phase does not
add a raw-only export path or relax the existing statement-metadata requirement.
Use the [collection acceptance procedure](REGRESSION_RELEASE.md) for future
recovery changes, preserving the approved reference and earlier evidence.

The [Phase 7 release record](PARTIAL_RECOVERY_RELEASE.md) identifies the four
reviewed partial recoveries in the active local reference, their unresolved
scope, regression proofs and rollback checkpoint. Promotion preserves their
partial status; it does not resolve the source limitations.
