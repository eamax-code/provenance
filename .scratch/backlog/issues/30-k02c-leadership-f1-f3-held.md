# 30. K-02c F1-F3 (leadership from remarks, latest titles, 8-K appointments): held after census A

**Status:** held (PM, 18 Dec 2026): census A failed 1/5 (limit 0) under the one-round rule. Census B
(30 of 563 changed slots) was read as a diagnostic for the next design. K-02c step 1 (unit-qualified
titles, fe79ead) landed earlier by a PM exception and is not affected.

**Parked code:** provenance-review/2026-12-10/k02c/f13/freeze/ (SHA256SUMS):
    f7f75049c4edb0c3799a2df304285c7193dacb507b3995fcd7a30f7317fca417  f13_tracked.diff
    7ccf7a2eb612cad82c833c07e5b5ad56cff515e5d1d25c8dd1079d019d4a63d0  test_leadership_f13.py
    29c2e62534b34fc270e280f10cda5ec1ad15699ca5195309c3cff40f8350d0ef  leadership.py
    aafe37e4c0ad2c9f24050441535633dc3532cefa7e867aee7b372d532eed1472  insiders.py
f13_tracked.diff covers leadership.py, insiders.py (keeps_text), scripts/load_insider_filing_text.py
(the --replace-all refusal), the unit tests and docs/contracts/leadership.md; test_leadership_f13.py
is new. Records: k02c/f13/gate_rules.md, census_N.md, census_result.md.

**Kept stored data (PM):** insider_filing_text +22,156 rows: the verbatim texts of every Form 3/4/5
whose officer title is "See Remarks" (data sets + 450 ownership-XML reads). No served surface renders
them today (affiliates() reads texts only for filings with an entity owner).

**What the censuses showed (A 5, B 30):**
- Filling and changing were right: F1 remarks and F3 8-K appointments, A 4/4, B 19/19.
- All 9 wrong slots came from emptying:
  - E1, a chair left out of a later title read as the chair left (B 5): GT Biopharma, TriCo, Circle8,
    Blue Star, iCoreConnect. The same form shape as HubSpot (chair truly left): F2 cannot tell them apart.
  - E2, an abbreviated or shortened title the patterns do not read (A 1, B 2): Getty "Senior Vice
    President", SI-BONE "Chief Op & Financial Officer", Carrier "EVP, Chief Finance/Strat Ofcr".
  - E3, remarks boilerplate after the title (B 1): CNH "Director and Chief Executive Officer See Exhibit
    24 - Power of Attorney".
- Display noise: remarks titles carrying "Power of Attorney", "Title:", "Officer Title:".
- Not fixed by F1 alone: Berkshire CEO (Buffett's newest titled filing postdates Abel's "See Remarks"
  Form 4; Buffett's later forms are director-only with no title).

**Next attempt:** F1 with remarks boilerplate cut; F3 as is; no F2 for the chair; for CEO/CFO a drop
only when the later title names another top role; a separate signal for Berkshire's shape (the
person's later forms no longer mark them an officer). A new draw, one round.

**Also open:** load_insider_filing_text.py deletes every row before loading; a quarter's filings that
arrive only through the data set (never read live) get no texts unless that script runs.

## Attempt 2 (F1' + F3 + F4, no F2; 18 Dec): held: census A 0/5 PASS, census B 2/30 FAIL (limit 1)
Parked: provenance-review/2026-12-10/k02c/a2/freeze/ (SHA256SUMS):
    4bf836dd09106a9e26e2cc3a171bb02d0c90866fd7fc4089362f3ce1d6633ee5  a2_tracked.diff
    10ba1f363c2d74739eab53ad8033b7ece6900d988d0917ccbbfdfec6f59f3c5e  leadership.py
    3c024221485e517d2383d92ca626ca57f2a2130853a8cf5667e5c7996e3915b6  test_leadership_a2.py
plus a2/park_extra.diff (contract text and unit tests). Records: a2/gate_rules.md, census_N.md,
census_a_result.md, census_result.md.
- Filling was right 33 of 35 read (A 5/5: Caterpillar chair, ACI chair, Berkshire CEO Abel via F4,
  Berkshire CFO, Baidu chair; B 28/30). F4 never emptied a slot (0 of 386).
- W1, Freedom Holding: "Chairman of the Board of Freedom Finance Global PLC" (a subsidiary) passes
  step 1's unit rule, which takes "of the board" as company-level whatever follows. A fix to
  names_role, independent of F1': after "of the board", "of <an entity not the issuer>" is a unit.
- W2, Antero: Rady's 2025 remarks title "Chairman of the Board, CEO & President"; he is Chairman
  Emeritus, Hardesty the chair (no chair title on Hardesty's forms). Only the departure path or a
  successor's title can end it (ticket 29).
- Display noise: "Exhibit List:", "*Ms", a remarks sentence as the title.

## Attempt 3 (final pre-launch; W1 + F1' for CEO/CFO + F3 + F4; 18 Dec): census A 0/4 PASS, census B 2/30 FAIL
K-02c stops at step 1 (fe79ead) and its exception until after launch (PM). Parked: k02c/a3/freeze/
(SHA256SUMS) and a3/park_extra.diff. Records: a3/gate_rules.md, census_N.md, census_a_result.md,
census_result.md.
- Census A, all right: Caterpillar chair Creed (F3), ACI chair Sanchez (F3), Berkshire CEO Abel (F4),
  Berkshire CFO Chang (remarks).
- Census B wrong, both departed CFOs whose old "See Remarks" titles F1' made readable: Pacific Oak
  (Ragsdale, contract ended 11 Aug 2026) and New Mountain Private Credit Fund (Corbett, resigned 19 Mar
  2026; interim CFO Holson). VistaOne unconfirmed.
- After launch: the remarks reading needs the departure path (ticket 29) or a recency bound before it
  can fill a slot; W1 (a subsidiary's board) is independent and could land alone with its own census.
