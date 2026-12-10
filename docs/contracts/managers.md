# Q-02 Fund managers (Form 13F): portfolios, quarter-on-quarter changes, most bought and sold

Three endpoints on the Form 13F holdings already stored (the SEC's Form 13F data sets, plus
EDGAR for some managers). Shares only: positions in principal amount and options are not in
13F holdings here. Information about what managers reported, not signals.

## Values

`value_basis` is `"usd"` in every response: all values are whole US dollars. Form 13F
information tables filed before 3 January 2023 reported thousands; those are multiplied by
1,000 when stored, keyed on the filing date as the SEC's instructions are. The first quarter
filed in dollars is 2022-12-31 (filed in 2023). A manager's history never mixes the two bases.

Coverage today: every manager's filings for the quarters 2025-09-30 to 2026-09-30 (about 11,000
managers a quarter); earlier quarters only for some managers. `coverage` in each response gives
the first and last complete quarter loaded, and `history` lists only quarters loaded for that
manager, so the page never implies a longer record.

**Filings still in thousands after 2023.** Some managers kept reporting thousands after the
switch, so their values are 1,000 times too small, and a filing-date rule cannot see it. Per
filing, each position's implied price (value over shares) is compared with the median implied
price of the same security across all managers that quarter; when the filing's median ratio is
between 1/2,000 and 1/500, the filing is `value_scale_suspect: true`. Its values stay as filed
(never scaled), but they are left out of totals, `pct_of_portfolio`, `sort=value` and every
ranking that uses value, with a note. Shares are unaffected.

**Reporting lag.** Managers file Form 13F up to 45 days after each quarter end, so holdings are
as of the quarter end, not today. Every response carries `reporting_lag` (that sentence, for the
page to show). A quarter is shown once its 45-day filing deadline has passed (moved to the next business day when it falls on a weekend or US federal holiday, Rule 0-3(a); 10 Dec) and the loaded data
reaches it.
When 13F holdings or the CUSIP-to-company links changed after the statistics (changes, the
thousands check, the activity list) were last built, the portfolio and activity responses add a
note: "13F holdings were loaded after the managers' statistics were last built, so changes, flags
and the activity list may lag the newest filings." Every 13F load script runs the batch, so this
shows only when a load failed partway (2026-11-25).
Amendments per manager and quarter, in filing order: an original 13F-HR or a 13F-HR/A
RESTATEMENT replaces what was there; a 13F-HR/A NEW HOLDINGS adds positions. With `as_of`, only
filings made by that date count.

## 1. `GET /v1/managers?q=&limit=`

Managers by name (as filed on their latest 13F cover page, words in any order) or CIK.

```json
{
  "data": [
    {"cik": "0001067983", "name": "Berkshire Hathaway Inc", "company_cik": "0001067983",
     "latest_quarter": "2026-09-30", "positions": 41, "value_usd": 287104512033.0}
  ],
  "meta": {"limit": 20, "has_more": false},
  "reporting_lag": "Form 13F holdings are as of the quarter end and are filed up to 45 days after it."
}
```

`company_cik` is set when the manager is also a company covered here, else `null`. `q` is 2-100
characters; `limit` 1-50, default 20.

## 2. `GET /v1/managers/{cik}?quarter=&as_of=&sort=&limit=&offset=`

One manager's portfolio for a quarter (default: the latest complete one), compared with the
quarter before.

| Parameter | Values | Default |
|---|---|---|
| `quarter` | a quarter end, e.g. `2026-09-30` | the latest complete quarter |
| `as_of` | ISO date: only filings made by then | none |
| `sort` | `value` (largest first), `change` (largest share change in value terms first), `name` | `value` |
| `limit` | 1-500 | 100 |
| `offset` | 0-10,000 | 0 |

