"""DX-4: a route's documented 200 model (responses={200: {"model": ...}}) is what it returns: real
responses validate against it, and the models forbid keys they do not declare. CSV takes its
header from the same model, so an empty table still has its columns."""

from __future__ import annotations

import csv
import io

import pytest
from pydantic import ValidationError

from app.schemas import fundamentals as F
from tests.integration import _documented_check as check
from tests.integration import test_earnings, test_shares_splits

CIK = "0000320193"


def test_every_documented_route_has_its_schema_in_the_openapi(client):
    paths = client.app.openapi()["paths"]
    documented = check.documented_routes(client.app)
    assert len(documented) >= 25
    for path in documented:
        schema = paths[path]["get"]["responses"]["200"]["content"]["application/json"]["schema"]
        assert "$ref" in schema or "anyOf" in schema, (path, schema)


# phase 1's own samples (the suite-wide check in conftest validates every other response, and
# test_zz_documented_coverage fails when a documented route was never validated)
SAMPLES: dict[str, list[dict]] = {
    "/v1/companies/{cik}/earnings": [{}, {"period": "annual"}],
    "/v1/companies/{cik}/shares": [{}, {"as_of": "2020-12-31", "from": "2020-01-01"}],
    "/v1/companies/{cik}/splits": [{}, {"as_of": "2019-01-01"}],
}


def test_real_responses_validate_against_their_models(client, auth, ingested_aapl, db):
    test_earnings._seed(db)
    test_shares_splits._seed(db)
    documented = check.documented_routes(client.app)
    for path, cases in SAMPLES.items():
        for params in cases:
            r = client.get(path.replace("{cik}", CIK), params=params, headers=auth)
            assert r.status_code == 200, (path, params, r.text)
            documented[path].model_validate(r.json())  # forbid: an undocumented key fails
    b = client.get("/v1/companies/320193/overview", params={"view": "compact"},
                   headers=auth).json()  # fmt: skip
    F.CompactOverviewResponse.model_validate(b)
    flat = set(b) - set(F.CompactOverviewResponse.model_fields)
    assert flat == {r["field"] for r in b["rows"]}  # the only extra keys are the flat values
    assert "/v1/companies/{cik}/overview" in check.VALIDATED  # the suite-wide check saw it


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
