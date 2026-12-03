"""Runtime policy must stop package operations before touching an unsafe environment."""

from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from types import SimpleNamespace
import tomllib

from packaging.specifiers import SpecifierSet
import pytest


ROOT = Path(__file__).resolve().parents[1]
SPEC = spec_from_file_location("bootstrap_pip", ROOT / "scripts" / "bootstrap_pip.py")
bootstrap = module_from_spec(SPEC)
SPEC.loader.exec_module(bootstrap)


@pytest.mark.parametrize("minor,floor", [(11, 18), (12, 16), (13, 18), (14, 10), (15, 2)])
def test_security_floor_matches_package_metadata(minor, floor):
    metadata = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    requires = SpecifierSet(metadata["project"]["requires-python"])
    for patch in range(floor + 2):
        expected = patch >= floor
        assert bootstrap.runtime_supported((3, minor, patch, "final", 0)) == expected
        assert (f"3.{minor}.{patch}" in requires) == expected


@pytest.mark.parametrize("info", [
    (3, 10, 99, "final", 0), (3, 14, 10, "candidate", 1), (3, 16, 0, "alpha", 1),
])
def test_end_of_life_and_prerelease_interpreters_are_rejected(info):
    assert not bootstrap.runtime_supported(info)


def test_outdated_runtime_stops_before_any_package_operation(monkeypatch, capsys):
    monkeypatch.setattr(bootstrap.sys, "version_info", (3, 12, 14, "final", 0))
    monkeypatch.setattr(bootstrap.subprocess, "run", lambda *a, **k: pytest.fail("Package operation attempted"))
    assert bootstrap.main([]) == 1
    assert "existing virtual environment keeps its original Python" in capsys.readouterr().err


def test_runtime_only_check_has_no_package_operations(monkeypatch, capsys):
    monkeypatch.setattr(bootstrap.sys, "version_info", (3, 14, 10, "final", 0))
    monkeypatch.setattr(bootstrap.subprocess, "run", lambda *a, **k: pytest.fail("Package operation attempted"))
    assert bootstrap.main(["--check-runtime"]) == 0
    assert "OpenSSL:" in capsys.readouterr().out


@pytest.mark.parametrize("returncodes,expected_calls", [([7], 1), ([0, 8], 2), ([0, 0], 2)])
def test_bootstrap_failure_stops_later_stages(monkeypatch, returncodes, expected_calls):
    monkeypatch.setattr(bootstrap, "check_runtime", lambda: True)
    calls = []
    reports = []

    def run(command):
        calls.append(command)
        return SimpleNamespace(returncode=returncodes[len(calls) - 1])

    monkeypatch.setattr(bootstrap.subprocess, "run", run)
    monkeypatch.setattr(bootstrap, "report_packages", lambda: reports.append(True))
    assert bootstrap.main([]) == returncodes[-1]
    assert len(calls) == expected_calls
    assert bool(reports) == (returncodes == [0, 0])
