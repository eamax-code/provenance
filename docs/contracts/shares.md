# AV-6 Share counts

`GET /v1/companies/{cik}/shares[?period=quarterly|annual][&from=YYYY-MM-DD][&as_of=YYYY-MM-DD]`

A company's share counts over time, each with the filing it was read from: the cover count of
every 10-K and 10-Q (dated at the cover date), each period's weighted average basic and diluted
shares, and the share classes on the latest cover. Every figure is as first filed and never
adjusted; each says which share basis it is on.

- `period`: the weighted figures' periods, `quarterly` (default) or `annual`. Cover counts are
  given either way.
- `from`: only figures dated from that day. `as_of`: only what had been filed by that date, and
  the share basis of that date.
- Ticker or CIK in `{cik}`. `format=csv` writes the `data` rows.

## Response

```json
{"cik": "0001045810", "period": "quarterly", "as_of": null, "share_basis": "single",
 "latest_cover_classes": null,
 "data": [
   {"date": "2026-08-21", "kind": "cover", "shares": 24100000000.0, "form": "10-Q",
    "filed_date": "2026-08-26", "accession_number": "…", "source_url": "https://www.sec.gov/Archives/…",
    "split_basis": "current"},
   {"date": "2026-07-26", "kind": "weighted", "period_label": "Q2 FY2027",
    "period_start": "2026-04-27", "basic": 24190000000.0, "diluted": 24285000000.0, "form": "10-Q",
    "filed_date": "2026-08-26", "accession_number": "…", "source_url": "…",
    "restated_later": false, "split_basis": "current"},
   {"date": "2023-08-18", "kind": "cover", "shares": 2470000000.0, "form": "10-Q", "…": "…",
    "split_basis": "pre_split", "splits_since": ["10:1"], "factor_to_current": 10.0}],
 "splits": [{"ratio": "4:1", "effective_date": "2021-07-19"},
            {"ratio": "10:1", "effective_date": "2024-06-07"}],
 "notes": ["…"], "notes_detail": ["…"]}
```

## Rows

- **cover**: dei `EntityCommonStockSharesOutstanding` from each 10-K or 10-Q cover, at its cover
  date (after the period end). A company that gives its cover count per class has none here (the
  SEC's company facts drop the classes); see `latest_cover_classes`.
- **weighted**: us-gaap weighted average basic and diluted shares for the period, as the period's
  own filing first stated them. `restated_later: true` when a later filing changed them (a split
  restates them); the first figure is kept. When basic and diluted come from different filings,
  `diluted_accession_number` and `diluted_source_url` cite the diluted one.
- A fourth quarter appears only where the company reported it as its own quarter. A company that
  reports weighted shares only for its fiscal years (a 20-F or 40-F filer) has none with
  `period=quarterly`, and a note says to use `period=annual`.

## split_basis

Splits are the reviewed list (app/data/splits_reviewed.csv, the same as the statements, dividends
and `/splits`), effective and disclosed by the reference date (today or `as_of`).

- `current`: on the share basis of the reference date.
- `pre_split`: from before the splits in `splits_since`; multiplying by `factor_to_current` puts
  it on the current basis (a 1:10 reverse split gives 0.1). A cover count is pre-split when its
  cover date is before the split; a weighted figure when its filing is (filings after a split
  restate earlier periods).
- `unknown`: either a split dated only to a month that holds the figure's date, or a change
  between consecutive figures that looks like a split (at least 1.9 times, within 10% of a whole
  ratio: the statements' rule) that no reviewed split explains. `possible_split` gives the two
  dates it falls between. This errs on the side of caution: a share issue that nearly doubles the
  count is also marked, never called current.

## latest_cover_classes

The classes on the latest 10-K or 10-Q cover with two or more classes (`null` for one class). The
cover report prints counts as the filer scaled them (Alphabet's in millions), so the classes are
given only when their sum, read at one scale (units, thousands or millions), is within 5% of the
weighted basic shares last filed by that cover's date for a period ending within 200 days of
it. `scale` names the scale and `checked_against` the figure. Otherwise `classes` is `null` with
a `reason` (Berkshire Hathaway: no recent weighted figure to check against).

`share_basis` is the valuation-inputs rule (`single`, `multi_class`, `foreign_issuer`).

## Gate (2026-12-06)

30 rows against the printed filing (provenance-review/2026-12-06/av6_gate.txt): Alphabet's and
Meta's cover classes, Alphabet, Meta and Berkshire rows, six companies with a reviewed split since
2022 (pre-split rows where they have them), and 19 random companies: 30 found, 0 not found. The
review found GeoVax's counts before an unreviewed reverse split marked current; `unknown` and
`possible_split` came from that.
