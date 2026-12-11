"""The commit gate's scripts (PM, 11 Dec 2026): in the repo, free of personal paths and secrets,
and commit_stage.sh refuses every commit without a PostgreSQL pass on this HEAD with these files."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
GATE = ROOT / "scripts" / "gate"
SCRIPTS = (GATE / "run_pg_gate.sh", GATE / "commit_stage.sh")

pytestmark = pytest.mark.skipif(shutil.which("zsh") is None or shutil.which("git") is None,
                                reason="the gate scripts are zsh and drive git")  # fmt: skip


@pytest.mark.parametrize("script", SCRIPTS, ids=lambda p: p.name)
def test_the_scripts_are_portable_and_say_what_they_enforce(script):
    text = script.read_text()
    assert os.access(script, os.X_OK)
    assert subprocess.run(["zsh", "-n", str(script)]).returncode == 0
    assert not re.search(r"/Users/|/home/|/private/tmp|@[a-z0-9-]+\.[a-z]", text)  # no one's paths
    header = text.split("\nR=")[0]  # the comment block before the first line of code
    assert "PostgreSQL" in header and ("ENFORCES" in header or "WHY POSTGRESQL" in header)
    if script.name == "run_pg_gate.sh":
        assert "never printed" in header and "TEST_DATABASE_URL" in text


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    (repo / "scripts" / "gate").mkdir(parents=True)
    shutil.copy(GATE / "commit_stage.sh", repo / "scripts" / "gate" / "commit_stage.sh")
    (repo / "a.txt").write_text("one\n")
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}  # fmt: skip
    for cmd in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "base"]):
        subprocess.run(["git", *cmd], cwd=repo, check=True, env=env)
    return repo


def _stage(repo: Path, state: Path, stamp: str | None) -> subprocess.CompletedProcess:
    state.mkdir(exist_ok=True)
    if stamp is not None:
        (state / "stamp.t").write_text(stamp)
    (repo / "list.txt").write_text("a.txt\n")
    (repo / "msg.txt").write_text("change\n")
    env = {**os.environ, "GATE_ID": "t", "GATE_STATE_DIR": str(state),
           "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}  # fmt: skip
    return subprocess.run(["zsh", "scripts/gate/commit_stage.sh", "list.txt", "msg.txt"],
                          cwd=repo, env=env, capture_output=True, text=True)  # fmt: skip


def test_commit_stage_commits_only_with_a_postgresql_pass_on_this_head_and_these_files(tmp_path):
    repo, state = _repo(tmp_path), tmp_path / "state"
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True,
                          text=True, check=True).stdout.strip()  # fmt: skip
    (repo / "a.txt").write_text("two\n")
    blob = subprocess.run(["git", "hash-object", "a.txt"], cwd=repo, capture_output=True,
                          text=True, check=True).stdout.strip()  # fmt: skip
    refused = {
        "no stamp": None,
        "a SQLite pass": f"db=sqlite head={head}\na.txt={blob}\n",
        "another HEAD": f"db=postgresql head={'0' * 40}\na.txt={blob}\n",
        "the file changed after the gate": f"db=postgresql head={head}\na.txt={'0' * 40}\n",
    }
    for why, stamp in refused.items():
        (state := tmp_path / f"s-{len(why)}").mkdir()
        r = _stage(repo, state, stamp)
        assert r.returncode == 4 and "ABORT" in r.stdout, why
        assert subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True,
                              text=True).stdout.strip() == head, why  # fmt: skip
    r = _stage(repo, tmp_path / "ok", f"db=postgresql head={head}\na.txt={blob}\n")
    assert r.returncode == 0 and "mismatches: 0" in r.stdout, r.stdout + r.stderr
    shown = subprocess.run(["git", "show", "HEAD:a.txt"], cwd=repo, capture_output=True,
                           text=True).stdout  # fmt: skip
    assert shown == "two\n"
