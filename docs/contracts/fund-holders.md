# Q-05 Fund holders (Form N-PORT, per company)

Status: **built** (2026-12-01), for ui (contract approved by the PM the same day). Fields marked
*provisional* may still be renamed. Sorting: a short is sorted by minus its absolute value, so it
never ranks among the largest holdings (7 of 60,370 short holdings are filed with a positive value
or percentage); the figures are returned exactly as filed.

Which registered funds and ETFs reported holding this company's shares on Form N-PORT, how many,
what they were worth and what share of each fund they were. It sits beside 13F (managers) and
13D/G (5% holders) on the Ownership tab. **Information about what funds reported, not signals. Not
investment advice.**

## Source and coverage

- The SEC's quarterly Form N-PORT data sets: tab-delimited files taken from the filings' XML, as
  filed, amendments included. Registered funds and ETFs file Form N-PORT; money market funds do
  not (they file N-MFP). We load the last four quarterly data sets (today 2025 Q4 to 2026 Q3:
  54,958 filings) and keep only equity holdings (common and preferred) that map to a company here.
- **Matching (internal).** A holding belongs to a company through its CUSIP (`issuer_cusips`), a
  US or Canadian ISIN's CUSIP, or the issuer's LEI (a high-confidence link held by one company
  only). **The CUSIP is never returned.** A holding that maps to no company is not stored, so it
  never shows as zero. A fund not listed may still hold the company under an identifier we cannot
  match.
- **Dates.** Each fund reports as of its own report date (its fiscal quarter-ends differ), and the
  SEC publishes the data sets quarterly, so the newest rows can be several months old. Rows are
  not one point in time: every row carries its `report_date`.
- **Amendments.** An NPORT-P/A replaces its original for the same fund series and report date.
  The row shows the amendment, with `filing.amends` set; with `as_of`, a filing counts only from
  its filing date.

## `GET /v1/companies/{cik}/fund-holders?since=&until=&as_of=&sort=&limit=&offset=`

| Parameter | Values | Default |
|---|---|---|
| `since`, `until` | ISO dates on the report date, inclusive; at most 366 days apart | `until`: the latest report date among this company's fund holdings; `since`: 92 days before `until` |
| `as_of` | ISO date: only filings made, and data sets published, by then | none (today) |
| `sort` | `value` (largest first), `pct_of_fund` (largest first), `shares` (largest first), `report_date` (newest first), `fund` (name) | `value` |
| `limit` | 1-500 | 100 |
| `offset` | 0-10,000 | 0 |

**Which rows.** For each fund series, its latest report (after amendments) whose report date falls
in the window, and that report's holdings of this company: one row per holding as filed (a fund
holding common and preferred, or two lots, gives two rows). Never summed across classes or funds.

```json
{
  "cik": "0000320193",
  "since": "2026-06-30",
  "until": "2026-09-30",
  "as_of": null,
  "total": 3912,
  "data": [
    {
      "fund": {"series_id": "S000004310", "series_name": "Example 500 Index Fund",
               "registrant_cik": "0000036405", "registrant_name": "Example Index Funds"},
      "report_date": "2026-09-30",
      "fund_net_assets_usd": 1402398765432.12,
      "class_label": "Apple Inc",
      "asset_category": "common",
      "identified_by": "security",
      "shares": 412345678.0,
      "unit": "shares",
      "value_usd": 98765432109.87,
      "pct_of_fund": 7.042387,
      "payoff": "long",
      "filing": {"accession_number": "0000036405-26-001234", "form": "NPORT-P",
                 "filed_date": "2026-11-25",
                 "source_url": "https://www.sec.gov/Archives/edgar/data/36405/000003640526001234/0000036405-26-001234-index.htm",
                 "amends": null},
      "source": {"file": "2026q3_nport.zip", "dataset": "2026 Q3"}
    }
  ],
  "meta": {"limit": 100, "offset": 0, "has_more": true, "next_offset": 100},
  "coverage": {"from": "2025-08-31", "through": "2026-09-30",
               "files": ["2025q4_nport.zip", "2026q1_nport.zip", "2026q2_nport.zip",
                         "2026q3_nport.zip"],
               "latest_file": "2026q3_nport.zip", "latest_dataset": "2026 Q3"},
  "notes": ["Information about what funds reported, not signals. Not investment advice.", "..."],
  "notes_detail": [{"text": "...", "audience": "reader"}]
}
```

### Fields

- **`fund`**: the series as filed (`series_id`, `series_name`) and its registrant (the trust or
  company that files, `registrant_cik`, `registrant_name`). `series_id` or `series_name` is `null`
  when the filing gives none.
