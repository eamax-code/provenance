# 22: G-1g-2: read a Form 25 part by part, with a fresh blind census (post-launch)

**What to build:** a part-level rule for matching a Form 25 to the 12(b) classes it ends. Each part of the description (the class it names) ends a class only on a symbol match, or when exactly one open class of the part's head-noun category agrees with it; a class still on the issuer's latest cover beats one already off it. Plus the mechanical fixes the census named: glued maturities ("due2027"), tracking-stock group names ("Series A Liberty Braves" is not Series A Formula One), splitting a trailing "Series" only onto a preferred or debt class.

**Why:** at launch a Form 25 ends a class only on a symbol or a one-class, one-candidate match (PM, 14 Dec, after the census failed 39 to 7; docs/contracts/graph.md). That made 0 wrong ends on the census but leaves 239 of 356 ends to the two-cover and 15-month rules, so those classes end late. The defect classes and the measurements are in provenance-review/2026-12-10/g1/g1g/census_report.md.

**Blocked by:** launch. The 226-row population is spent: the rule was defined after its diff.

**Status:** open (PM, 14 Dec 2026)

- [ ] The rule and its tests, each seen failing, with mutations
- [ ] A fresh population and seeds, recorded before the draw; ui (or another reader) reads it blind from the filings, the file's sha256 sent to the PM before the app runs
- [ ] Pass: wrong ≤ floor(N/30), and no new defect class; otherwise the launch fallback stays
- [ ] docs/contracts/graph.md: the matching bullet and its numbers
