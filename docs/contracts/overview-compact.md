# AV-8 Compact overview (Key statistics)

`GET /v1/companies/{cik}/overview?view=compact[&fields=a,b,c][&as_of=]`

About thirty filed figures in one call: flat values a spreadsheet or app reads directly, and one
cited row per field for the provenance card. `view=full` (the default) is unchanged. No market
figure ever: no price, market cap, P/E, yield or beta (`not_provided` says so, with the reason).

## Response

```json
{"cik": "0000320193", "ticker": "AAPL", "name": "Apple Inc.", "view": "compact", "as_of": null,
 "reporting_currency": "USD", "fiscal_year_end": "0927",
 "latest_fiscal_year": {"label": "FY2026", "period_end": "2026-09-26"},
 "revenue": 478834000000.0, "operating_margin": 33.0, "revenue_ttm": 478834000000.0, "…": "…",
 "rows": [
   {"field": "revenue", "label": "Revenue", "basis": "FY", "value": 478834000000.0, "unit": "USD",
    "period_label": "FY2026", "period_end": "2026-09-26", "yoy_pct": 15.1, "stale": false,
    "derived": false, "form": "10-K", "filed_date": "2026-11-03",
    "accession_number": "0000320193-26-000026", "source_url": "https://www.sec.gov/Archives/…"},
   {"field": "operating_margin", "label": "Operating margin", "basis": "FY", "value": 33.0,
    "unit": "%", "period_label": "FY2026", "period_end": "2026-09-26", "stale": false,
    "derived": true, "formula": "Operating income / Revenue", "inputs": ["0000320193-26-000026"],
    "form": "10-K", "filed_date": "2026-11-03", "accession_number": "…", "source_url": "…"}],
 "not_provided": ["price", "market_cap", "pe_ratio", "ev_to_ebitda", "dividend_yield", "beta",
                  "analyst_target"],
 "not_provided_reason": "Needs a market price or analyst data, …", "notes": […],
 "notes_detail": […]}
```

- The flat value of each field equals its row's `value`. A field with no figure is absent from both
  (never zero).
- In a row, a key with nothing to say is left out (`yoy_pct` when there is no prior year, `formula`
  and `inputs` on a reported figure).
- `format=csv` writes the rows (one per field, with the filing columns).

## Fields (ui questions 5–9)

| Group | Fields | Basis |
|---|---|---|
| Income | `revenue`, `gross_profit`, `operating_income`, `net_income`, `eps_diluted` | FY |
| Cash | `operating_cash_flow`, `capex`, `free_cash_flow` (derived), `share_repurchases` (buybacks), `dividends_paid` | FY |
| Balance | `total_assets`, `stockholders_equity`, `long_term_debt`, `cash_and_equivalents` | FY |
| Margins and returns (derived) | `gross_margin`, `operating_margin`, `net_margin`, `return_on_assets`, `return_on_equity`, `debt_to_equity`, `current_ratio`, `book_value_per_share` | FY |
| Trailing twelve months | `revenue_ttm`, `operating_income_ttm`, `net_income_ttm`, `ebitda_ttm` (derived), `operating_cash_flow_ttm`, `capex_ttm` | TTM |
| Per share and shares | `dividends_per_share` (FY, declared), `shares_outstanding` (cover count) | FY / cover |

- **FY**: the latest of the company's own fiscal years that reports the field (the same years as
  the statements and the page), as filed; `yoy_pct` is the change from the fiscal year just before
  it (330–400 days earlier), else absent.
- **Derived ratios** use both inputs from one fiscal year (`formula`, `inputs` = the accession
  numbers); a ratio with no fiscal year holding both inputs is absent.
- **TTM** follows valuation-inputs: the sum of the last four quarters, blank when one is missing
  (never estimated); `form`/`filed_date`/`accession_number` cite the latest reported quarter, and
  `inputs` lists the four quarters' accessions.
- **stale**: `true` when the field's fiscal year is older than `latest_fiscal_year` (Berkshire's
  operating income, last reported for FY2012, comes with `period_label: "FY2012"` and
  `stale: true`). The page shows "last reported FY2012" without a date rule of its own.
- `fields=` returns only those fields (values and rows); an unknown name is 422
  `invalid_parameter` (`param: "fields"`) with "did you mean" suggestions. `fields` without
  `view=compact` is 422.

## Size

About 14 KB for a company with every field (each row carries its own Archives link, so a CSV row
always has its source); `fields=` trims it.

## Gate (2026-12-06)

30 random companies: every fiscal-year cell (330) equals the stored fact of its period, unit and
filing (0 differ; provenance-review/2026-12-06/av8_gate.txt). One random cell per company against
the printed filing: 28 confirmed, 1 consistent, 1 not found, 0 contradicted (av8_printed.txt).
