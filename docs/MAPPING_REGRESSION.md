# Accounting mapping regression review

The public example uses Equinix's 2023 Form 10-K. The one-command check
recreates its income statement, compares all six workbook sheets and checks
eight accounting mappings against printed amounts for three years.
[Run the public example](../examples/equinix-2023/README.md)

The private comparison uses the collection reference in
`tests/regression-reference.json`. The workbook comparison checks the saved cells.
A second comparison checks the source label, concept ID, relationship,
confidence, section context, unit and value for each parsed period entry.
Core and full selections can cover the same source row.
[Reproduce the private comparisons](REGRESSION_RELEASE.md)

## Collection results

The run covered 217 selections from 113 distinct PDFs. Of these, 213
completed and four produced partial workbooks, the same four as in the
reference. Three additional inventory PDFs were outside those selections.
All 938 developer tests passed.

Across 216 selections, 22,440 analytical period entries changed. This count
includes added or removed rows and changes to values, units or mappings.
Of those entries, 1,333 gained a different, exact accounting concept.
The prior mapping was related for 1,145 of them and absent for 188.
The printed label and amount were located for every new assignment.
Every previously exact concept was retained.

| New exact concept | Period entries |
| --- | ---: |
| Net investment income or loss | 553 |
| Total equity from total net assets | 314 |
| Total liabilities and net assets | 278 |
| Combined basic and diluted earnings per share | 142 |
| Basic earnings per share | 26 |
| Diluted earnings per share | 20 |

The schedule check withheld 10,978 rows across 71 full selections because a
printed percentage or currency amount conflicted with its assigned column.
The check removed 16,242 analytical entries. Every other parsed entry and
all raw text and table cells matched the run immediately before this fix.
Each withheld row has a warning in the saved workbook.

The workbook comparison also located 2,302 changed investment-schedule
cells against the printed PDF columns. They preserve source text where the
previous workbook had stored incomplete digits or a footnote list as a number.

Replaying table selection on all 10,303 saved source grids retained the
same grids as the reference. A separate run with the earlier PyMuPDF change
alone showed no changes to analytical mappings in any of the 217 selections.
That change recovered nine American Tower equity rows and 18 amounts on PDF
page 96. Its sideways statement on page 99 still requires review.

## Findings from source review

- In the Capital Southwest and Saratoga filings, the parser included the first
  balance-sheet figure in the label for total liabilities and net assets.
  In Prospect Capital, it joined several rows covering investment income,
  realized losses and preferred-stock issuance.
  These malformed labels now retain their source text for review.
- Main Street Capital's 2023 Form 10-K wraps the weighted-average share label
  across two lines on PDF page 76. The exported row retains the full label
  beside 81,916,663, 74,482,176 and 68,960,923 shares.
- In Ares Capital's schedule, the table reader sometimes put two decimal
  figures such as 49.2 and 49.2 in one cell. Such cells remain available in
  the raw output and cannot qualify a grid for the formatted schedule.
  Existing schedule grids with stacked comma-grouped figures retain their
  source text in the workbook.
- Blue Owl Capital and Blackstone Secured Lending have three cash-flow
  statements whose formatted layouts changed. Across six PDF pages, all 319
  amounts and dashes match the printed rows and period columns. In two Blue
  Owl statements, the supplemental heading shares a cell with the label for
  interest paid.
- In two Sixth Street Specialty Lending filings, the analytical income
  statement includes material from investment schedules. In the annual
  filing, two fragments appear on PDF pages 187 and 190 while their parsed
  labels refer to pages 185 and 189. The workbook now retains the fragments
  as text. Four fragments from two combined headers on page 22 of the
  quarterly filing retain an inherited related net-income mapping. These
  mappings, the sheet assignment and the two annual page references still
  require analyst review.
- Nuveen Churchill Direct Lending reports three Element 78 delayed-draw
  positions on PDF page 113 of its 2025 Form 10-K. Their par amounts are
  15,233, 2,972 and 2,595. Two positions have identical labels and footnotes.
  The analytical output retains all three in the printed order, including
  the dash for the first position's cost and its negative fair value of 155.
- Palmer Square Capital BDC's 2025 Form 10-K prints 224.3% of net assets in
  its first-lien subtotal on PDF page 124. A shortened row had placed that
  percentage under fair value. The parser now withholds the analytical row
  and quotes it in Review when a printed unit conflicts with its column.
- In PhenixFIN's June 2026 filing, the text parser inferred two columns
  from a schedule with four value headings. All 200 analytical rows had
  unit conflicts. The ten source pages are still available in the formatted
  schedule, and all 1,234 populated cells matched the reference workbook.
- Some Stellus Capital footers still appear as costs in analytical records.
  For example, the 2025 annual filing prints page number 149 on PDF page
  248 after the body text on page 247. The recorded cost of 149 is spurious.
- OFS Capital's June 2026 10-Q wraps 13,398,078 shares across two lines on
  PDF page 12. The previous export turned the first fragment into 133,980.
  The new export keeps `13,398,0` as text above `78`, with a Review warning.
  An analyst still needs to reconcile that share count.
- On Equinix's balance sheet, total stockholders' equity now has equity
  context. Additional paid-in capital and retained earnings still carry
  liability context in the analytical records on PDF page 92. The filing
  presents both under common stockholders' equity.
