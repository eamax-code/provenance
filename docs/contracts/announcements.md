# AV-14 Company announcements from 8-K exhibits

Status: **served** (2026-12-10). Phase 1: 8-K items 2.02, 1.01, 2.01 and 5.02. Phase 1a (filed
2026-09-09 to 2026-12-07) is in the table; each route's OpenAPI example is a real response.

`GET /v1/companies/{cik}/news` (parameters `from`, `to`, `items`, `as_of`, `limit`, `offset`)
`GET /v1/news` (`symbols` required: tickers or CIKs, at most 25; and `from`, `to`, `items`,
`limit`, `offset`)

What a company announced in its own 8-K: the press release it filed as an exhibit, or the 8-K
item itself, with an Archives link. The company's words only: the title is the release's own
heading, never written by us. No sentiment, score, summary or ranking of importance.

## Response

```json
{"data": [
   {"id": "an_0000320193-26-000101",
    "cik": "0000320193", "company_name": "Apple Inc.", "ticker": "AAPL",
    "filed_date": "2026-10-30", "items": ["2.02", "9.01"],
    "item_labels": ["Results of Operations and Financial Condition", "Financial Statements and Exhibits"],
    "title": "Apple reports fourth quarter results",
    "title_basis": "exhibit_heading",
    "excerpt": "CUPERTINO, CALIFORNIA — Apple® today announced financial results for its fiscal 2026 fourth quarter ended September 27, 2026. The Company posted quarterly revenue of …",
    "document": {"type": "EX-99.1", "url": "https://www.sec.gov/Archives/edgar/data/320193/…/a8-kex991….htm"},
    "form": "8-K", "accession_number": "0000320193-26-000101",
    "source_url": "https://www.sec.gov/Archives/edgar/data/320193/…/0000320193-26-000101-index.html"}],
 "meta": {"limit": 50, "offset": 0, "has_more": false},
 "notes": ["…"]}
```

## Fields

- `title`: the exhibit's own heading as written (`title_basis: "exhibit_heading"`), read in
  **precision mode** (PM, 8 Dec 2026): the release's first line that is not boilerplate
  ("Exhibit 99.1", "For immediate release"), a contact block or a date, when it says something
  (reports, announces, completes ...) on that one line and the next line clearly ends it (a
  bullet, the dateline, a subhead). A headline wrapped over lines, a letter to shareholders, or
  any doubt gives the item's label instead (`title_basis: "item_label"`, e.g. "Departure or
  Appointment of Directors or Certain Officers; Compensatory Arrangements of Certain
  Officers"). Never generated, never half a headline.
  A candidate is also refused (the item's label is used instead) when it:
  - is a masthead or the document's own title ("News Release", "8K Press release Q3 2026 1",
    "GEV Press Release 3Q'26");
  - is a section header ("GAAP Financial Results");
  - has a word broken by the document's markup ("Re port s", "T alos");
  - is a line that opens with a period without the company's name ("Third Quarter 2026
    Results");
  - starts with a bullet or with its verb;
  - may run on to the next line ("... Record Third Quarter" / "Financial Results and ...");
  - is cut short where the release's bold headline continues.
  A superscript ordinal is joined ("22nd").
- `excerpt`: the release's first words from its dateline ("CUPERTINO, Calif. — October 30, 2026
  — Apple today ..."), at most 300 characters, cut at a word and marked with "…" when cut;
  `null` when no dateline is found. Without an exhibit, the 8-K item's own first words after its
  caption. `null` when the item's text is a cross-reference ("The information set forth in Item
  1.01 above is incorporated ...") or a fragment.
- `document`: the document read: the EX-99 exhibit (`type: "EX-99.1"`), else the 8-K itself
  (`"8-K"`).
- `items`: every item the 8-K reports; a filing appears once, whichever phase 1 items it has.
- No `sentiment`, `score`, `summary` or `importance` key exists (a schema test enforces it).

## Parameters

| Parameter | Values | Default |
|---|---|---|
| `from`, `to` | ISO dates, on `filed_date` | none |
| `items` | comma list among 2.02, 1.01, 2.01, 5.02 | all four |
| `as_of` | ISO date: only filings made by then (company route) | none |
| `symbols` | `/v1/news` only: tickers or CIKs, comma-separated, 1–25 | required |
| `limit`, `offset` | 1–200, 0–10,000 | 50, 0 |

Newest first (filed date, then accession). An unknown symbol is `404` with the symbol named.

## Source and coverage

- 8-Ks and 8-K/As with item 2.02, 1.01, 2.01 or 5.02, read through the SEC client (one serial
  reader, fair access). Phase 1a: the last 90 days; 1b: months 4–12; the daily job reads new
  filings.
- Only what the rows need is stored (title, excerpt, items, Archives links); documents are not
  kept.
- Coverage (published with the data): on the 12,889 earnings releases already stored, an
  exhibit heading for 67.0% and an excerpt for 76.6%; the rest take the item label (and no
  excerpt). Gate on those texts: a fresh 30, 0 wrong titles among the headings, 0 wrong excerpts,
  items right on all 30 (provenance-review/2026-12-08/av14_precision_gate.txt).
- Gate for each write: 30 random announcements, title and excerpt checked against the
  document, at most 1 wrong.
- Phase 1a written 2026-12-10: 8,657 filings (filed 2026-09-09 to 2026-12-07), read again with
  the rules above after the first write failed its gate (4 of 30 titles wrong). 3,207 titles are
  the release's heading (37.0%); the other 5,450 are the item's label. 2,843 of the 3,025
  filings without an exhibit have an excerpt of the item's own words.
- Post-write gate (provenance-review/2026-12-08/av14/post_gate_20261212.txt): 30 heading rows
  with 1 wrong (a document title, "SBCF 3Q Earnings Release"). Body excerpts: 0 wrong in each of
  two fresh draws of 15. Two earlier draws found 2 wrong titles each, and every case is now a rule
  with a test.
- The HTML headline candidate failed its own gate (4 of 30 wrong) and is not served. It is used
  only to refuse a text heading that the bold headline continues past.
