"""A restore keeps customers' keys working (PM, 18 Dec): the key hashes are sha256(pepper:key), so a
restored database is useless with a new API_KEY_PEPPER. The restore drill checks it with a canary
key the operator made once (its raw value kept root-only and offline): when the restored database
holds active keys, the canary must authenticate through the restored API, or the drill fails.
And the SEC-01 probe's stats limit is the server's own (P6b: a default of 30 against 120)."""

from __future__ import annotations

import importlib
import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("restore_drill", ROOT / "deploy" / "restore_drill.py")
rd = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(rd)


@pytest.mark.parametrize("active,status,ok,word", [
    (0, None, True, "nothing to verify"),  # a first drill: the dump holds no keys yet
    (3, 200, True, "authenticated"),
    (3, 401, False, "API_KEY_PEPPER"),  # the env's pepper does not verify the restored keys
    (3, None, False, "no canary key given"),  # keys, nothing to check them with: fail loudly
    (3, 0, False, "no answer"),  # the API did not answer
])  # fmt: skip
def test_the_canary_verdict(active, status, ok, word):
    good, note = rd.canary_verdict(active, status)
    assert good is ok and word in note


def test_the_probe_checks_the_servers_own_stats_limit():
    from app.api.routes_stats import STATS_RATE_LIMIT_PER_MINUTE

    sys.path.insert(0, str(ROOT / "scripts"))
    probe = importlib.import_module("security_probe")
    assert probe.DEFAULT_STATS_LIMIT == STATS_RATE_LIMIT_PER_MINUTE == 120