```json
{
  "manager": {"cik": "0001067983", "name": "Berkshire Hathaway Inc", "company_cik": "0001067983"},
  "quarter": "2026-09-30",
  "previous_quarter": "2026-06-30",
  "value_basis": "usd",
  "reporting_lag": "Form 13F holdings are as of the quarter end and are filed up to 45 days after it.",
  "filing": {"accession_number": "0000950123-26-011111", "form": "13F-HR",
             "filed_date": "2026-11-14", "source_url": "https://www.sec.gov/Archives/...",
             "amendments": [{"accession_number": "...", "form": "13F-HR/A",
                             "amendment_type": "NEW HOLDINGS", "filed_date": "...",
                             "source_url": "https://www.sec.gov/Archives/..."}],
             "confidential_omitted": false},
  "totals": {"value_usd": 287104512033.0, "positions": 41,
             "matched_value_usd": 286900000000.0, "matched_positions": 39,
             "previous_value_usd": 279000000000.0, "previous_positions": 42},
  "positions": [
    {"issuer": {"cik": "0000320193", "name": "Apple Inc.", "ticker": "AAPL"},
     "class_label": "Common stock", "title_of_class": "COM",
     "shares": 280000000, "value_usd": 71234000000.0, "pct_of_portfolio": 24.81,
     "change": {"status": "reduced", "shares_previous": 300000000,
                "shares_change": -20000000, "shares_change_pct": -6.67}}
  ],
  "exited": [
    {"issuer": {"cik": "...", "name": "...", "ticker": "..."}, "class_label": "Common stock",
     "shares_previous": 1000000, "value_previous_usd": 52000000.0}
  ],
  "history": [
    {"quarter": "2026-09-30", "value_usd": 287104512033.0, "positions": 41,
     "filing": {"accession_number": "...", "filed_date": "2026-11-14",
                "source_url": "https://www.sec.gov/Archives/..."}}
  ],
  "coverage": {"first_complete_quarter": "2025-09-30", "last_complete_quarter": "2026-09-30"},
  "meta": {"limit": 100, "offset": 0, "has_more": false, "next_offset": null},
  "labels": {"disclaimer": "Information, not signals. Not investment advice."},
  "notes": ["..."]
}
```

### Field rules

- **One position per company and share class.** A manager's rows for one security (investment
  discretion, other managers) are added up, as stored. `class_label` is the plain label used
  on company pages (`Common stock`, `Class A common stock`, `American depositary shares`, ...);
  `title_of_class` is as filed. Classes are never added together; ADS counts are never added to
  share counts.
- `issuer` is the company covered here that the position's security belongs to (the internal
  CUSIP map): `{cik, name, ticker}`. A position whose security is not matched to a company here
  is still listed, with `issuer: {"cik": null, "name": "<issuer name as filed>", "ticker":
  null}`: the name most managers gave that security on their 13Fs for the quarter (stored per
  security when the data set is loaded). **No CUSIP is ever returned.**
  `totals.matched_value_usd` and `matched_positions` count those matched to a company here.
- `pct_of_portfolio` is **derived**: the position's value over `totals.value_usd`.
- `change.status`: `new` (not held the quarter before), `added`, `reduced`, `unchanged`, compared
  on shares of the same company and class.
- **Stock splits between the two quarter ends.** Where a reviewed split of the company
  (the reviewed split list the statements use) falls after the previous quarter end and on or
  before this one, the previous shares are put on the post-split basis before comparing, and
  the change says `split_adjusted: true` (and `split: "10:1"`), with a note. For other
  securities, when all managers' total shares moved by 1.9 times or more (or 0.55 or less)
  while their total value moved by under 30%, `change` is `null` with a note ("possible split;
  not compared"), and the security is left out of the activity ranking. Without this guard
  NVIDIA's 10:1 split read as every holder adding 900%. `exited` lists positions held the quarter before and
  not now, **only when the manager filed holdings for this quarter** (no filing yet is not an
  exit). Changes compare shares, never values, so price moves are not read as buying or
  selling. When the quarter before is not loaded for the manager, `change` is `null` and
  `exited` is empty, with a note.
- `sort=change` orders by the absolute share change times this quarter's price per share (value
  over shares), so a large sale and a large purchase both rank high.
