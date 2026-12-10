"""NP SSR head: /nonprofits/org/?id= is served with a head rendered from stored identity (title,
description, canonical), under the ticket 12 rules: no filer text, no street address or postal
code, no figure, no "investment" wording."""

from __future__ import annotations

import re

import pytest

from app.db.models import Nonprofit
from tests.integration.test_nonprofits_api import BN, EIN, np_rows, settings  # noqa: F401

pytestmark = pytest.mark.usefixtures("np_rows")


def head(client, org_id):
    r = client.get("/nonprofits/org/", params={"id": org_id})
    return r, r.text.split("</head>")[0]


def meta(h, attr, name):
    m = re.search(rf'<meta {attr}="{name}" content="([^"]*)">', h)
    return m.group(1) if m else None


def test_us_organization_head(client):
    r, h = head(client, f"us:{EIN}")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    assert h.count("<title>") == 1
    assert "<title>EXAMPLE RED CROSS: US tax-exempt organization · Provenance</title>" in h
    assert f'<link rel="canonical" href="http://testserver/nonprofits/org/?id=us:{EIN}">' in h
    desc = meta(h, "name", "description")
    assert desc == ("EXAMPLE RED CROSS (WASHINGTON, DC), EIN 53-0196605. Listed in the IRS exempt "
                    "organizations file (release November 2026). Status and IRS filings, each "
                    "cited.")  # fmt: skip
    assert len(desc) <= 160
    assert meta(h, "property", "og:description") in (desc, None)
    assert 'content="noindex"' not in h
    assert "20006" not in h and "invest" not in h.lower() and "ld+json" not in h
    assert 'id="main"' in r.text  # the page itself, unchanged below its head


def test_canadian_charity_head(client):
    r, h = head(client, f"ca:{BN.lower()}")
    assert r.status_code == 200
    assert "<title>HOLY TRINITY PARISH: Canadian registered charity · Provenance</title>" in h
    assert f'href="http://testserver/nonprofits/org/?id=ca:{BN}"' in h
    desc = meta(h, "name", "description")
    assert desc == (
        f"HOLY TRINITY PARISH (TORONTO, ON), CRA BN {BN}, charitable organization. "
        "Identity and the figures filed each year (T3010), as filed with the CRA."
    )
    assert len(desc) <= 160 and 'content="noindex"' not in h


def test_unknown_or_malformed_ids_are_404_with_the_page(client):
    """A real 404, still the organization page (noindex, its generic head), whose script says
    no such organization and offers the search."""
    for org_id in ("us:000000000", "ca:000000000RR0001", "us:12345", "xx:530196605", ""):
        r, h = head(client, org_id)
        assert r.status_code == 404, org_id
        assert '<meta name="robots" content="noindex">' in h and "canonical" not in h
        assert "/nonprofits/org.js" in r.text
    assert client.get("/nonprofits/org/").status_code == 404


def test_names_are_escaped_and_never_read_as_templates(client, db):
    np = db.get(Nonprofit, f"us:{EIN}")
    np.legal_name = 'A "B" <script>alert(1)</script> \\1 & C'
    db.commit()
    r, h = head(client, f"us:{EIN}")
    assert r.status_code == 200 and "<script>alert" not in h
    assert "A &quot;B&quot; &lt;script&gt;alert(1)&lt;/script&gt; \\1 &amp; C" in h


def _og(h, prop):
    return re.findall(rf'<meta property="{prop}" content="([^"]*)">', h)


def test_og_title_and_description_are_served_with_or_without_the_template_tags(client):
    """The contract's og:title and og:description: added when the org template has none (its
    noindex generic head), rewritten when the template carries them (the shared shell tags)."""
    _, h = head(client, f"us:{EIN}")
    assert _og(h, "og:title") == ["EXAMPLE RED CROSS: US tax-exempt organization"]
    assert _og(h, "og:description") == [meta(h, "name", "description")]


def test_render_rewrites_template_og_tags_once_and_escapes_them():
    from app.services import seo

    page = (
        "<html><head><title>A nonprofit organization · Provenance</title>\n"
        '<meta name="description" content="generic">\n'
        '<meta property="og:type" content="website">\n'
        '<meta property="og:title" content="A nonprofit organization · Provenance">\n'
        '<meta property="og:description" content="generic">\n'
        '<meta name="robots" content="noindex">\n</head><body id="main"></body></html>'
    )
    head_ = {"noindex": False, "title": 'A "B" <C> \\1 · Provenance', "og_title": 'A "B" <C> \\1',
             "description": "D & E", "canonical": "https://x.test/nonprofits/org/?id=us:1",
             "jsonld": None}  # fmt: skip
    out = seo.render(page, head_).split("</head>")[0]
    assert _og(out, "og:title") == ["A &quot;B&quot; &lt;C&gt; \\1"]
    assert _og(out, "og:description") == ["D &amp; E"]
    assert _og(out, "og:type") == ["website"] and 'content="noindex"' not in out
    assert _og(out, "og:url") == ["https://x.test/nonprofits/org/?id=us:1"]
    assert "generic" not in out
