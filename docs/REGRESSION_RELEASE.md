# Local collection acceptance

Run from the project root with the existing development environment. The
private PDF library and sealed reference must be available locally. Missing
evidence fails explicitly. Hosted CI exercises the synthetic tests and the
[public Equinix example](../examples/equinix-2023/README.md).

## New extractor change

```powershell
.venv\Scripts\python.exe scripts/regression_release.py run `
  --session outputs/regression-my-change `
  --output outputs/acceptance-my-change --workers 8
```

The command reads `regression-reference.json`, runs the full prepared collection,
and checks the actual saved workbooks. It then runs dependency checks, Ruff,
pytest, CLI startup, source/wheel builds, a built-wheel smoke check, and
`git diff --check`. Source code, tests and documentation must remain unchanged
during these checks. Neither Git commits nor remote publication are performed.

For changes to accounting mappings, also compare the parsed records. This
report includes changes to concept IDs, units and context even when the
workbook shows the same figures. It retains repeated labels and reports added
or removed period entries. Review the listed labels against the cited source
pages. The report contains private filing data and belongs under `outputs/`.

```powershell
.venv\Scripts\python.exe scripts/compare_mapping_coverage.py `
  --session outputs/regression-my-change --output outputs/my-change-mappings.json
```

The mapping command reads the sealed baseline, PDF inventory, and full run list
from the project's active `regression-reference.json`. To inspect a historical
session, supply its independently approved reference with `--reference PATH`.
The session must match the selected baseline digest and cover its full run list.
For a relocated input, pass `--source-pdf PATH` to approve a local copy of the
PDF with the same recorded SHA-256. Repeat this option for additional inputs.

The acceptance reference includes the earlier Phase 6 corrections. Returning a corrected
negative number to the old split text is a regression without needing to carry
the earlier review decisions into every run.

The table-completeness reference also protects recovered later rows and ending
balances. Its promotion and rollback evidence are in
`outputs/regression-table-completeness-phase6/`. Keep using the active reference
file; prior correction decisions are already incorporated into that baseline.

The partial-recovery Phase 7 reference builds on those corrections and retains
213 completed exports plus four explicitly partial recoveries. Its artifacts are
in `outputs/partial-recovery-phase7-20261122/approved-baseline/`. Earlier baselines
remain intact. Use the active reference without replaying historical review
decisions; those decisions are bound to their original baseline and artifacts.
See the [release record and rollback procedure](PARTIAL_RECOVERY_RELEASE.md).

## Resume or reuse matching evidence

An interrupted collection can resume with the original paths and `--resume`:

```powershell
.venv\Scripts\python.exe scripts/regression_release.py run `
  --session outputs/regression-my-change `
  --output outputs/acceptance-my-change --resume --workers 8
```

If extraction completed but the acceptance output directory already exists,
use a new acceptance directory. Finished extraction can be checked separately:

```powershell
.venv\Scripts\python.exe scripts/regression_release.py check `
  --session outputs/regression-my-change `
  --output outputs/acceptance-my-change-reviewed
```

Reuse requires the exact current program, dependencies, full selection, source
PDF hashes and completed attempt hashes. An interrupted newer attempt cannot
fall back to an older success. The checker ignores cached success claims and
recomputes the comparison. Changed code or dependencies require a new extraction
session. Changed tests or documentation require new acceptance checks.

The checker also verifies excluded PDFs against the input inventory. Every PDF
must have prepared jobs or a recorded input exception. Known extraction failures
remain unverified outcomes, even when unchanged.

Partial exports are verified workbook outcomes with explicit unresolved sections,
not worker infrastructure failures. They retain status `partial` in run records,
comparison reports and acceptance reports. `--resume` reuses matching partial
attempts; the underlying runner's `--retry-failed` option retries them too.

A previously completed export becoming partial always blocks acceptance and
cannot be waived by a review decision. A previously failed job producing a
workbook requires source review, including when the workbook is partial. Review
of a recovered partial workbook is bound to its exact saved workbook, parsed
content and unresolved issues. A changed artifact requires fresh review.

An approved partial export remains partial in any promoted reference. Removing
its partial status or changing its unresolved scope also requires review.
Ordinary numeric, label, period, unit, coverage and workbook-rule checks still
apply. See the [partial outcome contract](PARTIAL_EXTRACTION.md).

## Intentional correction and reference update

First inspect the reported differences against the source PDFs. Record exact
issue IDs and source evidence using the [gate decision format](REGRESSION_TESTING.md).
Use the active reference's manifest hash, not the historical Phase 3 hash.

```powershell
.venv\Scripts\python.exe scripts/regression_release.py check `
  --session outputs/regression-my-change `
  --output outputs/acceptance-my-change-reviewed `
  --decisions outputs/my-source-review.json `
  --promote-to outputs/regression-approved-next `
  --reason "Describe the source-supported corrections" `
  --activate-reference regression-reference.json
```

Promotion happens only after all acceptance checks pass. It copies the approved
workbooks and extraction records into a new sealed baseline, preserves historical
cases and the exact correction evidence, and records its parent reference.
The old baseline remains intact. A new reference pointer is written only after
the new baseline verifies. Without the promotion arguments, acceptance never
changes the reference. Never select an older reference to hide a regression.

## Decision and limits

Exit 0 means local collection acceptance. Exit 1 means unreviewed numerical or
coverage changes. Exit 2 means invalid evidence or failed code checks. An
interruption returns 130. `ACCEPTANCE.md`, `acceptance.json`, `comparison.json`,
the check logs and built distributions are saved in the new output directory.

Results separate unchanged runs, reviewed changes, worse/unreviewed changes,
unverified outcomes, `partial_reviewed` and `partial_unchanged`. Partial exports
are counted separately and remain incomplete after review. Numeric storage counts include numeric headings and
are not source-accuracy percentages. Core and expanded scopes overlap. Worker
seconds are summed across concurrent jobs. Manual cleanup time is reported as
unmeasured, not zero.

Acceptance protects the observed numbers, labels, periods, units, field
positions, coverage and workbook rules. It does not certify every source amount
or fix existing omissions. Cosmetic headings can remain warnings. Improvements
in one filing cannot offset an unexplained regression in another.

This is local extractor acceptance. Public release, clean installation across
supported Python versions, security review, UI/accessibility acceptance, remote
Git changes and publication remain separate under [RELEASING.md](RELEASING.md).
