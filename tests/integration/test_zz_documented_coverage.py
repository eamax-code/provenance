"""DX-4 (PM 6 Dec): every route with a documented 200 model was validated against a real response
somewhere in the suite. Named to run last; run alone it skips (no responses to count)."""

from __future__ import annotations

import pytest

from tests.integration import _documented_check as check


def test_every_documented_route_was_validated_against_a_real_response(client):
    documented = check.documented_routes(client.app)
    assert len(documented) >= 25
    if not check.VALIDATED:
        pytest.skip("counts the responses of the whole suite: run with it")
    missing = sorted(set(documented) - check.VALIDATED)
    assert not missing, f"documented routes never validated against a real response: {missing}"
