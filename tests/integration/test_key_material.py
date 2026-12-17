"""Security (PM, 18 Dec): no response carries key material. A key's secret part appears only once,
in the response that creates it; /v1/account, /v1/developer/api-keys and /v1/developer/profile
name a key by its id (key_id in the profile), never by any part of the secret."""

from __future__ import annotations

from tests.integration.test_accounts import SITE, outbox, sign_in  # noqa: F401


def _pieces(raw: str, n: int = 6) -> set[str]:
    # the secret part (after "prv_<env>_"); runs of 6 characters, long enough that a random match
    # in an ordinary body is not a concern (base64 key material)
    secret = raw.split("_", 2)[2]
    return {secret[i : i + n] for i in range(len(secret) - n + 1)}


def test_no_response_carries_any_part_of_a_keys_secret(client, outbox):  # noqa: F811
    sign_in(client, outbox)
    created = client.post("/v1/account/keys", json={"label": "nb"}, headers=SITE)
    assert created.status_code == 201
    raw, key_id = created.json()["api_key"], created.json()["id"]
    auth = {"X-API-Key": raw}
    bodies = {
        "/v1/account": client.get("/v1/account"),
        "/v1/developer/api-keys": client.get("/v1/developer/api-keys", headers=auth),
        "/v1/developer/profile": client.get("/v1/developer/profile", headers=auth),
        "PATCH /v1/developer/profile": client.patch(
            "/v1/developer/profile", json={"ui_theme": "light"}, headers=auth
        ),
    }
    pieces = _pieces(raw)
    for route, r in bodies.items():
        assert r.status_code == 200, (route, r.text)
        leaked = [p for p in pieces if p in r.text]
        assert not leaked, f"{route} carries part of the key's secret"
        assert "key_prefix" not in r.text, route
    assert bodies["/v1/developer/profile"].json()["key_id"] == key_id
