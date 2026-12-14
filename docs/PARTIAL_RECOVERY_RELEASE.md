# Reviewed partial-recovery reference

The local reference at `outputs/partial-recovery-phase7-20261122/approved-baseline/`
preserves the final combined recovery version. `tests/regression-reference.json`
identifies its sealed manifest. It retains the 213 previously successful exports
and adds four source-reviewed partial workbooks. Earlier income, period-column,
table-ending and completeness repairs remain protected. The original baseline
at `outputs/regression-table-completeness-phase6/approved-baseline/` is retained.

## Recovered exports and remaining limits

| Filing and selection | Useful output | Unresolved scope |
| --- | --- | --- |
| American Tower 2023 10-K, core, PDF pages 96-100 | Income, comprehensive income, cash flow and a partial balance grid | Page 99 is sideways and remains raw only. Page 96's displayed balance grid lacks nine equity-section amount rows. Fuller parsed mappings do not make that grid complete. |
| Morgan Stanley Direct Lending Fund 2025 10-K, expanded | Financial statements and unaffected schedule grids | Conflicting schedule candidates on PDF page 229 remain raw evidence; no candidate values were chosen. |
| Blackstone Secured Lending Fund 2025 10-K, expanded | Financial statements and unaffected schedule grids | Conflicting schedule candidates on PDF page 315 remain raw evidence; no candidate values were chosen. |
| Kayne Anderson BDC 2026 second-quarter 10-Q, expanded | Financial statements and unaffected schedule grids | Conflicting schedule candidates on PDF page 39 remain raw evidence; no candidate values were chosen. |

Each recovered run retains status `partial`, extraction exit code `3`, affected
pages, table IDs and issue details. The desktop and workbook Review sheet state
that review is required. Original raw evidence remains in the saved artifacts.
Existing reconciliation warnings, failed checks and unconfirmed source scopes
remain. DBRG's text encoding, TRV's damaged PDF and the unrelated ALL document
remain the three input exceptions. Core and expanded selections overlap.

Acceptance is regression evidence, not certification of every source value.
The gate protects formatted statement and schedule values, labels, periods,
units, field positions, coverage and workbook rules. Diagnostic raw-method cell
values are not numerically compared in ordinary future runs. The sealed baseline
retains their exact bytes; the source reviews and Phase 6 fresh-workbook read-back
cover the accepted artifacts.

## Validation and reproducibility

Phase 5 freshly extracted all 217 selections using the final recovery code.
Phase 6 rechecked that exact source and dependency fingerprint, passed all 815
tests and project quality checks, and performed four fresh CLI extractions and
two representative desktop extractions. All six new workbooks matched the
accepted outputs cell for cell. Phase 7 changes the local reference and these
records without changing extraction code or dependencies.

Phase 7 evidence is under `outputs/partial-recovery-phase7-20261122/`:

- `acceptance/` records fresh full acceptance and the promotion, including exact
  source-review decisions, test/build logs and the previous active reference.
- `validation/` records a complete positive comparison without historical
  decisions, rejection of the former failures and older missing-row outputs,
  and controls for losing recovered rows or clearing partial status.
- `before/`, `checkpoint/`, `phase7-only.patch`, `final-verification.json` and
  `evidence-manifest.json` preserve the before/after source, identities and hashes.

For future code or dependency changes, run the complete collection using the
[acceptance procedure](REGRESSION_RELEASE.md). Unchanged extraction evidence may
be checked again only when its fingerprints and full coverage verify. Do not
reuse old recovery decisions with the new reference. Losing a completed export
to partial status cannot be waived. Clearing or changing unresolved partial
scope requires fresh source review, and losing protected content blocks acceptance.

The Phase 5 timing evidence applies to the unchanged extraction version. It
contains twelve diagnostic repeats across two selections under variable host
conditions, not a whole-collection speed guarantee.

## Rollback

Restore a code checkpoint into a new, separate directory and verify it against
its source inventory. `before/working-source.zip` preserves the accepted Phase 6
working state, including pre-existing uncommitted work. `checkpoint/working-source.zip`
preserves the Phase 7 state. The Git bundle preserves committed history; the zip
preserves uncommitted files. The environment inventory records dependencies;
a fresh environment reconstruction was not tested.

For historical diagnosis, pass
`--reference outputs/partial-recovery-phase7-20261122/previous-reference.json`
to an isolated check. This leaves the active reference unchanged. An operational
rollback of the active pointer is a separate, explicit decision: first preserve
the current checkout and pointer, verify the archived reference and all its
baseline hashes through `scripts.regression_release.load_reference`, and restore
the archived pointer only if the current pointer still matches this promotion.
Keep both baselines and all evidence. Never select an older reference merely to
make a candidate with lost protected content pass.

This is a local baseline update. Git publication, package release and deployment
remain separate actions.