- `filing.value_scale_suspect` is `true` for a filing that looks like thousands after 2023 (see
  Values); `totals.value_usd` and `pct_of_portfolio` are then `null` and `history` marks the
  quarter the same way.
- `totals.value_usd` is the sum of the manager's positions as stored (shares only); a 13F's own
  cover-page total can differ (it includes options and principal-amount rows).
- `filing` is the 13F-HR the quarter's positions come from, with any amendments applied listed
  in `amendments`. When that filing is itself a 13F-HR/A RESTATEMENT, `amendment_type` is
  `"RESTATEMENT"` and `replaces` names the filing it replaced (`accession_number`, `form`,
  `filed_date`, `source_url`), else `replaces` is `null`; `confidential_omitted` is `true` when the manager asked for confidential
  treatment of some positions (they are then missing here as on EDGAR).
- `history` is every loaded quarter for this manager, newest first, as stored (after
  amendments), with its filing.
- Links are sec.gov/Archives filing pages only. No API URLs, no fetch or detection times, no
  CUSIPs.

## 3. `GET /v1/managers/activity?quarter=&direction=&min_holders=&limit=`

"Most bought" and "most sold by funds" in a quarter, per company and class, from every
manager's change against the quarter before.

| Parameter | Values | Default |
|---|---|---|
| `quarter` | a quarter end | the latest complete quarter |
| `direction` | `bought` or `sold` | `bought` |
| `min_holders` | managers holding it in either quarter, 1-1,000 | 20 |
| `limit` | 1-100 | 50 |

```json
{
  "quarter": "2026-09-30", "previous_quarter": "2026-06-30", "direction": "bought",
  "value_basis": "usd",
  "reporting_lag": "Form 13F holdings are as of the quarter end and are filed up to 45 days after it.",
  "data": [
    {"issuer": {"cik": "...", "name": "...", "ticker": "..."}, "class_label": "Common stock",
     "managers_new": 120, "managers_added": 640, "managers_reduced": 410, "managers_exited": 35,
     "net_managers": 315, "holders": 1450, "holders_previous": 1365,
     "shares": 812000000, "shares_previous": 790000000, "shares_change_pct": 2.78}
  ],
  "labels": {"disclaimer": "Information, not signals. Not investment advice."},
  "notes": ["..."]
}
```

- Only managers that filed holdings for both quarters count for `added`, `reduced` and
  `exited`; `new` counts managers holding it now and not before.
- `net_managers` is (new + added) − (reduced + exited). `bought` lists only companies with
  `net_managers` above 0, highest first; `sold` only those below 0, lowest first (UXA-1: a net
  seller is never "most bought"; net 0 is in neither); ties by `shares_change_pct`. A reviewed split between the quarters is
  adjusted for (the row says `split_adjusted: true`); a possible unreviewed split leaves the
  security out, with a note counting them.
- `shares` and `shares_previous` are the sums over all managers holding it; they are 13F
  positions, not the company's shares outstanding.
