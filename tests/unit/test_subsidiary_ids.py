"""G-1e (PM, 15 Dec): a listed subsidiary's id is org:<parent cik>:s<12 hex>, from its name key.
sub_key is frozen: these real Exhibit 21 names pin its output and the ids that follow from it. A
change here is an id change for every client holding one, and needs the PM and a mapping."""

from __future__ import annotations

import pytest

from app.services.graph import _ID, sub_key, sub_sid

PINNED = [  # (name as listed, key, sid): drawn from stored rows, seed 20261267, 15 Dec 2026
    ("+* Wallover Enterprises", "wallover enterprises", "s81191b7fcd31"),
    ("PHR TRS I, LLC (51%)", "phr trs i llc", "s8b4c28a6f28d"),
    ("Shanghai Qini Data Science & Technology Co., Ltd.* 上海奇 旎数据科技有限公司",
     "shanghai qini data science technology co ltd", "sbf35749f36c8"),
    ("Apollo Chiron Credit Co-Investors (D), L.P.", "apollo chiron credit co investors d l p",
     "s00589fbd7edd"),
    ("Durango Automotive Wiring Systems, S. de R.L. de C.V. (Mexico) (49%)",
     "durango automotive wiring systems s de r l de c v mexico", "s84e99bae58af"),
    ("Bixing Network Technology (Shaoxing) Co., Ltd *笔行网络科技（绍兴）有限公司",
     "bixing network technology shaoxing co ltd", "s11ec02f3304c"),
    ("Lear (Suining) Automotive Electrical Co., Ltd. (China)",
     "lear suining automotive electrical co ltd china", "sc849e570aee1"),
    ("The Valspar (Singapore) Corporation Pte. Ltd.", "the valspar singapore corporation pte ltd",
     "s997a28e3805b"),
    ("Genesco (UK) Limited", "genesco uk limited", "s319d2f3ea9d4"),
    ("Honeywell (China) Co. Ltd.", "honeywell china co ltd", "s6124a4757828"),
    ("STMicroelectronics (MAROC) SAS, a associé unique",
     "stmicroelectronics maroc sas a associ unique", "sf86d42d60d96"),
    ("◦ Holiday CVS, L.L.C.", "holiday cvs l l c", "s8aef0676487a"),
    ("Adient Novo mesto, proizvodnja avtomobilskih sedežev, d.o.o.",
     "adient novo mesto proizvodnja avtomobilskih sede ev d o o", "sac3b9f12fc89"),
    ("Instituto de Ensino Superior do Piauí S.A.", "instituto de ensino superior do piau s a",
     "s5fe24ec0ddf9"),
    ("Huntsman (Poland) Sp.zo.o", "huntsman poland sp zo o", "s5ffdfcf72147"),
    ("Inertia Dynamics, LLC", "inertia dynamics llc", "s0cd825c4a47f"),
    ("MapQuest Services Holdings LLC", "mapquest services holdings llc", "s070b091dae20"),
]  # fmt: skip


@pytest.mark.parametrize("name,key,sid", PINNED)
def test_sub_key_and_subsidiary_ids_are_frozen(name, key, sid):
    assert sub_key(name) == key
    assert sub_sid(key) == sid


def test_one_subsidiary_one_id_whatever_its_trailing_notes():
    assert sub_sid(sub_key("PHR TRS I, LLC (51%)")) == sub_sid(sub_key("PHR TRS I, LLC"))
    assert sub_sid(sub_key("Genesco (UK) Limited")) != sub_sid(sub_key("Genesco Limited"))


def test_node_ids_take_the_name_id_not_a_position():
    assert _ID.match("org:0000320193:s81191b7fcd31").group("orgsid") == "s81191b7fcd31"
    for old in ("org:0000320193:1", "org:0000320193:s81191b7fcd3", "org:0000320193:S81191B7FCD31"):
        assert _ID.match(old) is None
    assert _ID.match("org:0001336528").group("orgsid") is None


def test_two_names_of_one_parent_sharing_an_id_refuse_to_build(monkeypatch):
    from types import SimpleNamespace

    from app.services import graph

    rows = [SimpleNamespace(id=i + 1, cik="0000320193", accession_number="0000320193-25-000001",
                            form_type="10-K", filing_date=None, exhibit="EX-21", position=i,
                            name=n, jurisdiction="Ireland", source_url="https://www.sec.gov/x")
            for i, n in enumerate(["Alpha Ltd", "Beta Ltd"])]  # fmt: skip
    db = SimpleNamespace(scalars=lambda _q: rows)
    assert len(graph.subsidiary_ids(db, "0000320193")) == 2
    monkeypatch.setattr(graph, "sub_sid", lambda _k: "s000000000000")
    with pytest.raises(ValueError, match="collision"):
        graph.subsidiary_ids(db, "0000320193")
