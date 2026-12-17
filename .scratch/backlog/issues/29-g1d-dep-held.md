# 29. G-1d-dep (8-K departures ending roles in the graph): held after the out-of-sample census

**Status:** held (PM, 17 Dec 2026): census B failed 8/50 (limit 1), final under the rule fixed
before it was opened. `filed_ends.DEPARTURE_ENDS` stays False; the graph keeps the two-year rule.

**Parked code:** F1-F6 + the round-2 F5 fix and their tests, not in the tree. Frozen copies in
provenance-review/2026-12-10/g1d_dep/freeze2/ (SHA256SUMS):
    be493f8b5d0166a5d9b24f834fef7a23ea4dd710b7d2bcfcca02a48a8055bdbe  f1_f6_r2_tracked.diff
    234f5e131471166b2839029dff249d371e6f8d0e7c65e3f0e6e326a298af1d75  test_filed_ends.py
    fab496d505b41ef69f6c34ed9cce77bae4b0802d9feeeb704f83e14aca216b4b  filed_ends.py
f1_f6_r2_tracked.diff applies to app/services/filed_ends.py and tests/integration/test_departure_ends.py
at 473b847; test_filed_ends.py is a new file (tests/unit/). Records: g1d_dep/census_rules.md,
census_N.md, census_a_result.md, census_a2_result.md, census_b_result.md.

**What census B found (classes for the next attempt):**
- A. The person keeps a role: a resignation from one of two titles (Grbelja: Secretary only, still
  CFO), a move to another officer title the same day (McLeod: CEO -> "appointed as our Secretary"),
  continuing on a combined company's board ("became directors of the Company as of the Closing").
- B. A conditional date ("effective upon the Closing") resolved to a document's date (the asset
  purchase agreement's, 29 Jan 2024: Gregory, Leschly at 2seventy bio).
- C. "Effective immediately" taken as the period of report when the text dates the notice ("On
  August 20, 2026 ... effective immediately", shown 14 Aug: Kidron).
- D. An earlier stated end ("no longer affiliated ... effective December 9, 2022") and a same-title
  successor without "succeed" (Gainsborg); a judgement call.
- E. F5 reads "had served as a director" (past, an obituary) as continuing (Dallas).
- Notes: "at/as of the Effective Time" with no day in item 5.02 (Beatson, Madden, Willoughby): the
  day is the period of report or the filing-date fallback; the item alone does not state it.
- The independent checker v2.1 flagged none of the 8: a next census needs a checker with rules for
  A-E (written blind, per the independent-checker rule).

**Census B's extracted rows** (172 filings, 20 non-showcase companies) were exported to
g1d_dep/census_b_rows.jsonl and deleted from the local DB (PM: test output, not validated for serving).

**Next attempt:** new F-fixes from A-E, a new out-of-sample draw (new seed), one round.
When it passes, delete `leadership.apply_to_roles`.
