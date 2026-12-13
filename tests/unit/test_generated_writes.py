"""Generated files never overwrite someone's uncommitted work (PM, 13 Dec 2026: a regenerated
site/index.html copied into the shared tree erased ui's hunks, the second loss of its kind).

- A generator in a git working tree refuses a target whose working copy differs from HEAD unless
  --allow-dirty is given; --out DIR writes the same paths under DIR instead; a tree that is not a
  git working tree (a clean export) is written as before. All targets are checked before any is
  written.
- scripts/gate/land_generated.sh brings files from an export into the working copy by a 3-way
  merge (base HEAD, ours the working copy, theirs the export) and aborts on a conflict before
  writing anything.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
GENERATORS = ("sync_plans", "gen_llms", "gen_sdks", "sync_site_shell", "build_base_css",
              "gen_openapi_examples")  # fmt: skip

pytestmark = pytest.mark.skipif(shutil.which("git") is None or shutil.which("zsh") is None,
                                reason="drives git and zsh")  # fmt: skip
ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
       "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}  # fmt: skip


def _helper():
    spec = importlib.util.spec_from_file_location("_generated", ROOT / "scripts" / "_generated.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo, env=ENV, check=True, capture_output=True,
                          text=True).stdout  # fmt: skip


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    (repo / "site").mkdir(parents=True)
    (repo / "site" / "index.html").write_text("<h1>home</h1>\n<p>offers: 79</p>\n<p>faq</p>\n")
    (repo / "site" / "plans.json").write_text("{}\n")
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")
    return repo


def test_a_dirty_target_is_refused_unless_allowed_and_nothing_is_written(tmp_path):
    g, repo = _helper(), _repo(tmp_path)
    page = repo / "site" / "index.html"
    page.write_text(page.read_text() + "<p>someone's work</p>\n")  # uncommitted
    plans = repo / "site" / "plans.json"
    with pytest.raises(SystemExit) as e:
        g.Writer(repo).write_all({plans: '{"new": 1}\n', page: "<h1>regenerated</h1>\n"})
    assert e.value.code == 3
    assert "someone's work" in page.read_text() and plans.read_text() == "{}\n"  # none written
    g.Writer(repo).write_all({plans: '{"new": 1}\n'})  # a clean target is written in place
    assert plans.read_text() == '{"new": 1}\n'
    g.Writer(repo, allow_dirty=True).write_all({page: "<h1>regenerated</h1>\n"})
    assert page.read_text() == "<h1>regenerated</h1>\n"


def test_out_writes_beside_the_tree_and_an_export_is_written_as_before(tmp_path):
    g, repo = _helper(), _repo(tmp_path)
    page = repo / "site" / "index.html"
    page.write_text("<p>someone's work</p>\n")
    out = tmp_path / "gen"
    g.Writer(repo, out=out).write_all({page: "<h1>regenerated</h1>\n"})
    assert (out / "site" / "index.html").read_text() == "<h1>regenerated</h1>\n"
    assert page.read_text() == "<p>someone's work</p>\n"
    export = tmp_path / "export"  # git archive: no .git
    (export / "site").mkdir(parents=True)
    g.Writer(export).write_all({export / "site" / "plans.json": "{}\n"})
    assert (export / "site" / "plans.json").read_text() == "{}\n"


@pytest.mark.parametrize("name", GENERATORS)
def test_every_generator_writes_through_the_guard(name):
    text = (ROOT / "scripts" / f"{name}.py").read_text()
    assert "from _generated import" in text and ".write_all(" in text, name
    assert ".write_text(" not in text and ".write_bytes(" not in text, name


def _land(repo: Path, export: Path, *paths: str) -> subprocess.CompletedProcess:
    script = repo / "scripts" / "gate" / "land_generated.sh"
    script.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(ROOT / "scripts" / "gate" / "land_generated.sh", script)
    return subprocess.run(["zsh", str(script), str(export), *paths], cwd=repo, env=ENV,
                          capture_output=True, text=True)  # fmt: skip


def test_landing_generated_files_keeps_uncommitted_hunks(tmp_path):
    repo = _repo(tmp_path)
    page = repo / "site" / "index.html"
    page.write_text("<h1>home</h1>\n<p>offers: 79</p>\n<p>faq</p>\n<p>ui's toggle</p>\n")
    export = tmp_path / "export"
    (export / "site").mkdir(parents=True)
    (export / "site" / "index.html").write_text("<h1>home</h1>\n<p>offers: 159</p>\n<p>faq</p>\n")
    (export / "site" / "plans.json").write_text('{"builder": 159}\n')
    r = _land(repo, export, "site/index.html", "site/plans.json")
    assert r.returncode == 0, r.stdout + r.stderr
    assert page.read_text() == ("<h1>home</h1>\n<p>offers: 159</p>\n<p>faq</p>\n"
                                "<p>ui's toggle</p>\n")  # both: the regen and the hunk  # fmt: skip
    assert (repo / "site" / "plans.json").read_text() == '{"builder": 159}\n'


def test_a_conflicting_hunk_aborts_before_anything_is_written(tmp_path):
    repo = _repo(tmp_path)
    page = repo / "site" / "index.html"
    mine = "<h1>home</h1>\n<p>offers: 99 (ui's draft)</p>\n<p>faq</p>\n"
    page.write_text(mine)
    export = tmp_path / "export"
    (export / "site").mkdir(parents=True)
    (export / "site" / "plans.json").write_text('{"builder": 159}\n')
    (export / "site" / "index.html").write_text("<h1>home</h1>\n<p>offers: 159</p>\n<p>faq</p>\n")
    r = _land(repo, export, "site/plans.json", "site/index.html")
    assert r.returncode == 3 and "conflict" in r.stdout.lower(), r.stdout + r.stderr
    assert page.read_text() == mine and (repo / "site" / "plans.json").read_text() == "{}\n"


if __name__ == "__main__":
    sys.exit(pytest.main([__file__]))
