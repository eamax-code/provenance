# NP-4 Nonprofits: US exempt organizations (IRS) and Canadian registered charities (CRA)

Phase 1 (identity, status and Canadian financials). Figures are as each organization reported
them; nothing is added across organizations or years. Citations are text (the source and its
release month); a per-organization link appears only once it has been hand-checked
(`citation.url` is `null` and `hand_checked: false` until then). No bulk-file or API URL ever
appears in a response. All endpoints take an API key or the demo key (lists capped at 10 rows).

**On since the data loaded (7 Dec).** `NONPROFITS_ENABLED` defaults to true; switched off,
these routes are not mounted (404, and left out of the OpenAPI and MCP; `llms.txt` is generated
for the default configuration and still lists them). Loaded on
7 Dec after their gates: IRS Publication 78, the IRS EO BMF and the CRA List of charities (gate
records in provenance-review/2026-12-06/np/, write reports in provenance-review/2026-12-07/np/).

**Not loaded yet: the IRS revocation list and the Form 990-N (e-Postcard) data** (their
hand-checks come first). Until they are, status comes only from what is loaded: a US
organization is "Listed in the IRS exempt organizations file (release <month>)", and
`pub78.text` is "Listed in Publication 78: eligible to receive tax-deductible gifts" where it
is. Nothing says or implies "never revoked" or "in good standing". US responses carry the note
"Revocation history and Form 990-N (e-Postcard) filings are not loaded yet.", and a search that
finds nothing adds that 990-N-only filers are not loaded yet. Each note goes by itself once its
source is loaded (from `nonprofit_source_files`).

## Search ranking (NP-5, 7 Dec)

A name in `GET /v1/nonprofits/search?q=` is ranked so that the obvious organization comes first.
EINs and BNs are looked up as before.

- **What matches:** every word of the query must be in the name. The name is the legal name together with the operating name, with accents folded, punctuation read as spaces and apostrophes dropped; "Montreal" finds "Montréal". A word of four letters or fewer must start a word ("red" is not found inside "mildred").
- **Tiers, in order:**
  1. The whole query is the name. A leading "the" and legal forms such as Inc, Corp and Org are set aside. Each half of a spaced bilingual name ("English / French") counts, and so does the operating name.
  2. Every query word starts a word of the name.
  3. Every query word is contained in the name.
- **Revoked organizations** drop one tier, so an exact name the IRS revoked comes after active organizations whose names start with the words.
- **Within a tier:** active first (a Canadian charity counts as active), then not in the current IRS file, then revoked. Then size: the IRS master file revenue or income, or the latest CRA total revenue, as filed, with currencies not converted. Then the name.
- **Golden set:** 46 queries (scripts/data/nonprofit_search_golden.json); `scripts/eval_nonprofit_search_golden.py` reruns it.
  - Result: 44 of 44 scored right at top-1 and top-3.
  - p95 was about 108 ms against a 100 ms target (NP-5); with the stored folded name (NP-5b) it is 53 ms over the golden and three held-out sets (106 queries), with every top-3 and match unchanged (record: provenance-review/2026-12-08/np5b_check.txt).
  - 2 queries are data gaps (former names, the "SickKids" alias).
  - Record: provenance-review/2026-12-07/np5_golden.txt.
- **Index:** ix_nonprofits_name_folded_trgm, a pg_trgm index on `name_folded`, the folded legal, operating and other names stored as a generated column (NP-5b, migration d4f6b8c0e2a5; it replaced the expression index of a1c3e5f7b9d2).
- **Held-out check:** 20 queries were recorded before any run and scored once. As recorded, 17 of 17 were right at top-1 (record: provenance-review/2026-12-07/np5_heldout.txt).
## Search: optional words, cut names, looser matches (NP-5c, 7 Dec)

