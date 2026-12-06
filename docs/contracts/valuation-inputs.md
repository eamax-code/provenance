# P-01b Valuation inputs (filed figures for a price the reader types)

Status: **contract, approved** (PM, 2026-12-01, with additions A-C), for ui; built after ui's fund-holders commit. Spec:
`docs/plan-competitive.md` §4. Fields marked *provisional* may still be renamed before the build.

There is no market price anywhere in Provenance. This endpoint returns only figures from the
company's own filings, each with its concept, period and filing link, so that the page can compute
multiples in the browser from a price the reader types. **The API never accepts, stores or returns
a price, and never returns a multiple.** MCP and chat may return these inputs, never a price or a
multiple computed from one.

## `GET /v1/companies/{cik}/valuation-inputs?as_of=`

| Parameter | Values | Default |
|---|---|---|
| `as_of` | ISO date: only filings made by then (no look-ahead) | none (today) |

The figures in the example are illustrative, not Apple's.

```json
{
  "cik": "0000320193",
  "as_of": null,
  "currency": "USD",
  "share_basis": "single",
  "share_basis_reason": null,
  "sector_basis": null,
  "inputs": {
    "shares_outstanding": {
      "value": 14776353000.0, "unit": "shares", "currency": null,
      "period": {"start": null, "end": "2026-10-23", "label": "cover date 2026-10-23"},
      "concept": "dei:EntityCommonStockSharesOutstanding", "derived": false,
      "formula": null, "inputs": [],
      "filing": {"form": "10-K", "filed_date": "2026-10-31", "accession_number": "0000320193-26-000105",
                 "source_url": "https://www.sec.gov/Archives/edgar/data/320193/000032019326000105/0000320193-26-000105-index.html"},
      "reason": null
    },
    "revenue_ttm": {
      "value": 416161000000.0, "unit": "USD", "currency": "USD",
      "period": {"start": "2025-09-28", "end": "2026-09-26", "label": "TTM to 2026-09-26"},
      "concept": "us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax", "derived": true,
      "formula": "sum of the last 4 quarters",
      "inputs": [{"period_start": "2025-09-28", "period_end": "2025-12-27", "value": 124300000000.0,
                  "derived": false, "accession_number": "...", "source_url": "https://www.sec.gov/Archives/..."},
                 "... 3 more; a Q4 not reported is derived as the fiscal year minus nine months, derived true"],
      "filing": {"form": "10-K", "...": "the latest input's filing"},
      "reason": null
    },
    "eps_diluted": {"value": null, "...": "...", "reason": "split_since_period"}
  },
  "notes": ["Figures from the company's filings, as filed. Not market data. Not investment advice."],
  "notes_detail": [{"text": "...", "audience": "reader"}]
}
```

### Every input

`value` (null when blank), `unit` (`USD`-style currency code, `shares`, or currency per share such as
`USD/share`), `currency` (the currency, null for shares), `period` (`start`, `end`, `label`),
`concept` (the as-filed concept with its taxonomy prefix), `derived` (true for TTM sums and the
two sums below), `formula` (null unless derived), `inputs` (the quarters or parts it is made of,
each with its own filing link), `filing` (the filing of the figure, or of its latest input:
form, filed date, accession, sec.gov/Archives index link), `reason` (null, or why it is blank).

### The inputs