- Only securities matched to a company here are ranked (a name as filed is not enough to add
  managers' positions together safely).

## 4. `GET /v1/managers/activity/{issuer_cik}?class_label=&quarter=&change=&limit=&offset=` (AV-12)

The managers behind one most bought or sold row. Each activity row carries `drill_down`: this
path with its quarter and class label. The path uses the issuer's CIK, never a CUSIP, and no
CUSIP appears in either response.

```json
{"quarter": "2026-09-30", "previous_quarter": "2026-06-30",
 "issuer": {"cik": "0000789019", "name": "Microsoft Corporation", "ticker": "MSFT"},
 "class_label": "Common stock", "change": null, "split": null, "possible_split": false,
 "counts": {"new": 296, "added": 2819, "reduced": 2827, "exited": 108, "same": 392,
            "not_compared": 143},
 "data": [{"manager": {"cik": "…", "name": "…"}, "change": "new", "shares": 1200.0,
           "shares_previous": 0.0,
           "filings": [{"accession_number": "…", "form_type": "13F-HR", "filed_date": "…",
                        "source_url": "https://www.sec.gov/Archives/…"}],
           "filings_previous": []}],
 "meta": {"limit": 50, "offset": 0, "has_more": true, "total": 6585}}
```

- **How it is built:** the same rules as the activity row, read for this one security. That means the same CUSIP keys, the 13F-HR filings in force (a restatement replaces the filing it restates, and a NEW HOLDINGS amendment adds to it), the same split check, and the same per-manager change.
- **Counts:** `new`, `added`, `reduced` and `exited` equal the row's counts. `same` and `not_compared` (a manager that did not file holdings for both quarters) are listed but never counted.
- **Shares:** `shares_previous` is split-adjusted when the row is.
- **Filters and order:** `change` filters to one kind. The list runs new, added, reduced, exited, same, not_compared, then by the size of the move.
- **Filings:** `filings` and `filings_previous` are the 13F-HR filings the shares come from, as sec.gov/Archives links.
- **Errors and the demo key:** 404 when the company and class have no matched holdings in the quarter. The demo key covers the showcase companies only (403 `demo_scope` for others), at most 10 rows.
- **Gate (7 Dec):** for all 5,856 activity rows of 2026-09-30, the drill-down equals the stored row: new, added, reduced, exited, holders and split. Separately, 30 random managers from those drill-downs were checked against their 13F-HR information tables on sec.gov: shares in both quarters and the change they imply. Record: provenance-review/2026-12-07/av12_check.txt.

## Errors and access

- `404 manager_not_found` for a CIK with no 13F stored. `422 invalid_parameter` for a date that
  is not a quarter end, a quarter not loaded, or a bad sort or limit.
- **A manager that filed only a 13F notice for the quarter** (13F-NT: its holdings are reported by
  other managers, as Vanguard Group's are since 2026) gets `200` with `notice_only: true`, empty
  `positions` and `exited`, `filing` the notice, and `reported_by`: the managers the notice names,
  `[{"cik", "name", "files_holdings_here"}]` (`cik` when the notice gives one; `files_holdings_here`
  when that manager's own 13F holdings for the quarter are stored, so its page can be linked).
  Every other portfolio response has `notice_only: false` and `reported_by: []`.
- The demo key: managers search and the activity list work, at most 10 rows (activity from the
  showcase companies), a larger `limit` trimmed with a note; a manager's portfolio only for
  showcase CIKs (Berkshire Hathaway is one), at most 10 positions.
- Usual rate limits and plan limits apply.

## MCP and chat

- MCP tools `search_managers`, `manager_portfolio`, `fund_activity`.
- Chat answers "what did Berkshire buy last quarter", "most bought stocks by funds" with the rows,
  each linked to its 13F, and the disclaimer; "who sold Apple" links to the company's existing
  holders view and uses the same split guard.

## Gate before release

- A dry run of 10 managers' portfolios and both activity lists, then a hand-check of 30 random
  positions against the 13F information table XML (shares and value per class after amendment
  precedence, the change against the quarter before), including a manager whose table has put
  and call rows (left out: shares only), an amended 13F-HR/A, an unmatched position's name as
  filed, one reviewed split between quarters and one detected possible split, one
  `value_scale_suspect` filing, and one pre-2023 filing if any are loaded. At most 1 wrong. The
  count of `value_scale_suspect` filings per quarter is reported with the dry run. The issuer-name table is a
  data load of its own: dry run, then 30 names hand-checked against the filings.
- R-2: p95 under 500 ms for search, a large portfolio (Berkshire, Vanguard, including
  `sort=change` on Vanguard's 3,000+ positions) and the activity list.
