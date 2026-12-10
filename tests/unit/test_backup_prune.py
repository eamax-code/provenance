"""The launchd backup job's prune (scripts/launchd/backup-db.sh): KEEP=3 removes the oldest of
four of its dumps and never a hand-made one, in a folder it may not list. Under launchd a folder
in ~/Documents can be written to but not listed ("Operation not permitted"), so a glob prune never
removed anything (Dec 2026); the folder here is made unreadable (write and search only) to stand
in for that."""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(
    os.environ.get("BACKUP_SCRIPT")
    or Path(__file__).resolve().parents[2] / "scripts" / "launchd" / "backup-db.sh"
)
STAMPS = ["2026-12-01T1020Z", "2026-12-07T2245Z", "2026-12-09T0337Z", "2026-12-09T2249Z"]

pytestmark = pytest.mark.skipif(shutil.which("zsh") is None, reason="the job is a zsh script")


def _prune(folder: Path, manifest: Path, keep: int = 3) -> str:
    env = {"PATH": "/usr/bin:/bin", "HOME": str(folder.parent), "BACKUP_DIR": str(folder),
           "MANIFEST": str(manifest), "KEEP": str(keep)}  # fmt: skip
    r = subprocess.run(["zsh", "-c", f"source {SCRIPT}; prune_dumps"], env=env,
                       capture_output=True, text=True, timeout=30)  # fmt: skip
    assert r.returncode == 0, r.stderr
    return r.stdout + r.stderr


@pytest.fixture
def folder(tmp_path):
    d = tmp_path / "provenance-backups"
    d.mkdir()
    yield d
    d.chmod(stat.S_IRWXU)  # readable again, so tmp_path can be cleaned up


def _dumps(folder: Path) -> list[Path]:
    paths = [folder / f"provenance-{s}.dump" for s in STAMPS]
    for p in paths:
        p.write_text("dump")
    (folder / "pre-np-irs2-write-2026-12-07T0722Z.dump").write_text("hand-made")
    return paths


def test_keep_3_removes_the_oldest_of_four_in_a_folder_it_cannot_list(folder, tmp_path):
    paths = _dumps(folder)
    manifest = tmp_path / "backup-dumps.txt"
    manifest.write_text("".join(f"{p}\n" for p in paths))
    folder.chmod(stat.S_IWUSR | stat.S_IXUSR)  # as launchd sees ~/Documents: no listing
    with pytest.raises(PermissionError):
        os.listdir(folder)
    out = _prune(folder, manifest)
    assert not paths[0].exists(), out
    assert all(p.exists() for p in paths[1:])
    assert (folder / "pre-np-irs2-write-2026-12-07T0722Z.dump").exists()
    assert manifest.read_text().split() == [str(p) for p in paths[1:]]
    assert f"removed {paths[0]}" in out
    assert _prune(folder, manifest) == ""  # three left: nothing more to remove


def test_a_hand_made_dump_or_a_path_elsewhere_is_never_removed(folder, tmp_path):
    paths = _dumps(folder)
    hand = folder / "pre-np-irs2-write-2026-12-07T0722Z.dump"
    elsewhere = tmp_path / f"provenance-{STAMPS[0]}.dump"
    elsewhere.write_text("not in the backup folder")
    manifest = tmp_path / "backup-dumps.txt"
    manifest.write_text(f"{hand}\n{elsewhere}\n" + "".join(f"{p}\n" for p in paths))
    out = _prune(folder, manifest)
    assert hand.exists() and elsewhere.exists(), out
    assert not paths[0].exists() and all(p.exists() for p in paths[1:])
    assert "not removed" in out


def test_no_manifest_or_few_dumps_removes_nothing(folder, tmp_path):
    paths = _dumps(folder)
    assert _prune(folder, tmp_path / "missing.txt") == ""
    manifest = tmp_path / "backup-dumps.txt"
    manifest.write_text("".join(f"{p}\n" for p in paths[:3]))
    assert _prune(folder, manifest) == ""
    assert all(p.exists() for p in paths)


def test_a_dump_rm_cannot_remove_stays_in_the_manifest_and_the_summary_says_so(folder, tmp_path):
    # PM, 11 Dec: macOS refused the job's rm of a dump it had not written ("Operation not
    # permitted"); the prune dropped it from the manifest anyway, so it was never tried again
    paths = _dumps(folder)
    manifest = tmp_path / "backup-dumps.txt"
    manifest.write_text("".join(f"{p}\n" for p in paths))
    folder.chmod(stat.S_IRUSR | stat.S_IXUSR)  # no write: rm fails, as macOS refused it
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), "BACKUP_DIR": str(folder),
           "MANIFEST": str(manifest), "KEEP": "3"}  # fmt: skip
    r = subprocess.run(["zsh", "-c", f"source {SCRIPT}; prune_dumps; prune_summary"], env=env,
                       capture_output=True, text=True, timeout=30)  # fmt: skip
    out = r.stdout + r.stderr
    assert paths[0].exists()
    assert manifest.read_text().split() == [str(p) for p in paths], out  # still tried next time
    assert r.returncode == 0, out
    assert f"not removed (rm failed): {paths[0]}" in out
    assert f"removed {paths[0]}" not in out.replace("not removed", "")
    assert r.stdout.rstrip().endswith(f"; prune stuck on 1 dump: {paths[0]}"), out