- **`report_date`**: the date the fund's holdings are as of (Form N-PORT Item A.3.b).
- **`fund_net_assets_usd`**: the fund's net assets on that report (Item B.1.c), as filed; `null`
  when not given.
- **`class_label`**: the title of the issue as filed (Item C.1.c); `asset_category`: `common`
  (EC) or `preferred` (EP).
- **`identified_by`** (*provisional*): `security` when matched on the security itself (CUSIP or
  ISIN), `issuer` when only on the issuer's LEI. An `issuer` row is the company's security but the
  class may differ from the common: show its `class_label`.
- **`shares`, `unit`**: the balance as filed (Item C.2.a) and its unit: `shares` (NS), or `other`
  with the balance as filed; equities are nearly always shares. Fractions are kept.
- **`value_usd`**: the holding's value in US dollars as the fund reported it (Item C.2.c); a fund
  holding a foreign listing converts at its own exchange rate.
- **`pct_of_fund`**: the value as a percentage of the fund's net assets, as filed (Item C.2.d,
  kept to 12 decimal places): 7.04 means 7.04%. Not computed by us.
- **`payoff`**: `long` or `short` as filed (a short position is a fund's short sale, not a loan).
- **`filing`**: the N-PORT filing on EDGAR. `source_url` is its index page on sec.gov/Archives.
  `amends`: `null`, or the accession number of the original this NPORT-P/A replaces when that
  original is loaded.
- **`source.file`** names the SEC data set ZIP as text, with no link (not an Archives document);
  `source.dataset` is its quarter ("2026 Q3"). The SEC's publication date is used internally for
  `as_of` and is never returned (PM 2026-12-01: no source-update timestamps).
- **`total`**: every row in the window (before paging); the demo key's list is trimmed to 10 with
  a note, `total` still counting every row.
- **`coverage`**: the report dates loaded across all companies, the data sets loaded and the
  newest one's quarter (`latest_dataset`).

### Notes (the UI shows `reader` notes)

- reader: "Information about what funds reported, not signals. Not investment advice."
- reader: "Each fund reports as of its own date; rows are not one point in time. Values are as each
  fund filed them, never added together."
- reader: "Only holdings identified as this company's are shown. A fund not listed may still hold
  it under an identifier we cannot match. Money market funds do not file Form N-PORT."
- developer: "value_usd and pct_of_fund are as the fund filed them; pct_of_fund is a percentage
  (7.04 means 7.04%)."
- developer: "An NPORT-P/A replaces its original for the same series and report date."
- When the window has no rows but the company has fund holdings at other dates, a reader note
  gives the nearest report date with rows.

## Errors and access

As the other company endpoints: `404 company_not_found`; `422 invalid_parameter` on dates (since
after until, more than 366 days, bad `sort`); readers' keys; the demo key covers the showcase
companies and gets at most 10 rows. A company with no fund holdings at all: `200` with an empty
`data`, `total` 0 and a reader note ("No fund holdings of this company were found in the Form
N-PORT data loaded."), so the page can hide the block or say so.

## MCP and chat (built 2026-12-04)

- MCP tool `company_fund_holders` (cik, since, until, as_of, sort, limit up to 50): the endpoint
  above, its description carrying the dates note, "never add classes or funds together" and the
  disclaimer.
- Chat: "which funds hold X", "which ETFs own X", "mutual funds holding X", "X's N-PORT holders"
  (intent `fund_holders`, answered from stored data without a model): the count of holdings and
  the report-date window, the 5 largest by value cited to their N-PORT filings (value, % of the
  fund, report date; "(short)" on a short), a table of the 10 largest linked to their filings, and
  in every answer the reader notes as written above ("Each fund reports as of its own date; rows
  are not one point in time. Values are as each fund filed them, never added together." and
  "Information about what funds reported, not signals. Not investment advice."); holdings are
  counted, never summed across funds. "Institutional holders", "fund managers" and "hedge funds"
  stay with 13F (`holders`). With no holdings loaded, it says so, with the coverage note.

## Load (pv, done 2026-12-01)

`scripts/load_nport.py` (a80c170): the data set ZIPs through SecClient, read in place; a dry run,
then the gate (30 random holdings against their filing's XML on EDGAR Archives: 29 right, 0 wrong,
one filing truncated on EDGAR; LEI matches 30 of 30, ISIN 10 of 10), then the write. Details:
`docs/plan-nport.md`, `docs/data-dictionary.md` (nport_funds, nport_holdings, nport_files).
