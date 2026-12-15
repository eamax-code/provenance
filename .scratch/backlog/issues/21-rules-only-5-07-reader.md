# 21: Read item 5.07 in the live 8-K job, by rules (no model)

**What to build:** current8k stores the item 5.07 section of each new 8-K that carries it, the way it already stores 5.02 (`officer_changes.fetch_section`, the fetch-retry rule of `section_fetch`). `filed_ends` R3 then closes a not-standing director at the annual meeting a later 5.07 reports, in production, where the model is off. Rules only: the 5.07 is read by `meeting_votes`, never by the model.

**Why:** production launches with the model off (owner's cost call, PM 11 Dec), so no new 5.02s are extracted and nothing stores a 5.07. The 8-K ends R1-R3 cover only filings up to the data date (P3-final). A director already known not to stand (a 5.02 extracted before the data date) would still keep `director_of` past the meeting until the Section 16 box or the two-year rule closes it (PM, 14 Dec; docs/contracts/graph.md).

**Blocked by:** nothing. The owner decides on the model separately; this ticket does not need it.

**Status:** done (pv, 15 Dec 2026): app/jobs/current_8k.py; test in tests/integration/test_filed_ends.py

- [x] current8k: store item 5.07 sections for new 8-Ks with item 5.07 (one fetch per 8-K, the existing limiter; a missing object is a not-found, never a rate 403), only for an issuer with a director known not to stand within R3's 15 months (no read otherwise)
- [x] R3 reads them: a stored 5.02 "not standing" closes at the next annual 5.07, unless that 5.07 names the person (filed_ends, unchanged)
- [x] Test: a 5.02 from before the data date and a 5.07 read live end the director role at the meeting date (a special meeting's 5.07 ending nothing is R3's existing test)
- [x] docs/contracts/graph.md: the data-date line names which ends keep coming
