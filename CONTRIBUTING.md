# Contributing

Thank you for considering a contribution to Financial Statement Extract. Clear, focused improvements are welcome. Changes should preserve source fidelity, reviewability, and safe local defaults.

Before opening an issue or pull request, please remove all confidential or identifying information. Report suspected vulnerabilities through the private process in [SECURITY.md](SECURITY.md), not through a public issue.

## Development setup

On Windows, run `install_dependencies.bat` from the repository root. It creates or reuses `.venv`, verifies the pip bootstrap and installs the project with its development tools. Use `install_dependencies.bat --no-pause` for unattended setup.

Use 64-bit Python 3.14.10 for Windows development. See
[runtime requirements and migration](docs/INSTALLATION.md) for explicit
interpreter selection and existing environments. Manual equivalent:

```powershell
py -3.14 -I scripts\bootstrap_pip.py --check-runtime
if ($LASTEXITCODE -ne 0) { throw "Python runtime check failed." }
py -3.14 -m venv .venv
if ($LASTEXITCODE -ne 0) { throw "Environment creation failed." }
.\.venv\Scripts\python.exe -I scripts\bootstrap_pip.py
if ($LASTEXITCODE -ne 0) { throw "Pip or certificate setup failed." }
.\.venv\Scripts\python.exe -m pip install --editable ".[dev]"
if ($LASTEXITCODE -ne 0) { throw "Dependency installation failed." }
```

## Before submitting a change

Run the same checks used by CI:

```powershell
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m build
```

Add regression tests for bug fixes and document any change to extraction semantics, supported inputs, workbook output, or security boundaries.

## Data-handling rules

- Never commit client filings, generated workbooks, credentials, or identifying test data.
- Use synthetic, public, or irreversibly anonymized fixtures.
- Preserve raw source values and provenance; do not convert missing values to zero or invent reporting periods.
- Keep network and Windows device paths disabled by default.
- Keep document-derived spreadsheet text inert.

## Pull requests

Please keep changes focused, explain user-visible behavior, list the checks run, and identify any limitations that were not tested. A change is not ready to merge while required CI checks are failing.

By contributing, you agree that your contribution will be licensed under the repository's [MIT License](LICENSE).
