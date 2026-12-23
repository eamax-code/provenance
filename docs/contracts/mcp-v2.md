# AV-15 MCP v2: toolsets, `company` by any identifier, structured results

Status: **contract** (2026-12-08). The MCP server at `POST /mcp` (JSON-RPC 2.0, Streamable HTTP,
an OAuth access token (see [mcp-auth.md](mcp-auth.md)), or the API key in `X-API-Key` or
`Authorization: Bearer`, else the demo key).

## Toolsets

`tools/list` lists the **core** toolset unless the connection asks for more. Every tool can be
called by name whether it is listed or not.

| toolset | tools |
|---|---|
| `core` (default) | search_companies, company_overview, get_figures, company_statements, list_filings, company_timeline |
| `financials` | company_profile, company_dividends, company_segments, company_earnings, company_shares, company_splits, rank_companies |
| `ownership` | company_connections, insider_transactions, institutional_ownership, company_fund_holders, screen_insider_trades, insider_plans, search_managers, manager_portfolio, fund_activity, company_activists, activist_stakes, executive_pay, corporate_tree |
| `filings` | filing_changes, filing_section, search_filings, comment_letters, company_form25, company_fails_to_deliver, private_raises |
| `events` | recent_events, listing_events, company_calendar, market_calendar, companies_going_public |

- Choose toolsets with the URL, `/mcp?toolsets=core,ownership` (or `all`), or the header
  `X-MCP-Toolsets: core,ownership`. Names are case-insensitive; unknown names are ignored, and
  none known means the default.
- `list_toolsets` (always listed, no arguments) returns
  `{"toolsets": [{"name", "description", "tools": [...], "enabled": bool}], "enabled": [...], "how": "..."}`.
- The default `tools/list` is 7,681 characters, about 1,900 tokens (under 2,600 even at 3
  characters a token). A test fails it above 9,000 characters. With `all`: 39 tools, 45,470
  characters.

## The `company` argument

- Every tool about one company takes `company`: a CIK (`320193`), a ticker (`AAPL`, `BRK.B`),
  an ISIN or an LEI, resolved as the REST API resolves it (AV-1). An ambiguous ticker returns
  the candidates as an error result.
- `cik`, the v1 argument, is still accepted with the same meaning.
- `manager_portfolio` is about a 13F manager, not a company: it keeps `cik`, the manager's CIK.
- Filters that name a company (`search_filings`, `screen_insider_trades`, `recent_events`,
  `private_raises`, `filing_changes`) take `company` the same way.

## Results

- A successful call returns `content` (one `text` item, the JSON) and `structuredContent`, the
  same object parsed. `isError: true` results have text only.
- Each tool in `tools/list` has an `outputSchema`, made from its REST route's documented (DX-4)
  model: the top-level fields and their JSON types (`["string","null"]` where a field can be
  null). The full nested schema is the route's in `/openapi.json`. `company_overview` (always
  the compact view) allows further top-level keys: each figure asked for, with its value.
- Company tools add `resolved_from` to the result, saying what `company` resolved to:
  - by ticker, ISIN or LEI: `{"input": "aapl", "cik": "0000320193", "name": "Apple Inc.", "matched_by": "ticker"}`
    (`matched_by`: `ticker`, `former_ticker`, `isin` or `lei`), the REST API's `resolved`
    object, which the MCP result moves here;
  - by CIK: `{"input": "320193", "cik": "0000320193", "matched_by": "cik"}` (no name).
- A result over 60,000 characters is shortened as before and carries `truncated`.
- `serverInfo.version` in `initialize` is the API's version (settings).

## New tools

| tool | route | arguments |
|---|---|---|
| `company_earnings` | `/v1/companies/{cik}/earnings` | company, period (quarterly, annual), limit, as_of |
| `company_shares` | `/v1/companies/{cik}/shares` | company, period, from, as_of |
| `company_splits` | `/v1/companies/{cik}/splits` | company, as_of |
| `market_calendar` | `/v1/calendar/market` | from, to (at most 92 days), kinds, limit |
| `company_form25` | `/v1/companies/{cik}/form25` (new, docs/contracts/form25.md) | company, as_of, limit |

Announcements (AV-14) and dividend events (AV-17) get their tools when their routes land.

## Tests

`tests/integration/test_mcp_v2.py`: every tool is in exactly one toolset and is called; each
result's `structuredContent` equals its text and matches its `outputSchema`, and validates as its
route's documented model (35 tools on fixture data; `company_segments`, `filing_changes` and
`filing_section`, which the fixtures hold no data for, on their route's documented example, a real
response).
