# P1-9 Keyless company stub and company sitemaps

`GET /v1/public/companies/{cik_or_ticker}/stub`

Who any company in the data is and its latest filings, without a key, so a company page never
dead-ends (20,587 companies have filings; the showcase has a handful). Stored data only, never an
SEC request. No figure from the facts: financial data needs a key.

## Response

```json
{"cik": "0001825452", "name": "Onfolio Holdings, Inc", "legal_name": "Onfolio Holdings, Inc",
 "tickers": ["ONFO", "ONFOP", "ONFOW"], "exchanges": ["Nasdaq", "OTC", "Nasdaq"],
 "sic": {"code": "7374", "label": "Services-Computer Processing & Data Preparation"},
 "state_of_incorporation": "DE", "fiscal_year_end": "1231",
 "former_names": [{"name": "Onfolio Holdings Inc", "from": "2020-11-24", "to": "2021-03-12"},
                  {"name": "Onfolio Holdings, Inc.", "from": "2020-09-23", "to": "2020-09-23"}],
 "filings": [{"form": "PRE 14A", "form_label": "Preliminary proxy statement (PRE 14A)",
              "filed_date": "2026-12-01", "accession_number": "0001213900-26-125085",
              "source_url": "https://www.sec.gov/Archives/edgar/data/1825452/000121390026125085/0001213900-26-125085-index.html"}],
 "showcase": false,
 "notes": ["Identity and filings as the SEC lists them. Financial figures need an API key (the demo key covers the showcase companies)."]}
```

- `{cik_or_ticker}`: a CIK, or a ticker, ISIN or LEI. The identifier middleware (AV-1) resolves
  it, and the body then carries `resolved` {input, cik, name, matched_by}. When a CIK was given,
  `resolved` is left out.
- `name` is the display name; `legal_name` is the SEC's conformed name.
- `tickers` and `exchanges` are as the SEC lists them, possibly empty. `exchanges` runs parallel
  to `tickers` (one entry per ticker, so it can repeat: ONFO and ONFOW both on Nasdaq).
- `sic` is `null` when there's no SIC code. `fiscal_year_end` is MMDD.
- `former_names` comes from the SEC's list, with `from` and `to` when given, latest first.
- `filings`: the latest 10, newest first. Each `source_url` is the filing's sec.gov/Archives
  index, and `form_label` is the overview's plain name.
- `showcase`: `true` means the company also has the full public page (`/v1/public/companies/{cik}`
  and its `/overview`).
- Errors:
  - An unknown CIK is a real `404 company_not_found`.
  - An unknown ticker, or a number that isn't a CIK, is the middleware's 404.
  - More than one match is the middleware's 409 with candidates.
  - A malformed CIK is a 422.
- Limits: the per-address public limit (60 a minute; `429` with `Retry-After`) and the 90-second
  public cache (`Cache-Control: public, max-age`), as for every `/v1/public` route.
- Model: `CompanyStub` (`app/schemas/public.py`), the route's response model (DX-4).

## Company sitemaps

- `/sitemap-companies.xml`: a sitemap index naming `/sitemaps/companies-{n}.xml`.
- `/sitemaps/companies-{n}.xml`: up to 50,000 company pages each, the sitemaps.org limit. Every
  company with at least one filing is listed, ordered by CIK, as `{base}/companies/{cik}`, the
  same form as the showcase entries in `/sitemap.xml`. A file past the last one is a 404.
- `{base}` is `PUBLIC_BASE_URL`. In production it is always that, never the request's host.
- `robots.txt` names both `/sitemap.xml` and `/sitemap-companies.xml`. `/sitemap.xml` itself is
  unchanged.
- Today: 20,587 companies, in one file (1.2 MB).

## For the stub page (ui)

`/companies/{cik}` serves the full page for showcase companies. For every other company, the page
reads this stub and shows identity, former names and the latest filings, with a call to get a key
for figures.

## The stub page's head (server-rendered)

`/companies/{cik}` for a company outside the showcase that has at least one filing is
indexable, with its own head from stored identity and no figures:
- title: "<Name> (<TICKER>): SEC filings and company identity · Provenance", without the ticker
  part when there is none;
- description: "<Name> (SEC CIK …, <SIC label>, incorporated in <ST>). Latest filing:
  <form label>, <date>. SEC filings, each linked.", at most 160 characters;
- canonical `{base}/companies/{cik}`, an Open Graph title, and Organization JSON-LD with no
  Dataset.

A company with no filing keeps the generic head marked noindex, and it isn't in the sitemap.
