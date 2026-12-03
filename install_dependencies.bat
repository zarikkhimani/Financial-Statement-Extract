@echo off
setlocal
set "INSTALL_PAUSE=1"
if /i "%~1"=="--no-pause" set "INSTALL_PAUSE="
if not "%~1"=="" if defined INSTALL_PAUSE goto usage
if not "%~2"=="" goto usage
if not defined INSTALL_PAUSE set "PIP_NO_INPUT=1"
cd /d "%~dp0"
set "VENV_PYTHON=%~dp0.venv\Scripts\python.exe"

if not exist "%VENV_PYTHON%" (
    call :create_environment
    if errorlevel 1 goto failed
)

if not exist "%VENV_PYTHON%" (
    echo Python environment creation failed.
    goto failed
)

"%VENV_PYTHON%" -I "%~dp0scripts\bootstrap_pip.py"
if errorlevel 1 (
    echo Pip or certificate setup failed. Project dependencies were not installed.
    goto failed
)

"%VENV_PYTHON%" -m pip install --editable ".[dev]"
if errorlevel 1 (
    echo Dependency installation failed.
    goto failed
)

echo Dependencies installed successfully.
if defined INSTALL_PAUSE pause
exit /b 0

:failed
if defined INSTALL_PAUSE pause
exit /b 1

:usage
echo Usage: install_dependencies.bat [--no-pause]
exit /b 2

:create_environment
set "BASE_ARGS="
if defined FINEXTRACT_PYTHON (
    set "BASE_PYTHON=%FINEXTRACT_PYTHON%"
    goto check_base
)
where py >nul 2>nul
if not errorlevel 1 (
    set "BASE_PYTHON=py"
    set "BASE_ARGS=-3.14"
    goto check_base
)
where python >nul 2>nul
if errorlevel 1 (
    echo Python 3 was not found. Install Python 3.14.10. See docs/INSTALLATION.md.
    exit /b 1
)
set "BASE_PYTHON=python"

:check_base
"%BASE_PYTHON%" %BASE_ARGS% -I "%~dp0scripts\bootstrap_pip.py" --check-runtime
if errorlevel 1 (
    echo Python runtime check failed. Set FINEXTRACT_PYTHON to a patched python.exe. See docs/INSTALLATION.md.
    exit /b 1
)
"%BASE_PYTHON%" %BASE_ARGS% -m venv .venv
if errorlevel 1 (
    echo Python environment creation failed.
    exit /b 1
)
exit /b 0
