# P1-17 Screen columns: one request for the screener table

`GET /v1/facts/screen?metric=&year=&columns=a,b,c` (the rest as before)

The Explorer screener sent one `/v1/facts/screen` per extra column and matched rows by CIK. A
column only had values for companies in its own top 200, so many cells read "—". Now one request
brings each row's extra metrics.

- **`columns`:** up to 5 metrics, either stored or derived (`operating_margin`, …). A column equal to `metric` is left out.
- **On each row:** `columns` is `{metric: cell | null}`. A cell is exactly the row that metric's own screen gives the same company, for the same year, period and quarter, `as_of` and `include_inactive`.
  - The cell's fields: value, unit, currency, period_start, period_end, fiscal_year, form_type, filed_date, accession_number, source_tag, source_url, quality_status, mapping_version, derived and registrant_cik.
  - `null` means the company has no figure for that metric in the window.
- **Units:** each column uses its metric's default unit; `unit` applies to `metric` only.
- **Predecessors:** a row listed under a successor (K-05) takes the columns its filer reported, as that metric's screen would list them.
- **Errors:** 422 with `param: columns` for an unknown metric or more than 5.

## Check (2026-12-07, dev data)

Revenue for calendar 2025, top 200, with 5 columns:
- **Cells:** 391 equal to the column's own screen, 0 different. 470 more cells were filled that the old top-200 column requests left blank.
- **Speed:** one request took 2.7 s, against 24 s for the five column screens; point in time, 19 s against 156 s.
- **Record:** provenance-review/2026-12-07/p117_check.txt.
