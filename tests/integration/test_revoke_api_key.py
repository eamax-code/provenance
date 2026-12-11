"""P7: scripts/revoke_api_key.py revokes a key by its id (temporary keys go right after use)."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))


def test_a_key_is_revoked_by_its_id_and_stops_working(client, db, settings):
    import revoke_api_key

    from app.services.api_keys import create_key_record

    key, raw = create_key_record(db, settings, "load@example.org", "free", "P6 load", actor="test")
    db.commit()
    headers = {"X-API-Key": raw}
    assert client.get("/v1/companies/search", params={"q": "x"}, headers=headers).status_code \
        != 401  # fmt: skip
    assert revoke_api_key.revoke(db, key.id).is_active is False
    assert client.get("/v1/companies/search", params={"q": "x"}, headers=headers).status_code \
        == 401  # fmt: skip
    assert revoke_api_key.revoke(db, "no-such-id") is None
