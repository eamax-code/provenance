# P1-13 IPO pipeline: pages, filters and the featured deal

`GET /v1/public/ipos/pipeline?limit=&offset=&stage=&blank_check=&days=&lockup_within_days=`
(keyless; per-address public limit)

The /ipos/ page loaded the whole pipeline (212 KB for 200 rows), then the featured deal in a
second request. The 200-row cap also hid part of the window: 93 of 293 active companies on the dev
data. Now the pipeline pages through the whole active window, and the first page brings the
featured deal.

| Parameter | Values | Default |
|---|---|---|
| `limit`, `offset` | 1–200, 0–10,000 | 200, 0 |
| `stage` | confidential, filed, amended, effective, listing, priced, withdrawn | all |
| `blank_check` | `false` leaves blank-check companies out, `true` keeps only them | both |
| `days`, `lockup_within_days` | as before: the active window (120 days) or lock-ups ending within 180 | 120 |

- **`counts`:** stage counts for the whole window, whatever the filters, so the stage chips don't change while paging.
- **`total` and `meta`:** `total` is the length of the filtered list, and `meta` is `{limit, offset, has_more}`. Rows are newest activity first, as before.
- **`featured`:** on the first page only (`offset` 0). It is the deal the page opens on, the same body as `/v1/public/ipos/{cik}` with each term's evidence.
  - The pick: the largest priced deal in the window by gross proceeds, blank-check companies aside. This was the page's own rule, now made once on the server.
  - It is `null` when the window has no priced deal with a final price.
- The default stays 200 so nothing breaks; the page asks for `limit=25`. On the dev data a 25-row first page is 36 KB (26 KB of rows and 10 KB for the featured deal), against 222 KB before. Every one of the 293 companies can be reached by paging.
- 422 for `limit` over 200 or an unknown `stage`.