- **Optional words:** "the", "of", "and" (and "&", the same word), "de", "du", "la", "le", "des", "et", "a", "an" and "for" need not be in a name to match. They still count: an exact name with them set aside is tier 0, and a name that has more of them wins only a tie after size. "the boys and girls club of america" finds BOYS & GIRLS CLUBS OF AMERICA first.
- **Cut names:** the IRS master file cuts names at 70 characters, or at the end of its first name line, so a name ends in a word such as "OF" ("PLANNED PARENTHOOD FEDERATION OF").
  - **Fuller names from the data:** where the 990-N or Pub 78 of the same EIN gives a fuller name, it is stored as `alt_names`, searched, and listed on the profile as `other_names` [{name, source}], exactly as the source names it. That's 40 organizations (scripts/np_alt_names.py, rerun after IRS loads).
  - Gate: 30 checked against the source lines, 29 ok and 1 doubtful (record provenance-review/2026-12-07/np/alt_names_gate.txt).
  - **Matching past the cut:** only when the strict search finds nothing, a query whose start (two words or more) matches a cut name finds that name. The response then says `match: "cut_name"` with the note "Matched on the start of a name the IRS master file cuts short: its words past the cut are not in the file."
- **Looser match:** only when both find nothing, other short words (three letters or fewer) are dropped. The response says `match: "looser"` with the note "Looser match: some words ignored."
- The kinds of match are never mixed in one response.
- **Held-out checks:** each set was recorded before its code and scored once.
  - Set 2 (before the optional words): 15/18 judged as the organization a person means, which led to the rule.
  - Set 3: 18/18 judged by hand at top-1 and top-3, 14/18 by exact name equality (the four others are the right organizations under bilingual or longer legal names). 2 were absent.
  - The 44-query golden set is still 44/44.
  - Records: np5c_heldout.txt and np5c_heldout3.txt in provenance-review/2026-12-07.

## Endpoints

| Endpoint | What |
|---|---|
| `GET /v1/nonprofits/search` | Both countries |
| `GET /v1/nonprofits/{ein}` | A US exempt organization (EIN, `12-3456789` or 9 digits) |
| `GET /v1/charities/ca/{bn}` | A Canadian registered charity (BN, e.g. `118961838RR0001`) |
| `GET /v1/charities/ca/{bn}/financials?years=` | Its T3010 figures by fiscal period end |
| `GET /v1/charities/ca/{bn}/status` | Its registration status (see below) |
| `GET /v1/nonprofit-revocations?since=&region=` | US automatic revocations, newest posted first |

## Search (ui question 10)

Parameters: `q` (a name, contained anywhere, any case; an EIN with or without the hyphen; a BN as
9 digits or the full 15), `country` (`US` or `CA`), `region` (state or province code), `status`
(US only: `active`, `revoked`, `unknown`), `designation` (CRA `A`, `B`, `C`), `limit` (1–100,
default 20), `offset`. No size band in phase 1 (US financials arrive with the 990 data).

Row: `np_key` (`us:EIN` or `ca:BN`), `country`, `ein`, `bn`, `name`, `city`, `region`,
`status` {value, text, as_of[, citation]}, `designation` (CA), `latest_year_with_financials`
(the latest T3010 fiscal period end year; `null` for US in phase 1). `meta` as on other lists.

## US profile (ui question 11)

```json
{"np_key": "us:530196605", "country": "US", "ein": "530196605", "name": "…",
 "location": {"city": "…", "region": "DC", "postal_code": "20006", "country": "US"},
 "classification": {"subsection": "03", "classification": "1000", "foundation_code": "15",
                    "ntee_code": "M20", "deductibility_code": "1", "ruling_year": 1938},
 "pub78": {"listed": true, "deductibility": "PC",
           "citation": {"text": "IRS Publication 78 data, December 2026", "url": null, "hand_checked": false}},
 "status": {"value": "active", "text": "In the IRS exempt organization master file",
            "as_of": "2026-11-10", "citation": {…}},
 "status_history": [{"type": "irs_auto_revoked|irs_reinstated|irs_terminated_990n",
                     "effective_date": "2011-05-15", "posted_date": "2011-06-08", "citation": {…}}],
 "epostcard_years": [2024, 2023],
 "bmf_summary": {"label": "IRS master file summary, tax period 202406", "tax_period": "202406",
                 "assets": 100, "income": null, "revenue": 50, "currency": "USD", "citation": {…}},
 "sec_company": {"cik": "…", "name": "…"},
 "citation": {"text": "IRS EO BMF, November 2026", "url": null, "hand_checked": false}}
```

