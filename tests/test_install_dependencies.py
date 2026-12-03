"""Exercise unattended batch control flow without downloading packages."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import venv

import pytest


pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows batch installer")
INSTALLER = Path(__file__).resolve().parents[1] / "install_dependencies.bat"


def run_installer(folder, *args, env=None):
    return subprocess.run(
        ["cmd.exe", "/d", "/c", "install_dependencies.bat", *args],
        cwd=folder, env=env, input="", capture_output=True, text=True, timeout=30,
    )


@pytest.mark.parametrize("bootstrap_code,install_code,expected_events", [
    (0, 0, ["bootstrap", "install"]),
    (9, 0, ["bootstrap"]),
    (0, 8, ["bootstrap", "install"]),
])
def test_unattended_installation_stops_on_failure_without_pausing(
    tmp_path, bootstrap_code, install_code, expected_events,
):
    folder = tmp_path / "project with spaces"
    folder.mkdir()
    shutil.copy2(INSTALLER, folder)
    venv.EnvBuilder(with_pip=False).create(folder / ".venv")
    scripts = folder / "scripts"
    scripts.mkdir()
    trace = folder / "stages.txt"
    # Use real Python processes with small stand-ins for the two install stages.
    stage = (
        "import os, sys\nfrom pathlib import Path\n"
        "assert os.environ['PIP_NO_INPUT'] == '1'\n"
        "with Path({trace!r}).open('a') as handle:\n"
        "    handle.write({event!r} + '\\n')\n"
        "sys.exit({code})\n"
    )
    (scripts / "bootstrap_pip.py").write_text(
        stage.format(trace=str(trace), event="bootstrap", code=bootstrap_code), encoding="utf-8",
    )
    (folder / "pip.py").write_text(
        stage.format(trace=str(trace), event="install", code=install_code), encoding="utf-8",
    )
    completed = run_installer(folder, "--no-pause")
    assert completed.returncode == (1 if bootstrap_code or install_code else 0)
    assert trace.read_text().splitlines() == expected_events
    assert "Press any key" not in completed.stdout
    assert ("Dependencies installed successfully." in completed.stdout) == (
        bootstrap_code == install_code == 0
    )


@pytest.mark.parametrize("environment_conflict", [False, True])
def test_unattended_environment_failure_exits_without_pausing(tmp_path, environment_conflict):
    shutil.copy2(INSTALLER, tmp_path)
    # A process-local PATH isolates missing-Python and failed-creation cases.
    search_path = str(Path(os.environ["SystemRoot"]) / "System32")
    if environment_conflict:
        (tmp_path / ".venv").write_text("Blocks environment creation.", encoding="utf-8")
        search_path += os.pathsep + sys.base_prefix
    env = dict(os.environ, PATH=search_path)
    env.pop("FINEXTRACT_PYTHON", None)
    if environment_conflict:
        (tmp_path / "scripts").mkdir()
        (tmp_path / "scripts" / "bootstrap_pip.py").write_text("", encoding="utf-8")
    completed = run_installer(tmp_path, "--no-pause", env=env)
    assert completed.returncode == 1
    assert "Press any key" not in completed.stdout
    assert "failed" in completed.stdout or "Python 3 was not found" in completed.stdout
    assert not (tmp_path / ".venv").is_dir()


@pytest.mark.parametrize("args", [("--unknown",), ("--no-pause", "--unknown")])
def test_invalid_installation_arguments_fail_before_setup(tmp_path, args):
    shutil.copy2(INSTALLER, tmp_path)
    completed = run_installer(tmp_path, *args)
    assert completed.returncode == 2
    assert "Usage:" in completed.stdout
    assert "Press any key" not in completed.stdout
    assert not (tmp_path / ".venv").exists()


def test_explicit_interpreter_is_checked_before_environment_creation(tmp_path):
    shutil.copy2(INSTALLER, tmp_path)
    (tmp_path / "scripts").mkdir()
    trace = tmp_path / "runtime-check.txt"
    (tmp_path / "scripts" / "bootstrap_pip.py").write_text(
        "import sys\nfrom pathlib import Path\n"
        "assert sys.argv[1:] == ['--check-runtime']\n"
        f"Path({str(trace)!r}).write_text(sys.executable)\n"
        "sys.exit(1)\n", encoding="utf-8",
    )
    env = dict(os.environ, FINEXTRACT_PYTHON=sys.executable)
    completed = run_installer(tmp_path, "--no-pause", env=env)
    assert completed.returncode == 1
    assert Path(trace.read_text()).samefile(sys.executable)
    assert not (tmp_path / ".venv").exists()
    assert "runtime check failed" in completed.stdout


def test_existing_environment_is_checked_even_with_a_new_base_selected(tmp_path):
    shutil.copy2(INSTALLER, tmp_path)
    venv.EnvBuilder(with_pip=False).create(tmp_path / ".venv")
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "bootstrap_pip.py").write_text(
        "import sys\nassert sys.prefix != sys.base_prefix\nsys.exit(1)\n", encoding="utf-8",
    )
    env = dict(os.environ, FINEXTRACT_PYTHON=str(tmp_path / "does-not-exist.exe"))
    completed = run_installer(tmp_path, "--no-pause", env=env)
    assert completed.returncode == 1
    assert "Project dependencies were not installed" in completed.stdout
    assert "runtime check failed" not in completed.stdout
