"""DX-4: a route's documented 200 model (responses={200: {"model": ...}}) is what it returns: real
responses validate against it, and the models forbid keys they do not declare. CSV takes its
header from the same model, so an empty table still has its columns."""

from __future__ import annotations

import csv
import io

import pytest
from pydantic import ValidationError

from app.schemas import fundamentals as F
from tests.integration import test_earnings, test_shares_splits

CIK = "0000320193"


def _documented(client, path: str):
    op = client.app.openapi()["paths"][path]["get"]
    return op["responses"]["200"]["content"]["application/json"]["schema"]


@pytest.mark.parametrize("path, model", [
    ("/v1/companies/{cik}/earnings", "EarningsResponse"),
    ("/v1/companies/{cik}/shares", "SharesResponse"),
    ("/v1/companies/{cik}/splits", "SplitsResponse"),
])  # fmt: skip
def test_the_openapi_documents_the_model(client, path, model):
    assert _documented(client, path) == {"$ref": f"#/components/schemas/{model}"}


# PM 6 Dec: every route with a documented 200 model has at least one real response checked here;
# the walk below fails when a route has none
SAMPLES: dict[str, list[dict]] = {
    "/v1/companies/{cik}/earnings": [{}, {"period": "annual"}],
    "/v1/companies/{cik}/shares": [{}, {"as_of": "2020-12-31", "from": "2020-01-01"}],
    "/v1/companies/{cik}/splits": [{}, {"as_of": "2019-01-01"}],
}


def _documented_models(app) -> dict[str, type]:
    from app.api.csv_format import route_for

    out = {}
    for path, item in app.openapi()["paths"].items():
        if "get" not in item or not path.startswith("/v1/"):
            continue
        route = route_for(app, path.replace("{cik}", CIK))
        model = ((getattr(route, "responses", None) or {}).get(200) or {}).get("model")
        if model is not None:
            out[path] = model
    return out


def test_every_documented_route_has_a_real_sample(client):
    documented = _documented_models(client.app)
    assert documented, "no documented routes found"
    missing = sorted(set(documented) - set(SAMPLES))
    assert not missing, f"documented routes with no real-response sample: {missing}"


def test_real_responses_validate_against_their_models(client, auth, ingested_aapl, db):
    test_earnings._seed(db)
    test_shares_splits._seed(db)
    documented = _documented_models(client.app)
    for path, cases in SAMPLES.items():
        assert cases, path
        for params in cases:
            r = client.get(path.replace("{cik}", CIK), params=params, headers=auth)
            assert r.status_code == 200, (path, params, r.text)
            documented[path].model_validate(r.json())  # forbid: an undocumented key fails
    b = client.get("/v1/companies/320193/overview", params={"view": "compact"},
                   headers=auth).json()  # fmt: skip
    F.CompactOverviewResponse.model_validate(b)
    flat = set(b) - set(F.CompactOverviewResponse.model_fields)
    assert flat == {r["field"] for r in b["rows"]}  # the only extra keys are the flat values


def test_an_undocumented_key_is_caught():
    """The check itself: a key the model does not declare fails validation."""
    body = {"cik": CIK, "as_of": None, "data": [], "notes": [], "notes_detail": []}
    F.SplitsResponse.model_validate(body)
    with pytest.raises(ValidationError, match="surprise"):
        F.SplitsResponse.model_validate({**body, "surprise": 1})


def test_an_empty_table_still_has_its_columns(client, auth, ingested_aapl):
    """Before DX-4 an empty /splits CSV had no header row; its model gives the columns."""
    r = client.get(f"/v1/companies/{CIK}/splits", params={"as_of": "2019-01-01", "format": "csv"},
                   headers=auth)  # fmt: skip
    assert r.status_code == 200
    header = next(csv.reader(io.StringIO(r.text)))
    assert header[:4] == ["ratio", "numerator", "denominator", "kind"]
    assert "disclosed__source_url" in header
