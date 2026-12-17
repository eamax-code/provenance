# G-1 Knowledge graph: neighbourhoods and paths, every edge cited

Status: **contract** (2026-12-10). Built only from tables the API already serves; no new
data is read for it. For the three.js page (G-2) and API callers.

**`as_of` is what the filings we hold showed by that date** (PM, 10 Dec). Every response (plain,
`as_of`, history) reads each edge from the filings filed on or before the date, by the rules in
the table below, never from a later filing. The page says it the same way: "Each connection as
its filings showed it on that date."

## Endpoints

- `GET /v1/graph/neighborhood`, keyed; the demo key is limited to the showcase companies and
  their first ring. Parameters:

  | param | values | default |
  |---|---|---|
  | `node` | a node id (below) | required |
  | `depth` | 1 or 2 | 1 |
  | `kinds` | node kinds, comma-separated | all |
  | `edge_kinds` | edge kinds, comma-separated | all |
  | `as_of` | YYYY-MM-DD | today |
  | `limit` | 1–300 nodes | 150 |


- `GET /v1/graph/path`: the shortest paths between two nodes, keyed. Parameters: `from`, `to`,
  `max_hops` (1–4, default 4), `edge_kinds`, `as_of`.
- `GET /v1/graph/nodes?q=&kinds=&limit=`: one typeahead across kinds, keyed. `q` (2–100
  characters) matches companies (name, ticker or CIK), people (reporting owners by name as
  filed, or CIK), funds (13F managers and N-PORT series by name or id) and nonprofits (name, EIN
  or BN). `limit` 1–25, default 10. Returns `{"data": [{id, kind, label, attrs}], "meta":
  {limit}}`. A person result is name, CIK and roles as filed (attrs.roles, e.g.
  `["Director at Apple Inc."]`), and nothing more.
- `GET /v1/public/graph/neighborhood`: keyless, depth 1 only, `limit` ≤ 100, the showcase
  companies only, cached. It takes `as_of` and `history`. `path` and `nodes` are keyed only.
- A node id that names nothing here is a 404 (`not_found`). A malformed id is a 422 whose error
  names the parameter (`error.param`).

## Node ids and fields

Ids are typed, `kind:key`:

