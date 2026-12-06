# AV-3 CSV: any API table as CSV

`format=csv` (or `Accept: text/csv`) on any `GET /v1/…` endpoint whose response is a table returns
that table as CSV (`text/csv; charset=utf-8`, `Content-Disposition: attachment;
filename="<path>.csv"`). `format=json` is the default; any other value is `422 invalid_parameter`
with `param: "format"`.

- **The table** is the response's list: `data`, else `rows`, `hits`, `items`, `results`,
  `events`, `positions` (the first present). The CSV has the same rows as the JSON, after the
  demo key's 10-row cap.
- **Statements** (`/v1/companies/{cik}/statements/{statement}`) are written long: one row per
  cell, so each value keeps its own filing. Columns: the row's `metric`, `label`, `unit_kind`, …,
  then the cell's `period_label` (the column), `value`, `unit`, `period_start`, `period_end`,
  `form_type`, `filed_date`, `accession_number`, `source_url`, `source_tag`, `quality_status`,
  `derived`, … (a row field that the cell also has is prefixed `row_`).
- **Nested objects** flatten with `__` (`filing__source_url`); a list of plain values joins with
  `; `; a list of objects is written as JSON in its cell. `true`/`false` for booleans, empty for
  null.
- **Never in a CSV**: `cusip`, `first_detected_at`, `source_updated_at`, `fetched_at`, whatever an
  endpoint returns.
- **No table** (a single object such as an overview): `422 csv_not_available`, never JSON in
  place of the CSV asked for. An error is returned as JSON, as without `format`.
- **Exports** (`/v1/exports/*`) write their own CSV and are unchanged.
- Notes and disclaimers are not in the CSV; they stay in the JSON response.
- Spreadsheets: a CIK is written as text with its leading zeros (`0000320193`); a spreadsheet may
  read it as a number unless the column is imported as text.
