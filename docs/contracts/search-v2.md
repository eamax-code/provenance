# AV-10 Company search v2 (compact, international)

`GET /v1/companies/search?q=&view=compact&scope=us|intl|all&type=&exchange=&limit=`

Light, ranked hits for an autocomplete. US filers come with a match score, and the EU and UK
shares listed today come in the same call. `view=full` (the default) is unchanged: the US company
records as before. `scope`, `type` and `exchange` only go with `view=compact` (otherwise 422,
`param: view`).

```json
{"query": "tesco", "scope": "all",
 "data": [
  {"id": "isin:GB00BLGZ9862", "name": "TESCO PLC", "type": "equity", "region": "uk",
   "mic": "XLON", "isin": "GB00BLGZ9862", "lei": "2138002P5RNKC5W2JZ46",
   "match_type": "name_exact", "match_score": 0.9, "has_financials": false,
   "source": "FCA FIRDS", "listings": ["XLON"]},
  {"id": "cik:0000…", "name": "Tesco Corp", "type": "operating", "region": "us", "cik": "0000…",
   "match_type": "name_exact", "match_score": 0.9, "has_financials": true}],
 "meta": {"limit": 10, "has_more": false},
 "notes": ["US hits are SEC filers, with their filings and figures. EU and UK hits are shares listed today, from ESMA FIRDS and the FCA's FIRDS: identity only (has_financials false)."]}
```

## Hits

- **US** (`id: "cik:…"`, `region: "us"`):
  - The fields are `name` (display), `type` (operating, fund, spac or other), `ticker`, `exchange`, `cik`, `lei` when known, and `has_financials`, which is true when we hold its figures.
  - Hits come from the existing search, in its order: CIK, ticker, exact name, prefix, word, former name or ticker, and finally a typo match. Within each step an active filer comes first.
- **Listings** (`id: "isin:…"`, `region: "europe"` or `"uk"`):
  - Shares listed today, one hit per ISIN on its home venue (`mic`), with `listings` naming every venue it lists on.
  - The fields are `isin`, `lei`, `source` (ESMA FIRDS or FCA FIRDS) and `has_financials: false`. There is no ticker; FIRDS gives none.
  - A listing matches by ISIN, LEI, exact name (its legal form aside: "Siemens Aktiengesellschaft" is "siemens"), prefix, or a word at a word's start. A query of two letters never matches inside a word.
- **One issuer, one hit:**
  - A listing whose issuer LEI is a US filer's LEI is that filer's hit (its venues are added to `listings`), never a second one.
  - If the listing matched better (for example exactly against a prefix), the filer's hit takes that match. This merge step is defensive: the US side already sets EU legal forms aside, which covers the cases seen so far.
  - Without a stored LEI, the two stay separate rather than being guessed by name ("Tesco Corp" in the US is not Tesco PLC).
- **`match_score`** (0–1) follows the match type: CIK, ISIN or LEI 1.0; ticker 0.97; exact 0.9; prefix 0.75; word 0.6; former name or ticker 0.5; typo 0.3.
  - Down the US order it never rises.
  - The whole list is sorted by score. On a tie an active issuer comes first (a US filer with an annual report in two years, or a listing today); otherwise the US order is kept.
  - "Eni SpA" scores as exact for "eni", its legal form aside.
- **Former names** are compared normalized: "square inc" finds Block (formerly "Square, Inc."), and "kellogg company" finds Kellanova ("KELLOGG CO"). This applies to the full view too.
- **Filters:** `type` takes operating, fund, spac or other; listings count as operating. `exchange` takes a US exchange or a listing's MIC.
- **CSV:** `format=csv` gives the compact columns. Model: `CompactSearchResponse`, documented with the full view as one union.

## Public compact view (PM 6 Dec)

`GET /v1/public/companies/search?q=&view=compact&scope=us|intl|all` is for the keyless pickers:
the /companies/ finder, the 404 page and the /search/ company filter. It needs no key.
- **Hits:** the same ranked hits as the keyed compact view, identity fields only: `id`, `name`, `type`, `region`, `ticker`, `exchange`, `cik`, `isin`, `lei`, `mic`, `listings`, `source`, `match_type`, `match_score` and `matched_name`. There is no `has_financials` and never a figure.
- **US hits** carry `is_public_page`.
- **`q`** needs at least 2 characters (otherwise 422 with `param: q`). You get at most 10 hits, and each (`q`, `scope`) answer is kept 90 seconds (`Cache-Control: public, max-age=90`).
- **Rate limit:** this view has its own per-address limit of 60 a minute, separate from the other `/v1/public` routes, so an autocomplete can't use up a page's budget. 429 comes with `Retry-After`. ui debounces at about 200 ms.
- **Without `view=compact`** the route is unchanged (`q` from 1 character, the public list with `is_public_page`), and `scope` there is 422 with `param: view`.
- **Listing hits** have no keyless page yet. The per-ISIN route is the keyed `/v1/markets/instruments/{isin}`.

## Gate (2026-12-06)

- **Golden set:** 100 queries (scripts/data/search_golden.json), written from knowledge before any run: 30 US tickers, 25 names, 10 typos, 7 former names or tickers, 28 international (names, ISINs, an LEI). Each expected issuer was checked to exist.
- **First run: 95/100.**
  - The misses: a German bank matched inside "pfandbriefbank" for "FB"; "eni" ranked a prefix match first; "square inc" and "kellogg company" missed former names; and "XOM".
  - XOM now belongs to ExxonMobil Holdings Corp in the SEC's ticker data, so that one expectation was corrected and noted in the file. The other four were fixed with general rules, not query by query.
- **Final: 100/100 top-1.** p95 is 43–48 ms end to end on the dev database (target under 50), and the largest hit is 319 bytes (target 400 or under). Record: provenance-review/2026-12-06/av10_golden.txt.
- **Reproduce:** `scripts/eval_search_golden.py --key-file PATH`.
