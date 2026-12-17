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
