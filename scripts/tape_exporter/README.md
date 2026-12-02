# Eagle Point Q1 2026 tape exporter

The [exporter patch](eagle-point-q1-2026.patch) updates the batch exporter used to produce the Eagle Point Q1 2026 tape. It keeps section footnotes with their headings, preserves issuer punctuation, and adds asset class, industry and country of risk to each investment and unfunded commitment. The balance checks locate the position type by its column heading.

## Apply to the original exporter

Start in a working copy of the exporter from the Phase 1 archive, `Tape exporter and prior run.zip`, in the directory containing `corp.py` and `deliver.py`. In PowerShell, set `$patch` to the full path of `eagle-point-q1-2026.patch` in this checkout, then run the following commands.

```powershell
git -c core.autocrlf=true apply --no-index --check "$patch"
if ($LASTEXITCODE -ne 0) { throw "The patch does not match this exporter." }
git -c core.autocrlf=true apply --no-index "$patch"
Get-FileHash -Algorithm SHA256 corp.py, deliver.py
```

The hashes below identify the original and corrected Windows files.

| File | Original SHA-256 | Corrected SHA-256 |
|---|---|---|
| corp.py | e7850e7026a6d1cd774b85f45d5e4ed55ddba5dc9cfca6f2528306b52a3978a7 | eb86d30624f5f5afbf82783dc718da0c3290442d058c7ceeac39af3718b7cd83 |
| deliver.py | a53ec9cfc909d2834c504f3e7ffc80fd50a7031ada6a2499bbd0092c57826e1a | 75cda7fb38e1842be6f939cce8a36983e283b996b404a72d5ffdcfd8c86c8fc7 |

## Verified delivery

The corrected workbook contains 257 investments, two unfunded commitments and eight forwards. The source comparison verified eight corrected text cells and 777 classification values. All 19 other tapes and all 217 historical filing selections matched their previous accepted outputs.

| Deliverable | SHA-256 |
|---|---|
| Eagle Point Credit Company Q1 2026.xlsx | ca92632f12ec3c3cb287048eed77fe6dd8368159de69243b833e3e45cb025b0d |
| FinExtract Excel Tapes v2.zip | 1b743e87e6921ccbab5072b46465d326307c1ea547804527df8892a16614420e |
