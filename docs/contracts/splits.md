# AV-7 Stock splits

`GET /v1/companies/{cik}/splits[?as_of=YYYY-MM-DD]`

Each forward or reverse stock split, as the company's own filing states it, quoted, with that
filing. For adjusting your own price or share data.

## Response

```json
{"cik": "0001045810", "as_of": null,
 "data": [
   {"ratio": "10:1", "numerator": 10, "denominator": 1, "kind": "forward",
    "effective_date": "2024-06-07", "effective_precision": "day",
    "disclosed": {"form": "10-K", "filed_date": "2025-02-26",
                  "accession_number": "0001045810-25-000023",
                  "evidence": "In May 2024, we announced a ten-for-one stock split",
                  "source_url": "https://www.sec.gov/Archives/edgar/data/1045810/…-index.html"},
    "derived": false}],
 "notes": ["…"], "notes_detail": ["…"]}
```

- `ratio` is new:old shares. `numerator` is the new shares and `denominator` the old ones
  (`1:7` is a one-for-seven reverse split). `kind` is `forward` or `reverse`.
- `effective_date` is as precise as the filing states it: a day, or a month (`2025-02`), with
  `effective_precision` saying which.
- `disclosed` is the filing the split was read in (a 10-K, 10-Q, 8-K, S-1, F-1, 20-F or 424B4),
  with the words quoted (`evidence`; several quotations keep their quotation marks). It is
  not always the 8-K that first announced the split.
- Newest first. `as_of` shows only splits disclosed by that date (the filing above). A split that
  took effect before `as_of` but was disclosed later is not shown.
- `format=csv` works.

## Source and coverage

The reviewed split list (app/data/splits_reviewed.csv: 105 splits, 62 reverse), each read in the
company's own filing. It is the same list the statements, dividends, 13F activity and `/shares`
use for their split basis, so the split this endpoint gives is the one those figures are adjusted
for. A split not yet in the list is not shown, and `/shares` marks figures before an unexplained
jump `unknown`. A reverse split proposed as a range (between 1-for-5 and 1-for-20) is never
listed until a filing gives the ratio.

Not yet: the XBRL ratio (`StockholdersEquityNoteStockSplitConversionRatio1`) as a second source,
the announcement 8-K beside the disclosing filing, and `kinds=split` in the calendar.

## Gate (2026-12-06)

30 splits (15 reverse, 15 forward, random): the quoted words are in the documents of the
recorded accession and give its ratio and date. 30 ok, 0 wrong
(provenance-review/2026-12-06/av7_gate.txt). NVIDIA's 10:1 (2024) and Apple's 4:1 (2020) are
present (tests). Each split's accession was added to the list (`accession`). 102 matched one
stored filing by company, form and date. Two had two 8-Ks that day, so the one whose exhibit
holds the quote was chosen (INNOVATE, Ashford Hospitality Trust). Alphabet's FY2022 10-K came from
EDGAR's filing list. Two quotations were made verbatim: Hydrofarm's had a paraphrase in it, and
Fastenal's 2019 one said "a two-for-one stock split" where the filing says "the two-for-one stock
splits in both 2019 and 2011".
