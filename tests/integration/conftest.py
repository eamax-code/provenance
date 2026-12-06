"""Integration-test setup: every response from a route with a documented model is validated
against it (DX-4, tests/integration/_documented_check.py)."""

from tests.integration import _documented_check

_documented_check.install()
