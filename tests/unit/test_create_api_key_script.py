"""scripts/create_api_key.py (PM, 18 Dec, after 819a5f0): the operator's summary line names a key
by its id and plan, never by any part of the secret (the raw key is printed once, on its own
line)."""

from __future__ import annotations

import importlib
import sys
from types import SimpleNamespace


def test_the_summary_line_carries_no_key_characters():
    sys.path.insert(0, "scripts")
    script = importlib.import_module("create_api_key")
    kid = "1d58e59d-23e9-4345-8e27-bebbf1cc6072"
    key = SimpleNamespace(id=kid, key_prefix="prv_live_AbCdEfGh", plan="free")
    line = script.summary(key)
    assert line == f"key_id={kid} plan=free"
    assert "prefix" not in line and "AbCdEfGh" not in line
