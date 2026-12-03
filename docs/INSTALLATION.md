# Python runtime requirements

Use standard 64-bit CPython 3.14.10 for Windows. The project CI pins this version.
Python's [3.14.10 release](https://www.python.org/downloads/release/python-31410/)
provides Windows downloads. Use the standard build with Tcl/Tk and pip, rather
than the embeddable or free-threaded distribution.

The installer and package metadata require the certificate security fixes in
these releases, as documented in the
[Python security advisory](https://discuss.python.org/t/109576):

| Python series | Minimum patch |
| --- | --- |
| 3.11 | 3.11.18 |
| 3.12 | 3.12.16 |
| 3.13 | 3.13.18 |
| 3.14 | 3.14.10 |
| 3.15 | 3.15.2 |

Prerelease interpreters are rejected by the bootstrap. Meeting the security
floor does not establish dependency or application compatibility. Windows CI
tests 3.14.10. Patched 3.11 and 3.12 releases are source-only on python.org and
have no Windows builds in the setup-python manifest checked on 2026-12-03.
The optional PyMuPDF dependency chain has Windows wheels for 3.14, but its
ONNX Runtime dependency has no 3.15 wheel as of that date.

The Windows 3.14.10 runtime uses Tcl/Tk 9. The project requires
[`tkinterdnd2` 0.7.0 or newer](https://pypi.org/project/tkinterdnd2/0.7.0/),
which includes the matching native drag-and-drop extension and retains Tcl/Tk 8
support. The former minimum, 0.4.2, fails to load under Tcl/Tk 9.

## Choose the interpreter

For a new environment, `install_dependencies.bat` selects `py -3.14` when the
Python launcher is available, otherwise `python` from PATH. If that selection
is missing or outdated, setup fails with instructions. Choose a specific
executable with a process-local variable in PowerShell:

```powershell
$env:FINEXTRACT_PYTHON = 'C:\path\to\Python314\python.exe'
.\install_dependencies.bat --no-pause
if ($LASTEXITCODE -ne 0) { throw "Installation failed." }
```

`FINEXTRACT_PYTHON` is an executable path without surrounding quote characters
in its value. It selects the base Python only when `.venv` is absent. An existing
`.venv` is checked directly, because installing a new Python does not upgrade
an existing virtual environment. Runtime checks run before package changes.
Successful bootstrap output records Python, OpenSSL, pip, certifi and pip's
bundled certifi versions.

## Validate an upgrade before replacing an environment

Keep the working `.venv` while testing a separate candidate. Replace the
interpreter path below with a patched installation. Run from the repository
root, and choose a candidate directory that does not already exist.

```powershell
$candidatePython = 'C:\path\to\Python314\python.exe'
if (Test-Path tmp\python-upgrade) { throw "Choose a new candidate directory." }
& $candidatePython -I scripts\bootstrap_pip.py --check-runtime
if ($LASTEXITCODE -ne 0) { throw "Python runtime check failed." }
& $candidatePython -m venv tmp\python-upgrade
if ($LASTEXITCODE -ne 0) { throw "Environment creation failed." }
.\tmp\python-upgrade\Scripts\python.exe -I scripts\bootstrap_pip.py
if ($LASTEXITCODE -ne 0) { throw "Pip or certificate setup failed." }
.\tmp\python-upgrade\Scripts\python.exe -m pip install --editable ".[dev,pymupdf]"
if ($LASTEXITCODE -ne 0) { throw "Dependency installation failed." }
.\tmp\python-upgrade\Scripts\python.exe -m pip check
if ($LASTEXITCODE -ne 0) { throw "Dependency verification failed." }
.\tmp\python-upgrade\Scripts\python.exe -m pytest
if ($LASTEXITCODE -ne 0) { throw "Tests failed." }
.\tmp\python-upgrade\Scripts\python.exe -m financial_statement_extract --help
if ($LASTEXITCODE -ne 0) { throw "CLI verification failed." }
.\tmp\python-upgrade\Scripts\financial-extract-gui.exe
```

Exercise file selection, drag and drop, PDF and HTML extraction, and normal
shutdown in the candidate GUI. Compare the generated workbooks with the source
and the public example. Follow [release validation](RELEASING.md) for a complete
acceptance review.

After the candidate passes, close the app and preserve the old environment
and its package list as recovery material. Recreate `.venv` using the selected
patched interpreter and run the installer again. Do not copy or rename the
candidate into `.venv`, because virtual environment scripts contain absolute
paths. Keep the old base Python available until the upgrade is accepted.