| Key | What | Rule |
|---|---|---|
| `shares_outstanding` | dei:EntityCommonStockSharesOutstanding, the latest cover page | as filed, at its cover date; null for `multi_class` (the cover gives one count per class); null with reason `stale` when a later 10-K or 10-Q cover was read whose count we do not hold, its `filing` naming that filing ("A newer filing (10-Q, filed <date>) gives a later share count than the one we hold; see its cover."); not when that cover was filed the same day, or its own count equals the one held |
| `revenue_ttm` | revenue | TTM: sum of the last 4 quarters |
| `net_income_ttm` | us-gaap:NetIncomeLoss (attributable to the parent) | TTM. *Changed from the stub's `net_income_common_ttm`:* income available to common stockholders is a different concept that is not loaded; NetIncomeLoss is before preferred dividends, which a note says |
| `eps_diluted` | diluted EPS of the latest fiscal year, as filed | *Changed from the stub's `eps_diluted_ttm`:* EPS is not additive across quarters and is never derived, so it is the fiscal year's own figure (`period.label` "FY2026"), blank when that year ended more than 15 months ago. ui labels the output with the period: "P/E (FY2026 EPS)" |
| `operating_cash_flow_ttm` | operating cash flow | TTM |
| `capex_ttm` | payments for property, plant and equipment | TTM; **positive as filed** (a payment), so FCF = OCF − capex |
| `depreciation_amortization_ttm` | D&A | TTM |
| `operating_income_ttm` | operating income | TTM |
| `ebitda_ttm` | operating income + D&A | derived from the two TTM figures above, both required; `inputs` lists them |
| `total_equity` | stockholders' equity (parent) | the latest balance |
| `total_debt` | long-term debt + its current portion | derived; the latest balance of each, same date. Short-term borrowings and commercial paper are not included (a developer note says so) |
| `cash` | cash and cash equivalents | the latest balance |
| `dividends_per_share` | dividends declared per share in the latest fiscal year, as filed | *Changed from the stub's `dividends_per_share_ttm`:* per-share figures are never summed or derived (the share basis can change between quarters); blank, reason `none_declared`, when the year's filings declare none; its `period` is then that fiscal year's (the EPS year), so the page can say "in FY2025". ui labels the output "Dividend yield (FY2026)" |

**TTM** is the existing derived-quarter rule (`app/services/ttm.py`): the last four consecutive
quarters, each the latest filed figure for its quarter, a Q4 not reported derived as the fiscal
year minus nine months (marked `derived` in `inputs`), all in one unit, the latest ending within 15
months of today (or `as_of`). Additive currency flows only. A missing quarter blanks the TTM; it is
never estimated. **Balances** are the latest period-end figure within 15 months.

**Revenue (R-01, mapping 1.6.1).** Revenue is the total line of the company's own income
statement: the single total-labelled revenue line on its latest 10-K (NextEra's "OPERATING
REVENUES", JPMorgan's "Total net revenue"), in every filing that gives it (a filing's own
statement line first; in a filing without statement data, not where that tag is a part below
another revenue line). For banks, revenue is net of interest expense, as the income statement shows
it. A TTM whose quarters are two revenue lines (contract revenue beside operating revenues) is
blank with `reason: "mixed_concept"`, unless the two tags give the same value (within half a
percent) for a period the company reported under both: then they are one line renamed.

**Currency.** `currency` is the company's reporting currency (D-04: the currency its latest
annual report presents its statements in). Where one period is also given in a convenience
translation (Mango Financial's USD beside its HKD; NetEase's USD beside its RMB), the reported
currency's figure is the input, never the translation (P-01d). An input in another currency is
blank with `reason: "mixed_currency"`; currencies are never combined or converted. A `single` or
`multi_class` company reporting in a currency other than USD (Enbridge, Canadian Pacific Kansas
City, Canopy Growth in CAD) has every currency input blank with `reason: "not_usd"` and `currency`
set: the price is entered in US dollars. Reader text: "Figures reported in CAD; entering a price in
CAD is not supported yet." The share count stays. Foreign issuers get no multiples anyway.

### `share_basis` (PM, 1 Dec)

