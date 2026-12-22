"""F-007 (QA, 22 Dec): every operation the OpenAPI marks as keyed documents its 401 (watchlists,
IPOs, nonprofits and charities left it out, and answered 401 without a key)."""

from __future__ import annotations


def test_every_keyed_operation_documents_401(client):
    spec = client.get("/openapi.json").json()
    missing = [
        f"{m.upper()} {p}"
        for p, ms in spec["paths"].items()
        for m, op in ms.items()
        if op.get("security") == [{"ApiKeyAuth": []}] and "401" not in op["responses"]
    ]
    assert not missing, missing
    assert spec["paths"]["/v1/ipos"]["get"]["responses"]["401"]["content"]["application/json"][
        "schema"
    ] == {"$ref": "#/components/schemas/ErrorEnvelope"}
