# Public (keyless) routes: additions of 6 December 2026

These routes are keyless and cached for 90 seconds (P1-11). This page covers only what was added
on 6 December. The rest is in the OpenAPI schema.

## `GET /v1/public/companies`: Explorer card trend (PM 6 Dec)

Each showcase row adds filed figures only, each with its fiscal year, period end and filing. They
come from the statements' fiscal years (the same cells as the company page and
`overview?view=compact`).

- `revenue_history`: up to five fiscal years of revenue, oldest first, as
  `{fiscal_year, period_end, value, unit, form, filed_date, accession_number, source_url}`. Its
  last entry is the year of `latest_annual_revenue`.
- `revenue_prior_year`: the fiscal year before the latest (the same shape), only when it is the
  year just before (330–400 days earlier); else `null`.
- `revenue_yoy_pct`: the latest year's revenue against `revenue_prior_year`, %, one decimal (just
  the number); `null` without a prior year.
- `operating_margin`: operating income / revenue for the latest year of `revenue_history`, with
  `formula` and `inputs` (accession numbers). It is `null` when that year does not report both: a
  margin from an older year is never shown beside the latest revenue (Berkshire's last is FY2012).
- `latest_filing.form_label`: the plain form name the overview uses ("Insider trade report
  (Form 4)").

Size: 18.5 KB for the six showcase companies (the limit is about 40 KB). Check (2026-12-06): for
all six, the history's last year equals `latest_annual_revenue`, which is selected separately. The
24 FY2021–FY2024 revenues equal the companies' reported figures.

## `GET /v1/public/coverage`

- `search_sections` (P1-5): what `/v1/search/filings` can find, in the same shape as its own
  coverage (section, items, forms, sections, companies, first and last filed).
- `notes_detail` (P1-16): `metrics_note` in plain words for readers (audience `reader`). The
  original `metrics_note`, which names the fields, follows as a `developer` note. `metrics_note`
  itself is unchanged.
