"""scripts/detach.sh --awake (PM, 23 Dec): the job runs under caffeinate only when asked; the
default launch is unchanged during the freeze."""

from __future__ import annotations

import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DETACH = ROOT / "scripts" / "detach.sh"

pytestmark = pytest.mark.skipif(shutil.which("zsh") is None, reason="detach.sh is zsh")


def _run(tmp_path: Path, name: str, *flags: str) -> str:
    stub = tmp_path / "caffeinate"  # records its arguments, then runs the job like caffeinate does
    stub.write_text('#!/bin/sh\necho "awake $1 $2" >> "$MARK"\nshift 2\nexec "$@"\n')
    stub.chmod(0o755)
    mark = tmp_path / f"{name}.mark"
    env = {**os.environ, "DETACH_CAFFEINATE": str(stub), "MARK": str(mark)}
    job = f'echo "job ran" >> "{mark}"; sleep 2'  # detach.sh checks it is alive after 1 s
    subprocess.run([str(DETACH), name, str(tmp_path), *flags, "--", "sh", "-c", job],
                   env=env, check=True, capture_output=True, timeout=30)  # fmt: skip
    for _ in range(50):
        if mark.exists() and "job ran" in mark.read_text():
            break
        time.sleep(0.1)
    return mark.read_text()


def test_awake_runs_the_job_under_caffeinate_and_the_default_does_not(tmp_path):
    assert _run(tmp_path, "with", "--awake").splitlines() == ["awake -i -s", "job ran"]
    assert _run(tmp_path, "without").splitlines() == ["job ran"]
    assert _run(tmp_path, "both", "--cwd", str(tmp_path), "--awake").splitlines() == [
        "awake -i -s",
        "job ran",
    ]
