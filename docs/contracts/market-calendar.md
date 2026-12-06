# AV-9 and UX P2-3 Market calendar

`GET /v1/calendar/market?from=&to=&kinds=&limit=&offset=` (JSON; `format=csv` for CSV)
`GET /v1/calendar/market.ics?from=&to=&kinds=` (iCalendar, RFC 5545, to subscribe to; keyless)

What happens across every company in a date range: earnings releases filed and expected, 10-K
and 10-Q due dates by filer status, late notices, IPO pricings and lock-up ends, stock splits.
Dated items come from the filings. Derived items (deadlines, expected earnings dates, lock-up
ends) come from rules and the companies' own filings, and say so.

| Parameter | Values | Default |
|---|---|---|
| `from`, `to` | ISO dates, at most 92 days apart | 7 days ago to 30 days ahead |
| `kinds` | comma list: `earnings`, `filing_deadline`, `late_notice`, `ipo`, `split` | all |
| `limit`, `offset` | 1–1000, 0–100,000 (JSON and CSV; the `.ics` gives the whole range) | 200, 0 |

```json
{"from": "2026-11-29", "to": "2027-01-05",
 "kinds": ["earnings", "filing_deadline", "late_notice", "ipo", "split"],
 "counts": {"earnings": 242, "filing_deadline": 39, "late_notice": 8, "ipo": 4, "split": 0},
 "data": [
  {"date": "2026-12-07", "kind": "earnings", "title": "Earnings release expected", "derived": true,
   "expected": true,
   "basis": "52 weeks after the release of 2025-12-08 (the same quarter last year); the company can move it",
   "company": {"cik": "0001354866", "name": "Byrna Technologies Inc.", "ticker": "BYRN"},
   "source": {"accession_number": "0001437749-25-037144", "form": "8-K", "filed_date": "2025-12-08",
              "source_url": "https://www.sec.gov/Archives/edgar/data/1354866/…-index.html"}},
  {"date": "2026-11-10", "kind": "filing_deadline", "derived": true, "form": "10-Q",
   "filer_status": "non-accelerated", "companies": 11, "met": 9, "period_end": "2026-09-26",
   "upcoming": false, "title": "10-Q due: 11 non-accelerated filers (period ending 2026-09-26)",
   "basis": "Non-accelerated filer: 45 days after the quarter end (Form 10-Q, General Instruction A)"}],
 "meta": {"limit": 200, "offset": 0, "has_more": true, "total": 293},
 "notes": ["…"], "notes_detail": ["…"]}
```

`counts` counts the whole range, and `meta.total` its items. Items are sorted by date, then kind,
then company.

## Kinds

| kind | derived | What it is |
|---|---|---|
| `earnings` (filed) | no | An 8-K or 8-K/A with Item 2.02. 2.02 filings within 20 days of each other are one release, the first. `time_of_day` comes from the EDGAR acceptance time (pre-, during- or post-market, New York time), as on `/earnings`. |
| `earnings` (`expected: true`) | yes | 52 weeks after the company's release of the same quarter last year (the same weekday). It is shown only for dates from today, and only while the company released 30 to 130 days before that date: it still reports quarterly, and this quarter isn't released yet. A past range shows releases filed only. `source` is last year's release. |
| `filing_deadline` | yes | 10-K and 10-Q due dates, from each company's own report periods and filer status, with the company calendar's rules (10-K 60, 75 or 90 days, 10-Q 40, 40 or 45, 20-F four months; the next business day). One item per due date, form and status, with `companies` due and `met` (filed). A 20-F is grouped as `foreign private issuer`. |
| `late_notice` | no | An NT 10-K, NT 10-Q or NT 20-F that was filed (Rule 12b-25). |
| `ipo` | no / yes | An IPO's final prospectus (424B4) filed. Its lock-up end (`derived`) is the days in the prospectus after it. |
| `split` | no | A reviewed stock split takes effect (the `/splits` list), with its `ratio`. A split dated only to a month has no day here. |

Every item with a company has `company` {cik, name, ticker}. Every item with a filing has `source`
{accession_number, form, filed_date, source_url}, a sec.gov/Archives link.

## Formats

- **CSV:** `format=csv` gives one row per item, with the company and source columns flattened
  (`company__name`, `source__source_url`, …). It needs the key in the header, like the JSON.
- **iCalendar:** `/v1/calendar/market.ics` gives one all-day event per item.
  - `SUMMARY` is "<company>: <title>", `DESCRIPTION` the rule and the link, `URL` the filing,
    and `CATEGORIES` the kind. The reader notes are the calendar's `X-WR-CALDESC`. Lines are
    folded at 75 octets.
  - **Keyless (PM 6 Dec).** A calendar app stores the subscription URL, syncs it to other
    devices and logs it, so an API key never goes in it. `api_key` in its query is refused:
    422 with `param: api_key`, saying keys never go in URLs. `api_key=demo` is the exception.
  - It covers 7 days back to 30 ahead (the default window). `from` and `to` outside that are
    422; other ranges are on `/v1/calendar/market` with a key. `kinds` works as on the JSON.
  - There is a per-address limit (30 a minute; 429 with `Retry-After`) and the same 10-minute
    cache, with `Cache-Control: public, max-age=600`.
  - A private feed for one user, such as a watchlist's calendar, would need its own revocable
    feed token, never the API key (backlog AV-13).

## Public twin (ui and PM, 6 Dec)

`GET /v1/public/calendar/market?from=&to=&kinds=&limit=&offset=` is for signed-out readers of
/calendar/. It needs no key.
- Same JSON as `/v1/calendar/market`: the same items, counts, meta, notes and `notes_detail`.
- Range: only the keyless window, the same as the `.ics` (7 days back to 30 ahead). Outside it you get 422 with `param` `from` or `to`.
- `limit` is 1–1000 (default 200). There is no demo cap, so `limit=1000` gives the whole default window.
- Limits and cache: the per-address public limit (60 a minute, shared with the other `/v1/public` routes; 429 with `Retry-After`) and the same 10-minute cache, with `Cache-Control: public, max-age=600`.
- CSV stays keyed: `format=csv` (or `Accept: text/csv`) here is 422 with `param: format`.

## Errors and limits

- 422 `invalid_parameter` (`param`) for a range over 92 days (`to`), `from` after `to` (`from`), or an unknown kind (`kinds`).
- The calendar is the same for every caller. It is built once per range and kind set and kept 10 minutes, since a full build takes about 2.5 seconds.
- The demo key's 10-row cap applies.

## Gate (2026-12-06)

- **Backtest of expected dates:**
  - Every release from June 2025 to November 2026 was predicted only from earlier releases.
  - Result: within 7 days for 90.7% of 21,562 predicted releases. By filer status: large accelerated 93.0%, accelerated 90.6%, non-accelerated or smaller 85.8%, emerging growth only 84.2%.
  - About 4.1% of expected dates had no release within 30 days (12.2% for emerging growth companies).
  - Last release plus the median gap scored 55.9% and was not used.
  - Record: provenance-review/2026-12-06/av9_backtest.txt.
- **30 random items against EDGAR's filing index pages:**
  - The items: 10 earnings filed, 5 late notices, 3 IPO pricings, 6 filing-deadline groups (a random company of the group, its period and the rule, and the company count recomputed), and 6 expected dates (last year's 2.02 release and the 52 weeks).
  - Result: 30 ok, 0 wrong.
  - The first run found 20-F deadlines grouped by filer status; they are now grouped as foreign private issuers.
  - Record: provenance-review/2026-12-06/av9_gate.txt.
