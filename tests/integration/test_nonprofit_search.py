"""NP-5: nonprofit name search ranks the obvious organization first (app/services/
nonprofit_search.py): exact, then every word starting a word, then contained; a revoked
organization one tier down; active first, then size, then name; accents folded."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

from app.db.models import Nonprofit, NonprofitFinancial, NonprofitReturn

URL = "/v1/nonprofits/search"


def _org(db, key, name, status="active", op=None, revenue=None, country=None):
    now = datetime.now(UTC)
    country = country or ("CA" if key.startswith("ca:") else "US")
    db.add(Nonprofit(np_key=key, country=country, legal_name=name, operating_name=op,
                     ein=key[3:] if country == "US" else None,
                     bn=key[3:] if country == "CA" else None,
                     bn9=key[3:12] if country == "CA" else None, status=status,
                     bmf_revenue_amt=Decimal(revenue) if revenue and country == "US" else None,
                     identity_rank=1, identity_citation="test", identity_file="test",
                     first_detected_at=now, processed_at=now))  # fmt: skip
    if revenue and country == "CA":
        rk = f"t3010:{key}:2024"
        db.add(NonprofitReturn(return_key=rk, np_key=key, country="CA", form_type="T3010",
                               period_end=date(2024, 12, 31), mapping_version="np-1.0.0",
                               citation="test", attribution="CRA", source_file="test",
                               first_detected_at=now, processed_at=now))  # fmt: skip
        db.add(NonprofitFinancial(observation_key=f"{rk}:4700", return_key=rk, np_key=key,
                                  concept="total_revenue", line_code="4700", value=revenue,
                                  unit="CAD", period_end=date(2024, 12, 31), derived=False,
                                  mapping_version="np-1.0.0", quality_status="ok",
                                  citation="test", source_file="test"))  # fmt: skip


def _seed(db):
    _org(db, "us:530196605", "AMERICAN NATIONAL RED CROSS", revenue=3_000_000_000)
    _org(db, "us:362276983", "AMERICAN RED CROSS", status="revoked")  # an old chapter
    _org(db, "us:111111111", "ALTON AND MILDRED CROSS SCHOLARSHIP FUND")  # "red" inside mildred
    _org(db, "us:222222222", "RED CROSS VOLUNTEERS OF SPRINGFIELD", revenue=10_000)
    _org(db, "ca:119219814RR0001",
         "THE CANADIAN RED CROSS SOCIETY / LA SOCIETE CANADIENNE DE LA CROIX-ROUGE",
         revenue=900_000_000)  # fmt: skip
    # a larger look-alike: only the bilingual split (an exact half) keeps the society first
    _org(db, "us:555555555", "CANADIAN RED CROSS SOCIETY FRIENDS FUND", revenue=2_000_000_000)
    _org(db, "ca:866422082RR0001", "CENTRAIDE/UNITED WAY PRESCOTT-RUSSELL", revenue=1_000)
    _org(db, "ca:118842517RR0001", "Centraide Du Grand Montréal", revenue=60_000_000)
    _org(db, "ca:107951618RR0298", "THE GOVERNING COUNCIL OF THE SALVATION ARMY",
         op="THE SALVATION ARMY - SPRINGFIELD CORPS", revenue=5_000_000)  # fmt: skip
    _org(db, "us:730579266", "SALVATION ARMY", revenue=100_000_000)
    _org(db, "us:333333333", "SMITH FAMILY FOUNDATION", revenue=500)
    _org(db, "us:444444444", "SMITH FAMILY FOUNDATION INC", revenue=9_000_000)
    db.commit()


def _ids(client, auth, q, **params):
    r = client.get(URL, params={"q": q, **params}, headers=auth)
    assert r.status_code == 200, r.text
    return [h["np_key"] for h in r.json()["data"]]


def test_the_obvious_organization_comes_first(settings, client, auth, db):
    _seed(db)
    red = _ids(client, auth, "red cross")
    # every word starting a word; the national society, the largest, first. A word of four
    # letters or fewer is matched at a word start only: "red" inside "mildred" is no match
    assert red[0] == "us:530196605" and "us:222222222" in red and "us:111111111" not in red
    assert _ids(client, auth, "mildred cross") == ["us:111111111"]
    # an exact name the IRS revoked comes after the active organization starting with the words
    american = _ids(client, auth, "american red cross")
    assert american[:2] == ["us:530196605", "us:362276983"]
    # each half of a spaced bilingual name is a full name; the French half matches, accents aside
    assert _ids(client, auth, "canadian red cross society")[0] == "ca:119219814RR0001"
    assert _ids(client, auth, "la société canadienne de la croix-rouge")[0] == (
        "ca:119219814RR0001")  # fmt: skip
    # an unspaced slash is one name: "CENTRAIDE/UNITED WAY ..." is not an exact "centraide";
    # the larger Centraide comes first, found without its accent
    assert _ids(client, auth, "centraide")[0] == "ca:118842517RR0001"
    assert _ids(client, auth, "centraide du grand montreal") == ["ca:118842517RR0001"]
    # " - " joins a name and a branch: the corps is not an exact "salvation army"
    assert _ids(client, auth, "salvation army")[0] == "us:730579266"
    # the same name twice: the larger first (legal forms such as Inc aside)
    assert _ids(client, auth, "smith family foundation")[:2] == ["us:444444444", "us:333333333"]


def test_filters_identifiers_and_no_match(settings, client, auth, db):
    _seed(db)
    assert _ids(client, auth, "red cross", country="CA") == ["ca:119219814RR0001"]
    assert _ids(client, auth, "red cross", status="revoked") == ["us:362276983"]
    assert _ids(client, auth, "530196605") == ["us:530196605"]
    assert _ids(client, auth, "119219814RR0001") == ["ca:119219814RR0001"]
    assert _ids(client, auth, "119219814") == ["ca:119219814RR0001"]
    assert _ids(client, auth, "zzzz nothing here") == []
    page = client.get(URL, params={"q": "red cross", "limit": 2}, headers=auth).json()
    assert len(page["data"]) == 2 and page["meta"]["has_more"] is True


def _seed_c(db):
    import json

    _org(db, "us:421516490", "BOYS & GIRLS CLUBS OF AMERICA", revenue=200_000_000)
    _org(db, "us:411935631", "THE RED LAKE NATION BOYS AND GIRLS CLUB OF AMERICA", revenue=5_000)
    _org(db, "us:131624100", "MUSEUM OF MODERN ART", revenue=400_000_000)
    _org(db, "us:136143744", "INTERNATIONAL COUNCIL OF THE MUSEUM OF MODERN ART", revenue=900_000)
    _org(db, "us:131644147", "PLANNED PARENTHOOD FEDERATION OF", revenue=300_000_000)
    _org(db, "us:043140903", "SOUTHBOROUGH FIREFIGHTERS ASSOCIATION OF")
    db.flush()
    db.query(Nonprofit).filter(Nonprofit.np_key == "us:043140903").update({"alt_names": json.dumps(
        [{"name": "SOUTHBOROUGH FIREFIGHTERS ASSOCIATION INC", "source": "irs_990n"}])})
    _org(db, "us:666666666", "FONDATION CHU SAINTE-JUSTINE", revenue=1_000)
    db.commit()


def test_optional_words_cut_names_and_the_looser_match(settings, client, auth, db):
    """NP-5c: "the", "of", "and" (= "&") and the like are optional; a query that runs past a
    name the master file cuts short finds it (labelled); with nothing else, a looser match drops
    other short words (labelled). The kinds are never mixed."""
    _seed_c(db)

    def search(q):
        return client.get(URL, params={"q": q}, headers=auth).json()

    bgca = search("the boys and girls club of america")  # "&" is "and"; "the" is optional
    assert bgca["match"] == "strict" and bgca["data"][0]["np_key"] == "us:421516490"
    moma = search("the museum of the modern art")
    assert moma["data"][0]["np_key"] == "us:131624100"  # exact, optional words aside
    ppfa = search("planned parenthood federation of america")  # "america" is past the cut
    assert ppfa["match"] == "cut_name" and ppfa["data"][0]["np_key"] == "us:131644147"
    assert any("cuts short" in n for n in ppfa["notes"])
    # a fuller name another IRS file gives is searched and shown as the source names it
    fire = search("southborough firefighters association inc")
    assert fire["match"] == "strict" and fire["data"][0]["np_key"] == "us:043140903"
    prof = client.get("/v1/nonprofits/043140903", headers=auth).json()
    assert prof["other_names"] == [{"name": "SOUTHBOROUGH FIREFIGHTERS ASSOCIATION INC",
                                    "source": "IRS Form 990-N (e-Postcard) data"}]  # fmt: skip
    # an extra short word that is not optional ("chu" is a word here; "xyz" is not in it)
    loose = search("fondation xyz chu sainte-justine")
    assert loose["match"] == "looser" and loose["data"][0]["np_key"] == "us:666666666"
    assert loose["notes"][0] == "Looser match: some words ignored."
    assert search("museum of modern art")["match"] == "strict"


def test_the_folded_name_is_stored_and_follows_every_name(db):
    """NP-5b: name_folded is the folded legal, operating and other names, kept by the database."""
    from app.services.nonprofit_search import fold

    _org(db, "us:111111111", "CENTRE D'ÉTUDES (MONTRÉAL), INC.", op="Études-Plus")
    db.commit()
    org = db.get(Nonprofit, "us:111111111")
    assert org.name_folded == "centre detudes  montreal   inc  etudes plus "
    assert " ".join(org.name_folded.split()) == fold("CENTRE D'ÉTUDES (MONTRÉAL), INC. Études-Plus")
    org.alt_names = '[{"name": "Centre d\'études de Montréal Foundation", "source": "irs_990n"}]'
    db.commit()
    db.refresh(org)
    assert "foundation" in org.name_folded  # an update of any name refolds it
