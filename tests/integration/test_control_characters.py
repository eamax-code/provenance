"""F-008 (QA, 22 Dec): a control character in a text parameter (a NUL reached PostgreSQL and
answered 500, with or without a key) is a 422 invalid_parameter naming the parameter; tab and
newline pass."""

from __future__ import annotations

import pytest


@pytest.mark.parametrize("url,param", [
    ("/v1/public/companies/search?q=%00", "q"),
    ("/v1/public/companies/search?q=app%01le", "q"),
    ("/v1/companies/search?q=a%1fb", "q"),
    ("/v1/public/companies/search?q=apple&x%00=1", "query"),
    ("/v1/companies/00003%0020193/overview", "path"),
])  # fmt: skip
def test_a_control_character_is_a_422_naming_the_parameter(client, url, param):
    r = client.get(url)
    assert r.status_code == 422, r.text
    err = r.json()["error"]
    assert (err["code"], err["param"]) == ("invalid_parameter", param)
    assert err["request_id"] == r.headers["X-Request-ID"]


def test_tab_and_newline_are_not_control_characters_here(client):
    r = client.get("/v1/public/companies/search?q=apple%09inc%0A")
    assert r.status_code != 422 or r.json()["error"].get("param") != "q", r.text
