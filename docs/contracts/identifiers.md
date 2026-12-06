# AV-1 Company identifiers: a ticker, ISIN or LEI wherever a CIK is taken

Every API route that takes a company CIK also takes a ticker, an ISIN or an LEI. The identifier is
resolved to the CIK before the route runs, and before the demo key's showcase check.

## Where

- Path: `/v1/companies/{cik}/…`, `/v1/public/companies/{cik}/…`, `/v1/public/ipos/{cik}`. The
  parameter keeps its name `{cik}`; nothing about the URL shape changes.
- Query: `cik=` and `ciks=` (comma-separated) on the cross-company endpoints (events, calendar,
  exports, filing search, insider screener).
- Not: `/v1/managers/{cik}` (a 13F filer's CIK, not a company identifier) and the site's
  `/companies/{cik}` pages (digits only).

## What is accepted (in this order)

| Form | Examples | `matched_by` |
|---|---|---|
| CIK | `320193`, `0000320193`, `CIK320193` | `cik` |
| LEI (ISO 17442, check digits verified) | `HWUPKR0MPOU8FGXBT394` | `lei` |
| ISIN (ISO 6166, check digit verified) | `DE0007164600`; a US or Canadian ISIN | `isin` |
| Ticker, any case; `.` `-` `/` are one class separator | `AAPL`, `brk.b`, `BRK-B`, `BRK/A` | `ticker` |
| A former ticker (only when no company has it now) | `FB` (with `as_of=2021-06-01`) | `former_ticker` |

- A current ticker wins over a former one. With `as_of`, a former ticker resolves only inside the
  dates it was used.
- Share classes: `BRK.A` and `BRK.B` resolve to the one CIK.
- A US or Canadian ISIN resolves through the security identifier it embeds; that identifier and the
  ISIN itself are never returned (`resolved.input` is `null` for them).
- Anything that is not shaped like one of these (`ab!c`) reaches the route unchanged and gets the
  route's own 422.

## Response

Success: the route's normal response, plus

- header `X-Resolved-CIK: 0000320193` on every response to a resolved request;
- on a JSON object body, a top-level `resolved`:

```json
"resolved": {"input": "AAPL", "cik": "0000320193", "name": "Apple Inc.", "matched_by": "ticker"}
```

A request whose path already holds a CIK carries neither (nothing was resolved).

Ambiguous (two companies have the ticker now): `409`, nothing is picked.

```json
{"error": {"code": "ambiguous_company", "message": "TWIN matches 2 companies; use a CIK.",
  "request_id": "req_…",
  "candidates": [
    {"cik": "0002999801", "name": "Twin One Corp", "ticker": "TWIN", "exchange": "NYSE", "active": true},
    {"cik": "0002999802", "name": "Twin Two Corp", "ticker": "TWIN", "exchange": null, "active": true}]}}
```

A former ticker used by more than one company: the same, with `active: false`, `former_ticker`
and `until` on each candidate.

Unknown: `404 company_not_found` with up to five `suggestions` ({cik, name, ticker, exchange}) from
the name search, never `403 demo_scope`.

## For the playground (ui question 4)

The demo key reads the listing endpoints. A pair that reaches a showcase company:
ISIN `GB00BMTS0Z37` (a JPMorgan Chase & Co instrument listed in London) and issuer LEI
`8I5DZWZKVSZI1NUHU748`; both resolve to CIK `0000019617`.

## Gate (2026-12-06)

30 tickers (15 chosen: AAPL, msft, BRK.B, BRK-A, brk/b, GOOG, GOOGL, META, NVDA, TSM, BABA, JPM, XOM,
KO, SAP; 15 drawn at random from the SEC's company_tickers_exchange.json, seed 20261206, preferred
classes included) resolved against the stored data and checked against that file: 0 wrong. `FB`
with `as_of=2021-06-01` resolves to Meta. Record: provenance-review/2026-12-06/av1_ticker_gate.txt.
