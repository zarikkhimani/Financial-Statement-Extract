import os
import stat
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import regression_gate as gate
from scripts import regression_runner as runner


@pytest.mark.skipif(os.name != "nt", reason="Windows drive classification")
def test_mapped_source_is_rejected_before_directory_lookup(tmp_path, monkeypatch):
    from ctypes import windll

    def remote_drive(anchor):
        assert anchor == tmp_path.anchor
        return 4  # DRIVE_REMOTE

    monkeypatch.setattr(windll.kernel32, "GetDriveTypeW", remote_drive)
    monkeypatch.setattr(Path, "lstat", lambda path: pytest.fail(f"Unexpected lookup of {path}"))
    with pytest.raises(gate.EvidenceError, match="local drive"):
        gate.relocated_source_map([tmp_path / "source.pdf"])


@pytest.mark.parametrize("relative", ["core/../another/result.json", "core/result.json:copy", "core/NUL.txt"])
def test_rejects_invalid_artifact_names_before_filesystem_lookup(tmp_path, monkeypatch, relative):
    def unexpected_lookup(path):
        pytest.fail(f"Unexpected filesystem lookup of {path}")

    monkeypatch.setattr(Path, "lstat", unexpected_lookup)
    with pytest.raises(gate.EvidenceError, match="Invalid relative artifact path"):
        gate.contained(tmp_path, relative)


def test_outside_workbook_is_rejected_before_path_lookup(tmp_path, monkeypatch):
    run = tmp_path / "core" / "sample"
    run.mkdir(parents=True)
    outside = tmp_path / "elsewhere" / "workbook.xlsx"
    gate.write_json(run / "result.json", {"status": "completed", "workbook": str(outside)})
    original_lstat = Path.lstat

    def observe_lstat(path):
        assert path not in (outside.parent, outside)
        return original_lstat(path)

    def unexpected_resolve(path, *args, **kwargs):
        pytest.fail(f"Unexpected filesystem resolution of {path}")

    monkeypatch.setattr(Path, "lstat", observe_lstat)
    monkeypatch.setattr(Path, "resolve", unexpected_resolve)
    with pytest.raises(gate.EvidenceError, match="own run directory"):
        gate.run_files(tmp_path, "core/sample")


@pytest.mark.parametrize("mode,tag", [(stat.S_IFLNK, 0), (stat.S_IFDIR, 0xA0000003)])
def test_redirected_attempt_directory_is_rejected_before_reading_children(tmp_path, monkeypatch, mode, tag):
    attempt = tmp_path / "attempts/core/sample/0001"
    attempt.mkdir(parents=True)
    original_lstat = Path.lstat

    def observe_lstat(path):
        if path == attempt:
            return SimpleNamespace(st_mode=mode, st_reparse_tag=tag)
        assert attempt not in path.parents
        return original_lstat(path)

    monkeypatch.setattr(Path, "lstat", observe_lstat)
    with pytest.raises(gate.EvidenceError, match="Redirected artifact path"):
        runner.latest_attempt(tmp_path, {}, "core/sample")
