# API contracts for the 24 Nov window

Status: **contract** (2026-11-24, for provenance-ui). One file per endpoint. A published contract
changes only additively (`docs/api-versioning.md`); a field marked *provisional* may still be
renamed before it is built, and ui is told when it is.

| File | Endpoint | Ticket |
|---|---|---|
| [executive-pay.md](executive-pay.md) | `GET /v1/companies/{cik}/executive-pay` | D-10 |
| [insider-plans.md](insider-plans.md) | `GET /v1/companies/{cik}/insider-plans` | D-11, D-12 |
| [comment-letters.md](comment-letters.md) | `GET /v1/companies/{cik}/comment-letters` | D-13 |
| [corporate-tree.md](corporate-tree.md) | `GET /v1/companies/{cik}/corporate-tree` | D-14 |
| [changes.md](changes.md) | `GET /v1/filings/{accession}/changes`, `GET /v1/companies/{cik}/changes` | X-14 |
| [calendar.md](calendar.md) | `GET /v1/companies/{cik}/calendar`, `GET /v1/watchlists/{id}/calendar` | X-15 |
| [filing-search.md](filing-search.md) | `GET /v1/search/filings` | Q-01 |
| [insider-screener.md](insider-screener.md) | `GET /v1/insider-transactions` | Q-03 |
| [managers.md](managers.md) | `GET /v1/managers`, `/v1/managers/{cik}`, `/v1/managers/activity` | Q-02 |
| [dividends.md](dividends.md) | `GET /v1/companies/{cik}/dividends` | Q-04 |
| [activists.md](activists.md) | `GET /v1/companies/{cik}/activists`, `GET /v1/activists` | Q-07 |
| [fund-holders.md](fund-holders.md) | `GET /v1/companies/{cik}/fund-holders` | Q-05 |
| [valuation-inputs.md](valuation-inputs.md) | `GET /v1/companies/{cik}/valuation-inputs` (contract) | P-01b |
| [earnings.md](earnings.md) | `GET /v1/companies/{cik}/earnings` | AV-5 |
| [shares.md](shares.md) | `GET /v1/companies/{cik}/shares` | AV-6 |
| [splits.md](splits.md) | `GET /v1/companies/{cik}/splits` | AV-7 |
| [overview-compact.md](overview-compact.md) | `GET /v1/companies/{cik}/overview?view=compact` | AV-8 |
| [public.md](public.md) | `/v1/public/companies` trend fields, `/v1/public/coverage` | PM 6 Dec |
| [company-stub.md](company-stub.md) | `GET /v1/public/companies/{cik}/stub`, `/sitemap-companies.xml` | P1-9 |
| [market-calendar.md](market-calendar.md) | `GET /v1/calendar/market`, `/v1/calendar/market.ics` | AV-9, P2-3 |
| [search-v2.md](search-v2.md) | `GET /v1/companies/search?view=compact&scope=` | AV-10 |
| [ipo-pipeline-paging.md](ipo-pipeline-paging.md) | `GET /v1/public/ipos/pipeline` pages, filters, `featured` | P1-13 |
| [keys.md](keys.md) | `/v1/account` keys, `/v1/developer/api-keys`, `/v1/developer/profile`: no key material | PM 18 Dec |
| [listing-changes.md](listing-changes.md) | `change` on `/v1/markets/events` and `/v1/public/listings/events` | P1-12 |
| [screen-columns.md](screen-columns.md) | `GET /v1/facts/screen?columns=` | P1-17 |
| [nonprofits.md](nonprofits.md) | `/v1/nonprofits*`, `/v1/charities*` (behind `NONPROFITS_ENABLED`) | NP-4 |
| [billing.md](billing.md) | `/v1/account/billing`, `/checkout`, `/portal`; `POST /v1/billing/webhooks/{provider}` | Payments stage 1 |
| [mcp-auth.md](mcp-auth.md) | OAuth 2.1 for `/mcp`: `/.well-known/*`, `/oauth/*`, `/account/upgrade`, 401/403 on `/mcp` | Payments stage 1 |

Typed responses (DX-4, from 6 Dec): an endpoint whose 200 response is documented in the OpenAPI
by a model (`app/schemas/fundamentals.py`, `app/schemas/documented.py`) returns that shape.
- The models forbid undeclared keys. Every response a test gets from such a route is validated
  against its model (`tests/integration/_documented_check.py`), and
  `test_zz_documented_coverage.py` fails when a documented route was never validated against a
  real response.
- In the drafted models (`documented.py`, drafted from real responses then reviewed), a key that
  is always present is required, but any scalar value may be null: a value seen only filled in
  is not promised non-null.
- A CSV takes its header from the model, so an empty table keeps its columns.
- An OpenAPI example is only ever a real response that validates against its schema, never a
  synthetic one.

Common to all, as for the Explorer endpoints (`docs/api-contracts-explorer.md`):
- `X-API-Key` is required. One request is one metered unit. The demo key works on the showcase
  companies only (`403 demo_scope` elsewhere) and gets at most 10 rows on any list (`data`, and the named lists `plans`, `proposed_sales`,
  `threads`, `parents`, `children`, `subsidiaries`; a `total` beside a list still counts every
  row, and `notes` says the list was trimmed). D-L1 (2026-11-25): a larger `limit` is trimmed on
  every endpoint, never refused (no `403 demo_limit` any more): the first page only, `has_more`
  false, `next_offset` null, `meta.limit` the cap. Every chat table for the demo key shows at most 10 rows, with `total` counting every row and
  a note ("Showing 10 of N. … The demo key shows at most 10 rows.").
- **`notes_detail` (N-01, 2026-11-25).** Beside `notes` (unchanged: a list of strings) on
  dividends, fails-to-deliver, `/v1/facts/screen`, the insider screener, managers (all three)
  and sections: the same notes in the same order, each `{"text", "audience"}`. `reader`:
  for people reading the figures (coverage, caveats, disclaimers, why a figure is missing);
  `developer`: documents fields or parameters (what a field holds, when it is null, how rows
  are chosen). Show `reader` notes; leave `developer` notes to the API docs. The audience is
  set where each note is written, never read from its wording. Other endpoints' notes are
  all for readers until they gain `notes_detail`.
- Errors use the standard envelope: `404 company_not_found`, `422 invalid_parameter`, and `429`
  with `Retry-After`.
- `as_of` (an ISO date) is accepted wherever it is listed. Only data filed by that date is used,
  with no look-ahead, and the response echoes it (`null` when absent).
- Every value links to its filing: `source_url` is a sec.gov/Archives document or index page.
  Responses never carry a source API URL, `first_detected_at`, `source_updated_at` or a CUSIP.
  GLEIF is named as the source but not linked.
- Derived values say `derived: true` and give their `basis`.
- Insider, plan, Form 144 and pay responses carry
  `labels.disclaimer = "Information, not signals. Not investment advice."`.
- Responses are read from stored data only: nothing is fetched from the SEC on a read.