| kind | id | label |
|---|---|---|
| `company` | `company:0000320193` (10-digit CIK) | the company's name |
| `person` | `person:0001214156` (a reporting owner's CIK) | the name as filed |
| `fund` | `fund:0001067983` (a 13F manager's CIK) or `fund:S000002277` (an N-PORT series) | the name as filed |
| `security` | `security:US0378331005` (ISIN); `security:0000320193:cls:AAPL` (a Section 12(b) class the company's 10-K and 10-Q covers list: issuer CIK and the class's symbol with separators stripped, or `t-` and its title when the covers give no symbol); or `security:0000320193:0001354457-26-001062` (a class only a Form 25 names: issuer CIK and the Form 25's accession number) | the class or instrument as filed (a cover class: its latest title; attrs `symbol`, `classes`) |
| `place` | `place:US-CA`, `place:CA-ON`, `place:GB` | the state, province or country |
| `nonprofit` | `nonprofit:us:530196605`, `nonprofit:ca:118961838RR0001` | the legal name |
| `org` | `org:0001336528` (an organization with an SEC CIK that is not a company here, such as a 13D/G filer) or `org:0000320193:s6cc07032fdcb` (a subsidiary in that parent's Exhibit 21 lists, when it matches no company: `s` and the first 12 hex digits of the SHA-256 of its name key, so one subsidiary has one id on every date and after every new list. The name key is the name in lower case, letters and digits only, without trailing notes such as an ownership share, a status or a footnote mark; a country, state or series in parentheses stays part of it. The key is fixed: a change to it changes ids) | the name as filed or listed |
| `venue` | `venue:XNYS`, `venue:XETA` (an ISO 10383 MIC, as the source gives it: a FIRDS segment MIC such as `XETA` is its own node) | the venue's name: as ISO 10383 names it for the nine US MICs the 12(b) covers name, else the venue registry's; attrs `mic`, `operating_mic` (when different), `country` |

```json
{"id": "company:0000320193", "kind": "company", "label": "Apple Inc.",
 "attrs": {"ticker": "AAPL", "sic_code": "3571"}, "edge_count": 41}
```

- `attrs` is small and comes from what the source endpoint already serves. A company has ticker
  and sic_code; a fund has `fund_kind` (`manager` or `series`); a security has isin or class; a
  nonprofit has country. There are no figures.
- `edge_count` is the number of this node's edges **in this response**. Nodes are ordered by it,
  and it is a count, not a score. There is no influence, centrality or importance score of any kind.
- A person node is name, CIK and roles as filed, and nothing else. No address, no place, no
  location edge, ever.

## Edges

```json
{"id": "e_officer_of:person:0001214156>company:0000320193",
 "kind": "officer_of", "source": "person:0001214156", "target": "company:0000320193",
 "since": "2011-08-24", "until": null, "last_seen": "2026-10-02",
 "attrs": {"title": "Chief Executive Officer"},
 "citation": {"form": "4", "filed_date": "2026-10-02", "accession_number": "0001140361-26-036731",
              "url": "https://www.sec.gov/Archives/edgar/data/320193/000114036126036731/0001140361-26-036731-index.html"},
 "derived": false}
```

| kind | source → target | from | in force on `as_of` when |
|---|---|---|---|
| `officer_of`, `director_of`, `ten_pct_owner_of` | person or company → company | Forms 3, 4 and 5 reporting-owner relationships | a filing on or before `as_of` shows it, and the role has not ended by `as_of`. A role ends at an end an 8-K states under G-1d part 2 (below: R1-R3, and a departure or retirement at an annual meeting; an 8-K departure or retirement with a stated day does not end a role in the graph at present, see "Departures and retirements"), at an original Form 4 or 5 (not an amendment) by the owner at the issuer, filed by `as_of`, that ticks "no longer subject to Section 16", unless a later filing by the owner at the issuer, also filed by `as_of`, shows the role again (G-1d: the box ends all three roles; Form 3 has no such box), or two years after the last filing showing it (shown through that day): insiders do not file when they leave. `last_seen` says when the role was last shown. A later filing without the box does not end it (filers tick these boxes inconsistently); `box_on_latest_filing` says whether the owner's latest Form 3/4/5 at the issuer filed by `as_of` ticks the role's box, and when it does not, `latest_filing` (form, filed date, accession, Archives URL) cites that filing. It is a flag on the latest filing, not a departure, and never ends or changes a span |
| `holds` | fund (13F manager) → company | 13F holdings matched to the issuer by CUSIP | one quarter for every manager: the latest quarter whose filing deadline has passed by `as_of` (45 days after the quarter ends, moved to the next business day when that is a weekend or US federal holiday: Rule 0-3(a)) (and that the loaded data reaches); the manager's holdings filings for that quarter made by `as_of`, after amendment precedence, list it (a 0 value as filed counts). A manager with no report for that quarter by `as_of` has no edge. attrs `quarter`, `shares` and `value_usd` as filed |
| `fund_holds` | fund (N-PORT series) → company | N-PORT holdings matched to the issuer | it is in the series' latest N-PORT report filed by `as_of`, when that report's `report_date` is within 400 days of `as_of` (an older report is no longer in force); attrs `report_date`, `balance` and `value_usd` as filed. From a series (`fund:S…`), its latest report holds, without the 400-day window |
| `subsidiary_of` | company or org → company | Exhibit 21 | it is listed in the parent's latest Exhibit 21 filed by `as_of`; attrs `jurisdiction` as listed |
| `activist_stake` | person, company or fund → company | Schedules 13D and 13G | per filer, its latest 13D/G for the issuer filed by `as_of` reports a stake at or above 5% (as `beneficial_owners.holders` groups them); the holder is as that schedule names it (its CIK and type), so a holder named as an adviser and later as an individual changes node; attrs `form`, `percent` as filed |
| `issues` | company → security | 10-K and 10-Q covers (their Section 12(b) classes, 2021 on), Form 25 (a removed class no cover lists), international listings (by LEI) | cover classes (G-1g, below): registered under Section 12(b) as the company's covers filed by `as_of` list it; `since` the first cover listing it, `until` a Form 25's effective date when one filed by `as_of` ends the class, or the day 15 months after the issuer's last periodic report when none followed by `as_of`, `last_seen` the last cover listing it; cited to that cover; attr `symbol`. Listings: admitted on or before `as_of` and not terminated by it. Form 25 classes no cover lists (rule 12d2-2): the Form 25 is the first filing we hold that names its class, so the class is shown from its filed date (`since`), never before it. Under (b) exchange removal, (c) issuer withdrawal, an issuer-filed Form 25 or no provision, the security still exists: in force from the filed date, `until` null. Under (a)(1)–(4) (the class called for redemption, redeemed or paid at maturity, substituted in a merger or conversion, or its rights extinguished) the class had ceased by the filing that first names it: no edge on any date (the Form 25 stays on the filings and securities pages) |
| `listed_on` | security → venue | 10-K and 10-Q covers (a cover class's exchange), international listings | cover classes: one edge per exchange the covers name, to `venue:<MIC>` (every exchange the covers tag is mapped; one the map did not know would point to `place:US`, its id ending `@` and the exchange as tagged), in force from the first cover naming that exchange; attrs `exchange` (as tagged), `mic`, `symbol`. Listings: to `venue:<MIC>` of the listing, admitted on or before `as_of` and not terminated by it; attrs `mic`, `symbol`. A delisting takes effect 10 days after the Form 25 is filed (12d2-2(d)(1)). A venue's own neighbourhood lists the international listings on it, newest admission first, then by ISIN, and under a cap the plain and history responses keep the same listings; a US venue lists none (its classes are read per company from the covers) |
| `located_in` | company → place | the business address on the company's filings | current address only, not point-in-time: `point_in_time: false` on the edge; shown once the company has a periodic filing (10-K, 10-Q, 20-F, 40-F, 8-K and amendments) filed by `as_of` |
| `operates_in` | venue → place (a country) | the ISO 10383 list (the MIC's country code; the venue registry's for FIRDS and TSX venues) | the country of the venue's competent authority as ISO 10383 gives it, not an address; no dates; a country's neighbourhood lists the venues that operate in it |
| `same_ein` | company ↔ nonprofit | the EIN on the company's filings and the IRS file | no dates; shown once the company has a periodic filing filed by `as_of`, as `located_in` |

- Every edge carries `since`, `until` and `last_seen` where known (null otherwise), `attrs`,
  `derived: false`, and a `citation` that is the filing's sec.gov/Archives index page. For
  `located_in` and `same_ein`, that's the company's latest filing carrying the address or EIN.
  The nonprofit side of `same_ein` also gives the IRS citation as text (`citation.other`).
  Never a data.sec.gov or other API URL.
- `executive_of` (executive pay) is not served. The pay tables name executives without a CIK, so
  they cannot be tied to a person node without guessing.
- One edge per (kind, source, target). Where several filings show it, the citation is the latest
  filed by `as_of`, `since` the earliest.

## History mode (G-1b)

`history=true` on `/v1/graph/neighborhood` (and on the public twin): every edge that was ever in
force around the node, each with its `spans`.
- Depth 1 only. It cannot be combined with `as_of`: either gives a 422 with `error.param`
  `history`.
- `since`, `until` and `last_seen` are null in this mode.

```json
"spans": [{"from": "2025-11-12", "to": "2026-05-12",
           "citation_from": {"form": "13F-HR", "filed_date": "2025-11-12", "accession_number": "...", "url": "https://www.sec.gov/Archives/..."},
           "citation_to": {"form": "13F-HR", "filed_date": "2026-05-12", "accession_number": "...", "url": "..."},
           "to_basis": "filing", "from_basis": "first_loaded"},
          {"from": "2026-08-14", "to": null, "citation_from": {...}, "citation_to": null, "to_basis": null,
           "from_basis": "filing"}]
```

- An edge is in force on date d when `from <= d` (or `from` is null) and (`to` is null or
  `d < to`).
- `from` is the date the edge comes into force: the date of the filing that first shows it,
  except for 13F holdings, where `from` = max(the quarter's 45-day deadline, the filed date)
  (a quarter is in force from its deadline; `citation_from` is still the filing), and for
  `located_in` and `same_ein`, where it is the company's first periodic filing held. A Form 25
  class starts at the Form 25's filed date (`first_loaded`). A cover class starts at the first
  cover listing it: `first_loaded` on the company's first cover held (2021 for most: the class
  may be older), else `filing`.
- `from_basis` (10 Dec) says what `from` rests on:
  - `"filing"`: a filing shows the start. Either an earlier filing we hold of the same kind did
    not show it (the same 13F manager's or N-PORT series' earlier report, an earlier Exhibit 21,
    an earlier Form 3/4/5 by the owner at the issuer), or the filing is the start itself (a
    Form 3, an original 13D/G filed on crossing 5%).
  - `"first_loaded"`: it is in the first filing we hold for it, so the true start may be
    earlier ("in force from at least this date"). A role span reopened after two years without
    a filing is `first_loaded` too: no filing shows a new start.
  - `null` when `from` is null.
- Every span has `from` before `to`, and the spans of one edge never overlap
  (`graph_history.span_problems`, a test and a gate scan). A role shown and dropped on the same
  day by two filings was never in force and has no span.
- `to` is null while the edge is in force. Otherwise it is the day the filings first showed
  the end: history replays what `as_of` showed (PM, 11 Dec), so a filed end never shows before
  the filing that states it. An 8-K filed after the end it reports (a 5.07 filed after the annual
  meeting) ends the span on its filing date, and between the stated date and the filing the role
  still shows in force. An end announced in advance ends the span on its effective date.
- `ended_on`: the end date the citing filing states (an effective date, or for G-1d's 5.07 rule
  the annual meeting's date) when it is earlier than `to`; null otherwise, and always null for
  rule ends and box ends (`no_longer_subject`, whose box states no date). A client can say "left
  <ended_on> (filed <to>)".

With the model off (production at launch, PM 14 Dec), no new item 5.02 is read, so R1, R2 and
new R3 cases cover 5.02 filings up to the data date; later roles end by the Section 16 box or the
two-year rule. R3 keeps closing what was known by then: for an issuer with a director known not to
stand (a 5.02 within the last 15 months), the live 8-K job stores each new item 5.07 by rules, no
model (ticket 21, 15 Dec), and the director role ends at the annual meeting it reports.

Section 12(b) classes from 10-K and 10-Q covers (G-1g, PM 13-14 Dec;
`app/services/cover_securities.py`). Since 2019 a 10-K or 10-Q cover tags each class registered
under Section 12(b) of the Exchange Act (`dei:Security12bTitle`, with the `TradingSymbol` and
`SecurityExchangeName` of the same class); they are read from the SEC's Financial Statement and
Notes data sets, 2021 on (originals only: an amendment restates part of a report), loaded with
`scripts/load_cover_securities.py`: the covers run to the latest data set loaded (the data date),
and later covers come with the next load, as for auditors and segments. A Form 25 filed after the
data date still ends a class once the daily connections job has read it (`form25.load`).
- Some covers tag a class's exchange apart from its title, on the listings axis
  (`dei:EntityListingsExchangeAxis`). Such an exchange goes to: the class whose own member the
  context also carries (P&G's common stock); else the one class when the cover lists one (Abbott);
  else, when the rest name a single exchange, every class still without one (a 12(b) class is
  listed on an exchange; P&G's notes, NYSE each). When they name two or more, none is given (Dow's
  notes). Measured 14 Dec: 239 of 116,699 covers gain exchanges; listings that started after
  their class although an earlier cover tagged an exchange fell from 49 to 28; a check of 20 of
  the 239 against the covers' own text found no exchange a cover does not list.
- `issues` here means registered under Section 12(b) as the covers list it. Its end means the
  class left the 12(b) cover, a Form 25 ended it, or the issuer stopped filing periodic reports.
  An end with `to_basis` `not_on_two_covers` or `fifteen_months_without_report` does not mean
  the security ceased to exist: a delisted class can still trade over the counter or be
  registered under Section 12(g).
- A class ends when two consecutive covers that list at least one 12(b) class both omit it:
  `to` is the second omitting cover's filed date, `to_basis` `"not_on_two_covers"`,
  `ended_on` null (an omission states no date), and each span carries `last_listed`, the filed
  date of the last cover that listed it. A cover with no 12(b) class ends nothing. One omitted
  cover, then listed again, is no end: measured 14 Dec, 2.28% of spans had a one-cover gap as
  tagged and 1.55% after normalising symbols, mostly a class left off one form type's cover;
  the two-cover rule removes them. The cost: a class that really leaves the cover without a
  Form 25 ends one cover late.
- A Form 25 (rule 12d2-2) matched to the class: under (a)(1)–(4) (the class ceased) it ends
  `issues` and `listed_on` on its effective date, filed + 10 days, `to_basis` `"filing"`; under
  (b), (c), an issuer's Form 25 or no provision (a delisting only) it ends only the `listed_on`
  run on the exchange it names (else the open one), and `issues` then ends by the two-cover rule
  when the class leaves the cover. Whichever end comes first holds. An exchange transfer shows
  one `issues` span and two `listed_on` runs.
- Matching a Form 25 to a class (PM, 14 Dec, after a census failed: on 226 risky Form 25s read
  blind from the filings, the earlier, finer matching disagreed on 39, ending a class that had
  not ended on 9). A Form 25 ends a class only when:
  - its description states a symbol the class has had (three characters or more), which ends
    every open class with that symbol; or
  - its description names one class (not a list: no semicolon, "&", list marker, or comma or
    "and" before another class word or rate) and exactly one open class agrees with it: of a
    category the description names (`form25.classify`; a cover title's category is its head
    noun, the last class word before the first comma, semicolon or parenthesis once a part's
    description is set aside: "Warrants for Common Stock" are warrants, "Class A ordinary
    shares included as part of the units" are common, a fund named anywhere is a fund), and
    whose rate, maturity year, full maturity date and series agree with the description when
    both state one ("8 3/4%" is 8.750%; "Due 22" is 2022; "Class C" and "Series C" are one
    designator). When the description's own head noun names a category, that class must be of
    it ("Common Share Purchase Rights" name rights, never the common stock); this check only
    removes an end.
  Otherwise it ends none: the class is left to the two-cover and 15-month rules, and the Form 25
  keeps its own `security:{cik}:{accession}` node as before. A cover filed the same day as a
  Form 25 is read first. Measured on the census (226 Form 25s, 356 class ends in the blind
  reading): this matching makes 117 of those ends and 0 that the reading does not; of the 239
  it leaves, 79 end by the 15-month rule, 62 by the two-cover rule and 27 by another filed end,
  6 were already closed, and 65 are open at the data date (22 classes the issuer's later covers
  still list, 43 awaiting the issuer's next covers). Across the Form 25s filed 2021 on by
  issuers with covers, 2,809 of 4,164 end a cover class.
- No periodic report for 15 months (PM, 14 Dec): when the issuer has filed no 10-K or 10-Q (or
  10-KT, 10-QT, an amendment of one, or a 20-F or 40-F) for 15 months after its last one filed
  by `as_of`, every open class and `listed_on` run ends on that day: `to` is the last report's
  filed date plus 15 months, `to_basis` `"fifteen_months_without_report"`, `citation_to` and
  `ended_on` null, `last_listed` kept. A delisted, liquidated or deregistered issuer files no
  more covers, and without this its classes would stay issued and listed for ever. The reports
  come from the issuer's EDGAR filing list as last fetched; the rule never fires past that fetch
  or past `as_of`, so it is causal. A Form 25 effective earlier ends the class first; a later
  cover starts the class again (`from_basis` `"filing"`). Measured 14 Dec: 2,482 such ends on
  2,477 classes of 1,305 issuers; a hand check of 10 drawn at random against the live EDGAR
  filing lists found all 10 right (no 10-K or 10-Q in the window, the right last report; after
  it the issuers filed a Form 15, a Form 25, merger filings or late-filing notices). The
  Financial Statement data sets cover every month 2021-01 to 2026-10, and no 15-month end has
  a cover from them inside its window.
- One class whatever the symbol's spelling (separators stripped: `CP/40` and `CP40`); a cover
  that tags only the title takes the symbol an earlier cover gave that title.
- Ticker changes (PM, 14 Dec): a class is renamed, not ended, only when on one cover exactly one
  open class of a title and category is missing and exactly one new symbol with the same title
  and category appears (Ball: `BLL` to `BALL`). It keeps one span and its first node id; the
  node's attrs give `symbol` (the latest) and `symbols`, each `{symbol, from, to}` by the covers
  that tagged it. A Form 25 reaches the class by any symbol it has had. Every other change is an
  end and a new class: two or more candidates on either side, or a title that changes with the
  symbol (Crane's `CR` to `CXT`).
- `listed_on`: one run per exchange the cover names for the class (Abbott lists ABT on NYSE and
  the Chicago exchange at once: two runs). A cover naming the class only on other exchanges ends
  a run on its filed date; a cover listing the class without an exchange is an omission of every
  run (the two-cover rule). A delisting Form 25 ends the run on the exchange it names; one naming
  no exchange ends the open run when there is one, and none when there are several.
  `listed_on` is keyed by MIC where known; the exchange name is as each cover tags it, so a
  renamed venue shows its names over time (Abbott's Chicago listing: `CHX`, then `NYSETX`, one
  edge to `venue:XCHI`). In a history response each `listed_on` span carries `exchange` (as tagged on
  that run's covers) and `symbol` (the class's symbol on them).
- A class's own history (the security at the centre, `history=true`) shows every span of the
  class, ended ones included, and every run of each listing, each span citing the cover it
  starts on (ui, 14 Dec: Abbott's span from 2021 had cited its 2026 cover; a scan of the 40
  showcase companies and their 123 classes found 181 such spans before the fix and 0 after).
  Class ids run to 86 characters held (88 at most: a class key is at most 64 characters); the
  graph endpoints accept node ids up to 100, and a test holds every id family's longest id
  within that.
- A symbol tagged on classes of different titles on one cover (Microsoft tags its common stock
  and every note "MSFT") names none of them; they are keyed by title. A title "None" or "N/A" is
  no class. A span that would end on or before the day it starts (two covers of one date) is
  not shown.
- What the covers cannot show, stated as such: a class a filer lists on its 10-K covers only
  shows one span a year (the 10-Q covers omit it twice); a class stays open after a company's
  last cover held until a Form 25 matched to it, two omitting covers or the 15-month rule ends
  it, so a Form 25 the matching leaves ends its class late (by the census, up to two covers or
  15 months late) and an issuer still filing reports without 12(b) covers keeps it open; a
  ticker change whose title also changes is an end and a new class (Ekso to CHRN; 67
  same-title starts left unmerged across 2021-2026). Form 25 descriptions are kept to 1,000
  characters, so a long list can lose its last classes (3 Form 25s).

Ends an 8-K states (G-1d part 2, PM 11 Dec; `app/services/filed_ends.py`), each `to_basis`
`filing` citing that 8-K, each person matched to the issuer's Form 3/4/5 owners by exact first and
last name (unmatched or ambiguous: no end):
- R1: an item 5.02 appointment that names the predecessor it succeeds (first and last name in the
  text) ends the predecessor's `officer_of` when their latest Form 3/4/5 holds the same title
  (chief executive, chief financial, chair, or the same words) and the text gives them no
  continuing role; on their own stated date if the text gives one, else the successor's
  effective date.
- R2: an item 5.02 role change to a role that is not an officer's (non-executive chair, director,
  advisor, senior advisor, consultant; never executive chair or vice chair) ends `officer_of` on
  its effective date. Anything unclear ends nothing.
- R3: a director who will not stand for re-election leaves `director_of` at the annual meeting the
  issuer's next item 5.07 reports (filed within 15 months; a special meeting's does not count; in
  the year the 5.02 names, if it names one), unless that 5.07 names them. The span cites the 5.07.
  A departure or retirement whose stated time is an annual meeting with no day ("will not stand
  for re-election at the 2024 Annual General Meeting ... to be held in March 2024") is read the
  same way: the roles it covers end at that meeting, not on the 5.02's filing date; the director
  role does not end when the 5.07 names the person.
- Departures and retirements with a stated day: **off in the graph** (PM, 11 Dec). The final
  census of their ends at the showcase found 6 wrong of 91 (limit 3), so until ticket G-1d-dep
  lands the graph ends those roles by the two-year rule or a Section 16 box; the company page's
  leadership section keeps its own reading. The rules below are built and tested, not applied.
  Departures and retirements (8-K item 5.02; census 1, PM 11 Dec): an event ends only the roles
  it names (board wording `director_of`, officer wording `officer_of`, both when both or neither);
  per person and role the latest dated event decides, so a later event about the other role, or an
  undated reference back to a dated announcement, never moves it. The officer role ends at a named
  successor's start when the 8-K ties it to one ("effective upon the appointment of her successor",
  or a successor appointed to the same job: the CEO/CFO/CAO/GC/chair patterns, the same words, or
  EVP/SVP titles with the same functional part) and that start is earlier; when unsure, the later
  stated date. Nothing ends while the text keeps the person in an officer title ("will continue to
  serve as a Senior Vice President", "will assume the role of Executive Vice President, Senior
  Advisor"), or at a future point with no day ("following ...", "late 2026", "March 2026").
- "Effective immediately": the stated date is the 8-K's period of report (its Date of Report, the
  earliest event), a date the filing states; `to` is still the filing date, `ended_on` that date
  when earlier. Without a period of report there is no `ended_on`.
- An end is in force from the later of its stated date and its filing's date (`ended_on` keeps the
  stated date when earlier). A later filing showing the role reopens it. The earliest end wins.
- These ends exist where the issuer's 8-Ks have been read: at launch, the showcase companies'.

`to_basis` says how a span ended:

| to_basis | means | citation_to |
|---|---|---|
| `filing` | a filing shows the end: an 8-K item 5.02 departure, the next 13F or N-PORT report without the position, the next Exhibit 21 without the name, a 13D/G below 5% | that filing |
| `no_longer_subject` | an insider role (officer, director or 10% owner) ended by an original Form 4 or 5 of its owner at the issuer that ticks "no longer subject to Section 16" (G-1d, 11 Dec; Form 3 has no such box, and none of the 78,827 Form 3 rows in the data sets carries one). The box ends every role the owner held there. `to` is that filing's date: the box says the status had ended by then, not when, so a client says "ended by <date>". A box on an amendment (4/A, 5/A) ends nothing: an amendment restates an earlier filing, and its box ticks are contradicted within a year 37.5% of the time (123 of 328), against 4.15% on originals. About 1 in 20 box ends is followed within a year by a filing from the same person showing the role again; that filing reopens the role as a new span (officer 5.35%, director 2.92%, 10% owner 4.82%; originals, the 20 quarterly insider data sets 2021q4–2026q3) | that filing |
| `two_years_without_filing` | an insider role with no departure on file; it is shown through the day two years after its last filing, and `to` is the day after | null |
| `not_on_two_covers` | a 12(b) class two consecutive 10-K or 10-Q covers omit; `to` is the second omitting cover's filed date | that cover |
| `fifteen_months_without_report` | a rule end: the 12(b) class's issuer filed no periodic report for 15 months after its last one; `to` is that report's filed date plus 15 months | null |
| `not_reported` | a rule end, not a filed one: the 13F manager filed no holdings report for the quarter in force by its 45-day deadline (`to` is the deadline; a late report restarts the edge on its filed date), or the N-PORT series' latest report left the 400-day window (`to` is `report_date` plus 401 days). A client shows it as a gap, not an exit | null |

- 13F and N-PORT: consecutive periods merge into one span, and a gap opens a new one. For an
  insider role, two years without a filing opens a new span.
- 13F and N-PORT history replays what `as_of` shows (10 Dec). 13F: on each date, the quarter in
  force is the latest whose deadline has passed (one quarter for every manager, as the plain
  response), with that quarter's filings made by then; a later filing for it counts on its own
  date until the next quarter's deadline. N-PORT: each series' latest report period filed by
  then, within the 400-day window. Every filing for a period counts in filing order (the
  original, then each amendment with the holdings it puts in force), so a span cites the
  original that first shows a position, even when a restatement follows.
  The filings of one date are netted: an original filed without a position and its restatement
  with it on the same day neither end nor restart the span. A late filing for an older period (a 13F-HR/A, or an
  amended N-PORT) never reopens or closes a span, whatever its type. That includes a "new
  holdings" 13F-HR/A filed late for an old quarter: it never changes that quarter's span. The
  history is point-in-time, not the amended picture of each quarter.
- Exhibit 21 names are matched across lists without trailing notes: ownership percentages,
  status (dormant, inactive, dissolved, in liquidation, in receivership, non-operating,
  superseded), (in)direct or wholly owned, "(NOTE: …)", "(From <date>)", "(continued)", and
  footnote marks such as (1), (a), [a], *, #. So "SUBSIDIARY LLC (indirect)" is the same
  subsidiary. A qualifier in parentheses is part of the name: "Honeywell Limited (Hong Kong)",
  "BOC Limited (Australia)" and "TPG Pace Sponsor (Series W)" are each their own subsidiary
  (gate seed 20261258).
- Exhibit 21 lists are read from each filer's exhibit as it is formatted, so a row can lack a
  jurisdiction or be misread; each list links its exhibit. On a random sample of 30 stored lists
  (1,854 rows, seed 20261286, 17 Dec 2026), 3.0% of rows were misread after the read-time
  handling below, most of them in a few lists (one list's trade names are the most). At read
  time, in this response, its history and the subsidiaries and corporate-tree responses:
  - rows that are not subsidiaries are left out: trade names under a "Doing Business As" heading,
    a place alone, legal-form words alone ("Inc.", "LLC"), a jurisdiction phrase as the whole name
    ("a Texas corporation", "Incorporated in the State of Delaware") and a date alone, each only
    when the row's jurisdiction is empty or a place;
  - a row stored with a place as its name and a subsidiary's name as its jurisdiction (the
    exhibit's columns read swapped) is shown the right way round, and the org node's `attrs`,
    the `subsidiary_of` edge's `attrs` (and the subsidiaries and corporate-tree rows) carry
    `read_corrected: "column_order"`.
  Stored rows are unchanged; the id of a corrected subsidiary follows from its shown name.
- `located_in` and `same_ein` carry one open span from the company's first periodic filing held
  (`from_basis` `first_loaded`; `point_in_time: false`). An international listing's span runs
  from its admission to its termination, as the plain response.
- `coverage` gives, per edge kind, where history starts (`{"holds": {"from": "2025-09-30",
  "from_filed": "2025-11-07"}, ...}`). Before it nothing is loaded, which is not the same as
  absent:
  - 13F: `from` is the first quarter loaded for at least half the busiest quarter's managers (a
    period end). `from_filed` is the first filing date loaded for that quarter; nothing is in
    force before it (a span starts at max(deadline, filed date)). Quarters loaded before
    `from` (for fewer managers) are replayed too, as the plain response reads them.
  - N-PORT: the same rule, by series and report quarter, with `from_filed`.
  - insiders and Exhibit 21: their first filing held for that company;
  - `activist_stake`: the first 13D/G held for that company;
  - `issues`: the first 10-K or 10-Q cover, or Form 25, held for that company.
- Plain and history agree (10 Dec): on any date, the history's edges in force equal the plain
  (`as_of`) response's edges, when no cap binds. Every rule above is read the same way by both:
  the 13F quarter, the N-PORT window, a role's two years and departures, stakes per
  filer, subsidiary numbering, the first periodic filing. A test checks every span boundary,
  and a scan over 300 centres at three dates (provenance-review/2026-12-10/g1/).
- Under the cap (11 Dec), history keeps first every edge of the small kinds (`officer_of`,
  `director_of`, `ten_pct_owner_of`, `activist_stake`, `issues`, `listed_on`, `located_in`,
  `same_ein`), by most recent span if they alone exceed the cap. Then come the holders (`holds`,
  `fund_holds`) and subsidiaries (`subsidiary_of`) the plain response keeps today, largest first.
  The other edges of those kinds share what is left, by their kind's order. The cap reaches
  holders (13F, N-PORT) and large subsidiary lists before anything else. So a history response
  may leave out the smallest holders the plain response shows today. When `truncated` is true,
  draw the graph at any date, today included, from the `as_of` response, and use history for
  the spans.
  - `kept_by` names each capped kind.
  - `complete_from` gives, for each capped kind, the date from which history holds every edge of
    that kind in force. It is null when the kind may miss edges at any date, today included: an
    edge left out is in force today, or the largest-holders pre-cut dropped edges before their
    spans were read.
  - On a date, plain and history agree for every kind not in `kept_by`, and for a capped kind
    from its `complete_from` on. Before that date the `as_of` response shows what the cap left
    out. A test checks this on every span boundary, and a scan over 300 centres at three dates
    (seed 20261263, provenance-review/2026-12-10/g1/cap_scan_rule.md).
- Caps: the node cap applies to the union. Holdings are kept by the largest value as filed in
  any span, and stakes by the largest percent (`kept_by`).
- Measured: cold p95 139 ms on 29 random centres; about 450–650 ms for the largest
  companies (target 600 ms).
- Gate: 30 random spans checked at both ends, 1 wrong (fixed); see
  provenance-review/2026-12-10/g1/.

## Response

```json
{"center": "company:0000320193", "depth": 1, "as_of": "2026-12-10",
 "nodes": [ ... ], "edges": [ ... ],
 "truncated": true,
 "counts": {"nodes_by_kind": {"person": 18, "fund": 120, "company": 3},
            "edges_by_kind": {"officer_of": 9, "holds": 120},
            "omitted_nodes_by_kind": {"fund": 2410}},
 "ordering": "nodes by edge_count in this response, then label; a count, not a score",
 "notes": ["Each edge is cited to its filing ...", "..."]}
```

- `truncated` is true when the cap cut nodes. `omitted_nodes_by_kind` counts what was left out.
- What a cap keeps, in order:
  1. the centre, and every edge kind it has, with each kind getting a share of the cap;
  2. within a kind, where filings give a figure, the largest positions as filed (`holds` and
     `fund_holds` by `value_usd`, `activist_stake` by `percent`), and otherwise the most recent
     filing;
  3. at depth 2, the first ring gets half the cap. Its people, companies and organisations are
     expanded first, then securities and funds, at most 25 of them, by edge count. The second
     ring follows roles, stakes, subsidiaries, securities and EIN links. 13F and N-PORT holdings
     and addresses are followed from the centre only: a fund's portfolio, or a company's
     thousands of holders, would fill the cap with one kind.
- `kept_by` names the rule for each truncated kind, e.g. `{"holds": "value_usd as filed"}`. Each
  is an order by a filed figure or a date, never a computed score.
- path response:
  `{"from", "to", "as_of", "max_hops", "found": bool, "complete": bool, "searched_hops": int, "paths": [{"nodes":
  [...], "edges": [...]}]}`. `complete: false` means the search stopped at its budget (40 node expansions, or 2
  seconds) before it could rule a path out; `searched_hops` says how many hops it had ruled in
  or out by then. Each node's neighbours are capped at 40 in the
  order above, and places are not walked through, since a state joins thousands of companies by
  address alone.
  `paths[].nodes` are node objects (`{id, kind, label, attrs}`) in hop order, and
  `paths[].edges` are edge objects, citation included.
  These are the shortest paths, at most 5, each hop an edge with its citation. With
  `found: false` and `paths: []` when there is none within `max_hops`, never a guessed link.

## Limits and rules

- depth ≤ 2, ≤ 300 nodes. Measured on the dev database, cold (cache cleared before each call),
  29 random centres (provenance-review/2026-12-10/g1/):
  - depth 1: p95 85 ms;
  - depth 2: p95 214 ms; the second ring's rows are read in one query per kind;
  - warm: about 1 ms.
- A node's expansion is kept for 10 minutes per (node, date, cap). With GRAPH_PREWARM_SHOWCASE
  set, the showcase companies are expanded when the server starts.
- path: at most 40 node expansions and 2 seconds.
  - `found: true` with `complete: false`: the path given is real and as short as any found, but
    others of the same length may exist.
  - `found: false` with `complete: false`: no path was ruled out beyond `searched_hops`.
- `as_of` is point-in-time by the rules in the table. With no `as_of`, today. Every response
  (plain, `as_of`, the history's spans) uses one rule: an edge is in force on date d when its
  start is on or before d (or unknown) and it has not ended by d (`until` after d, or none);
  an edge that has ended is not returned. No response reads a filing made after its date.
- `listed_on` points to the venue (`venue:XPAR`, `venue:XNYS`); its country is one hop on,
  by `operates_in` (`place:FR`, `place:US`), and in the venue's `attrs.country`. Until
  17 Dec 2026 (G-1f) `listed_on` pointed to the country.
- No sums, rankings or scores across nodes. Figures only as their source endpoint serves them, on
  the edge.
- Gate: 30 random edges hand-checked against their filing, at most 1 wrong; 10 random path
  results checked hop by hop (record in provenance-review/).