- `single`: one class of common stock (a single cover-page share count).
- `multi_class`: the company reports shares per class. Read from the cover of its latest 10-K or
  10-Q (the filing's own cover report, `cover_share_classes`): two or more common classes with a
  non-zero count (preferred stock, depositary shares and notes on the cover are not classes),
  even when the filer also tags a total (reason "the cover lists N classes"). Where that cover
  has not been read, the fallbacks: more than one common-class CUSIP with a real 13F
  following (holders at least max(5, 10% of the largest class's) in the latest 13F quarter), or a
  periodic filer whose cover count is given per class only. Alphabet, Meta and Berkshire are
  `multi_class`; a cover listing one class is `single`, whatever 13F shows.

  A cover makes a company `single` only when it shows that there is one class: it names the
  class and gives the other classes at zero (Class A outstanding, Class B 0), or its one count is
  plain common stock. A cover with only one total, or with a count for one lettered class alone,
  does not decide: some filers tag only that while the printed cover lists more classes (Hartman
  vREIT XXI tags one total and prints Class A, S, I and T; Longeveron tags Class B and prints Class
  A beside it). Those companies follow the rules above, which may leave them `multi_class`: the
  safe side, since a per-share figure is never shown for `multi_class`. Any class with a non-zero
  count is a class, however small (IREN's 2 Class B shares).
- `foreign_issuer`: the latest annual report is a 20-F or 40-F.

`share_basis_reason` says which (developer text). Erring toward `multi_class` is deliberate: a
false `multi_class` only blanks outputs, a false `single` would give wrong multiples. Only CUSIPs
present in the latest 13F quarter count as classes (a CUSIP replaced in a reorganisation is not a
second class). A periodic filer with no cover count in 15 months and only one class mapped is
`single` with `shares_outstanding` blank, reason `no_cover_count` (a late or incomplete cover, not
several classes).

### `sector_basis` (PM addition A)

`"financial"` when the SIC code is 6000-6411 or 6500-6799, except 6798 (REITs, for which
EV-based measures are meaningful); otherwise `null`. Banks, brokers and insurers carry debt and
deposits as operating items, so ui blanks EV, EV/EBITDA, EV/Revenue and FCF yield with "Not
meaningful for banks and insurers". The inputs are still returned. Every input is returned in every case; ui leaves
the per-share outputs blank for `multi_class` and `foreign_issuer` with its approved copy.

### Reasons (`reason`)

`quarter_missing` (a TTM without four consecutive quarters), `not_reported` (no filed figure in 15
months), `stale` (the latest figure ended more than 15 months ago; for `shares_outstanding`, also
a newer cover read whose count is not in the facts, named in `filing`), `mixed_currency`,
`unit_doubtful` (the figure's quality flag), `split_since_period` (a reviewed share split took effect
after the per-share figure's period, so it is on the old basis: EPS and dividends per share),
`mixed_concept` (a TTM summing two revenue definitions), `not_usd` (a single or multi-class company reporting in another currency), `none_declared` (dividends), `per_class` (`shares_outstanding` for `multi_class`), `parts_missing`
(`ebitda_ttm` or `total_debt` without both parts), `no_cover_count` (`shares_outstanding` for a
single-class filer whose cover gives no count in 15 months).

### Notes

- reader: "Figures from the company's filings, as filed. Not market data. Not investment advice."
- reader: "TTM figures add the last four quarters; a quarter not reported blanks them."
- developer: "net_income_ttm is NetIncomeLoss, attributable to the parent and before preferred
  dividends."
- reader (PM): "Debt here is long-term debt and its current portion; short-term borrowings and
  commercial paper are not included, so enterprise value may be understated."
- developer: "capex is positive as filed (a payment)."

## Errors and access

As the other company endpoints: `404 company_not_found`, `422` on `as_of`, readers' keys, the demo
key on the showcase companies. A company with no filed figures: `200` with every input blank and its
reason. Never a `price` parameter: one sent is ignored, and the access log records the path with
any `price` query parameter removed (PM addition C; a test checks the log line).

## Gate (before the endpoint ships)

30 random companies, every input hand-checked against its filing, at most 1 wrong. The 30 include,
on purpose (PM addition B): a bank and an insurer (`sector_basis` financial), a `multi_class`, a
`foreign_issuer`, a split year, a 52/53-week year, a loss maker, a non-USD reporter and a company
with a missing quarter, plus `single` companies. The build record also gives how many companies
each `multi_class` clause flags alone, with 10 random from each.