- Codes are as the BMF gives them (labels for subsection, foundation and NTEE codes can be added
  from the IRS code tables in a later step; the page should show the code until then).
- `status.value`: `active` (in the current BMF), `revoked` (on the IRS automatic revocation list,
  not reinstated, and not in the BMF), `unknown` (neither). `status.text` says it in words.
- `bmf_summary`: the BMF's amounts for one tax period, never a financial statement; `null` when the
  BMF gives none. `sec_company`: the SEC filer with the same EIN, if any (`null` otherwise).
- The 990-N address and officer are never stored (often a person's home); `epostcard_years` are the
  years filed.

## Canadian profile (ui question 12)

- `designation` {code, label}: A Public foundation, B Private foundation, C Charitable
  organization. `category` {code, label}: the CRA category code; `label` is `null` in phase 1
  (show the code). `sub_category` as filed. `operating_name` as filed.
- `status`: `{"value": null, "text": "Registration status is not in the CRA open data",
  "as_of": null}`. The page shows the text; there is no revoked status in phase 1.
- `returns`: one per T3010, newest first: `period_end`, `form_id`, `directors_count` (a count,
  never names), `program_areas` [{code, pct}] (codes only, no filer-written description),
  `citation`.

## Canadian financials

`years`: newest first, each `{period_end, lines, derived, bands, gifts_to_qualified_donees}`.

- `lines`: each T3010 line filed: `line` (e.g. `"4700"`), `label` (the form's wording where
  certain; `null` otherwise: show "Line 4570"), `concept` (np-1.0.0: `total_revenue` 4700,
  `total_expenses` 5100, `total_assets` 4200, `total_liabilities` 4350, `investment_income` 4580,
  `program_expenses` 5000, `management_expenses` 5010, `fundraising_expenses` 5020, `grants_paid`
  5050, `compensation_total` 4880, `program_service_revenue` 4640 marked `ambiguous_mapping`),
  `value`, `value_as_filed`, `unit` (CAD), `quality_status`, `citation`. Lines loaded: 4200, 4350,
  4500, 4510, 4530, 4540, 4550, 4560, 4570, 4575, 4580, 4590, 4600, 4610, 4620, 4630, 4640, 4650,
  4700, 4880, 4950, 5000, 5010, 5020, 5030, 5040, 5045, 5050, 5100.
- `derived`: `net_assets` (4200 − 4350, only when both are filed), `contributions` (4500 + 4510 +
  4530) and `government_revenue` (4540 + 4550 + 4560 + 4570), each with `derivation`; a sum with a
  blank part is `partial_components`.
- `bands` (Schedule 3): `full_time_positions`, `bands` [{range, count}] with the published ranges
  ("$1 – $39,999" … "$350,000 and over") and counts as filed, never a point value;
  `part_time_count`, `part_time_compensation`, `total_compensation` as filed (with
  `total_compensation_label`). `null` when not filed.
- **Total revenue (PM 6 Dec).** A filed line 4700 is always `total_revenue`, as filed. When it
  differs from the sum of its revenue lines by more than $1, the line carries
  `check: {"lines_sum": <sum>, "differs": true}` and the response adds the reader note "The filed
  total differs from the sum of the revenue lines; both are shown as filed." The filed value is
  never replaced. When line 4700 is blank, `derived` holds `total_revenue` with `basis:
  "derived"`, `formula` ("Sum of T3010 lines 4500, 4510, 4530, 4540, 4550, 4560, 4570, 4575, 4580,
  4590, 4600, 4610, 4620, 4630, 4640, 4650 as filed (line 4700 left blank)": the lines the form
  says 4700 adds) and `inputs` [{line, value}] for each line filed. It is never shown as a filed
  line. The CRA listing's Quick View shows the lines' sum in both cases; the complete T3010 view
  shows line 4700, as here.
- **Compensation (PM 6 Dec).** Both figures are kept, labelled, and neither is "the"
  compensation. Line 4880 (`compensation_total`) is labelled "Line 4880: total expenditure on all
  compensation". `bands.total_compensation` has `total_compensation_label` "Schedule 3 line 390:
  total compensation for all positions", which is the Quick View's figure. They can differ as
  filed: 2 of 30 in the hand-check, for example Calvary Gospel Church 2024 with 237,718 and
  2,377,181.
- `gifts_to_qualified_donees`: as filed: `recipient`, `recipient_bn`, `recipient_np_key` (when the
  donee is in the data), `associated`, `city`, `region`, `cash`, `non_cash` (and `_as_filed`),
  `currency`, `citation`.

## Citations (ui question 13)

`citation` = `{"text": "<source>, <release>", "url": null, "hand_checked": false}` everywhere.
Link only when `hand_checked` is true. Sources named: "IRS EO BMF, <month year>", "IRS Publication
78 data, <month year>", "IRS automatic revocation list, <month year>", "IRS Form 990-N (e-Postcard) data,
<month year>", "CRA List of charities, <year> release".

## Notes (ui question 14)

`notes` and `notes_detail` ({text, audience}), word for word:

- reader, every response: "Figures as each organization reported them to the IRS or the CRA. Not a
  rating, and not a recommendation to give or invest."
- reader, US: "Source: Internal Revenue Service exempt organization data. Provenance is not
  affiliated with or endorsed by the IRS."
- reader, Canada: "Contains information licensed under the Open Government Licence – Canada."
- reader, Canada: "Québec's provincial registry is not included; federal CRA charity data covers
  Québec charities."
- reader, Canada: "Registration status is not in the CRA open data."
- reader, Canada: "Directors are shown as a count only."
- developer: "Figures are never added across organizations or years; each year is as filed."
- developer, US profile: the `bmf_summary` note.

## CRA hand-check (2026-12-06)

30 returns from the 2024 and 2025 releases (seeded sample) against the CRA listing's Quick View
for the same charity and period: total revenue, total expenses and Schedule 3 total compensation.
28 match, 2 consistent, 0 wrong (provenance-review/2026-12-06/np/cra_handcheck.txt). The 2
consistent are line 4700 cases: one left blank and one where the filer's total doesn't add up.
The second shows $74,973 on the complete T3010, as here. Returns before 2021 cannot be checked
online (the listing shows the last five periods).

## Page head (NP SSR head, 2026-12-08)

`/nonprofits/org/?id=us:EIN` or `?id=ca:BN` (BN in either case) is served with a head rendered on
the server from stored identity, as a company's stub page is. The page body and its script are
unchanged.

- `<title>`: `{name}: US tax-exempt organization · Provenance`, or
  `{name}: Canadian registered charity · Provenance`. The name is the legal name as stored.
- `<meta name="description">` and `og:description` (at most 160 characters):
  - US: `{name} ({city}, {state}), EIN 12-3456789. {status.text}.` and, when it fits,
    ` Status and IRS filings, each cited.` `status.text` is the API's own words.
  - CA: `{name} ({city}, {province}), CRA BN {bn}, {designation label, lower case}. Identity and
    the figures filed each year (T3010), as filed with the CRA.`
- `og:title`: the title without ` · Provenance`. `og:title` and `og:description` are
  rewritten where the page template carries them and added where it does not (exactly one
  of each). `<link rel="canonical">` and `og:url`:
  `{origin}/nonprofits/org/?id=us:{ein}` or `?id=ca:{BN}`.
- The page's `noindex` is removed (it was there "until a server-rendered head exists").
- No JSON-LD. No street address, postal code, figure, filer text or directors.
- An id that is malformed or matches no organization gets HTTP **404**. The body is still the
  organization page with its generic head (noindex), and its script shows "No … organization
  with this number" with the search link. A database error gets 503.

## Not in phase 1

Form 990 financials, officers and grants (phase 2); CRA revoked or annulled status; filer-written
narrative; Québec's provincial registry; state registries. Schedule B and personal addresses are
never parsed.
