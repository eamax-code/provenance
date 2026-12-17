"""The UI checks refuse options they do not know (PM, 17 Dec).

Rehearsing runbook 6.5 showed that check.mjs ignored an option it did not know: on an older
checkout without --rpm, or with a typo such as --rmp, a production audit would run unpaced, and
the demo key's daily cap would be spent mid-audit, without a word. Both scripts now exit 2 with
a message before they look for Chrome, so these run anywhere node 22 or later is installed.
"""

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
UI = ROOT / "scripts" / "ui_checks"
NODE = shutil.which("node")


def _node_major() -> int:
    if not NODE:
        return 0
    out = subprocess.run([NODE, "--version"], capture_output=True, text=True, check=False).stdout
    try:
        return int(out.strip().lstrip("v").split(".")[0])
    except ValueError:
        return 0


pytestmark = pytest.mark.skipif(_node_major() < 22, reason="node 22 or later is not installed")


def _run(script: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [NODE, str(UI / script), *args], capture_output=True, text=True, timeout=60, check=False
    )


@pytest.mark.parametrize(
    ("args", "needle"),
    [
        (["--rmp", "public=50"], "unknown option --rmp"),
        (["--base"], "--base needs a value"),
        (["--rpm", "publc=50"], "classes are public, stats, demo, keyed and other"),
        (["--rpm", "demo=0"], "each a number above 0"),
    ],
)
def test_check_refuses_unknown_options(args, needle):
    r = _run("check.mjs", *args)
    assert r.returncode == 2, (r.returncode, r.stdout[-300:], r.stderr[-300:])
    assert needle in r.stderr


def test_cls_refuses_unknown_options():
    r = _run("cls.mjs", "--rmp", "x")
    assert r.returncode == 2
    assert "unknown option or missing value: --rmp" in r.stderr
