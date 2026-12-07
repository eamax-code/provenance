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

## Second sources (AV-7 follow-ups, 7 Dec)

Each split also carries two fields, each `null` when not found:

- **`announced`:** the 8-K that first announced the split, quoted.
  - It is the earliest 8-K of the company filed from 120 days before the effective date to 5 days after it whose main document names the split (its ratio and "split").
  - A sentence that calls the split previously announced does not count; that filing reports the split rather than announcing it.
  - Found for 76 of 105 splits.
- **`xbrl`:** the company's own tagged ratio (`StockholdersEquityNoteStockSplitConversionRatio1`), dated within 60 days of the effective date, with its filing.
  - `ratio_value` is the value as tagged. `agrees` is `direct` (the factor, new per old, within 0.5% for rounded reverse ratios such as 0.14286) or `inverted` (old per new).
  - Found for 52 of 105, and all 52 agree directly. Not every filer tags it.
- **Under `as_of`:** each is shown only if filed by that date.
- **How the fields are built:** scripts/split_second_sources.py, with every SEC request through SecClient, writes them into app/data/splits_reviewed.csv.
- **Gate:**
  - The first dry run found two rules wrong: rounding, and three 8-Ks that called the split "previously announced". Both were fixed before the write.
  - Then 30 random entries (15 announcements, 15 XBRL ratios) were checked against the documents: 30 ok.
  - Record: provenance-review/2026-12-07/av7f_gate.txt.

The calendar has listed splits (`kinds=split`) since AV-9.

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
