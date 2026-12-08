# P2-16 Form 25: which class of securities left the exchange

Status: **contract** (2026-12-08). Built against the 14,600 Form 25 filings in the database.

A Form 25 removes **one or more classes of securities** from listing on an exchange. It often
removes a note issue, a warrant or a preferred series while the common stock stays listed, so a
Form 25 alone never says a company was delisted. This names the class from the filing itself.

## Where it shows

Every delisting event (`type: "sec.delisting"`) gains a `security` object:

- in `/v1/companies/{cik}/overview` → `events[]` (and the public overview) and in
  `/v1/public/events` (each event item has `security`, `null` for every other event type);
- in `/v1/companies/{cik}/timeline`: the `sec.delisting` item's `details.security`, and its
  `title` names the classes (below).

`/v1/events` (the live feed) is unchanged: an event enters it when the filing is detected,
before the class is read.

### `GET /v1/companies/{cik}/form25` (AV-15)

A company's Form 25 notices, newest first, with the same `security` object. Parameters: `as_of`
(filed by that date), `limit` (1–200, default 50), `offset`. 404 for an unknown company; a company
with none returns `data: []`. Also the MCP tool `company_form25`.

```json
{"cik": "0000320193",
 "data": [{"accession_number": "0001354457-26-001062", "form_type": "25-NSE",
           "filing_date": "2026-11-09",
           "source_url": "https://www.sec.gov/Archives/edgar/data/320193/000135445726001062/0001354457-26-001062-index.html",
           "security": {"description": "Senior Notes Due 2026", "classes": ["debt"],
                        "security_class": "debt", "reason": null,
                        "exchange": "Nasdaq Stock Market LLC",
                        "rule_provision": "17 CFR 240.12d2-2(a)(2)"}}],
 "meta": {"limit": 3, "offset": 0, "has_more": true},
 "notes": ["A Form 25 removes one or more classes of securities from an exchange; ..."]}
```

Apple's response (`limit` 3; one row shown), the route's example in `/openapi.json`.

```json
{"type": "sec.delisting", "label": "A class of securities removed from listing on an exchange (Form 25)",
 "short_label": "Form 25 listing removal", "date": "2026-12-07", "form_type": "25-NSE",
 "filing_url": "https://www.sec.gov/Archives/edgar/data/1844862/000135445726001146/0001354457-26-001146-index.html",
 "security": {
   "description": "Warrants expiring 12/8/2026",
   "classes": ["warrants"],
   "security_class": "warrants",
   "reason": null,
   "exchange": "Nasdaq Stock Market LLC",
   "rule_provision": "17 CFR 240.12d2-2(a)(2)"}}
```

## Fields

- `description`: the filing's own words, unchanged (the 25-NSE's "description of class of
  securities"; on an issuer's Form 25, the text set above the caption "(Description of class of
  securities)"). At most 1,000 characters. `null` when the filing has none to read.
- `classes`: every class the description names, in the order it names them, from this list:

  | class | what it covers |
  |---|---|
  | `common` | common stock or shares, ordinary shares, common units and limited partnership units, shares or units of beneficial interest (not a fund), voting shares |
  | `preferred` | preferred stock, shares or units, preference shares, and depositary shares that represent preferred stock |
  | `depositary` | American (or global) depositary shares or receipts |
  | `debt` | notes, debentures, bonds, exchange-traded notes (ETNs) |
  | `warrants` | warrants |
  | `rights` | rights (subscription rights, stock purchase rights) |
  | `units` | units (typically a SPAC unit: a share plus part of a warrant) |
  | `fund` | an ETF's or other fund's shares |

  `[]` when no class is named.
- `security_class`: the class when the filing names exactly one; otherwise `null`, with `reason`.
- `reason`: `null` when `security_class` is set; otherwise one of:
  - `several_classes`: more than one class (see `classes`);
  - `not_named`: a description these rules cannot name (for example "7.50% Capital Securities");
  - `no_description`: the document was read but has no description of the class;
  - `paper`: a paper filing (before 2006), with no electronic document;
  - `missing`: the document is not in the SEC Archives;
  - `not_read`: filed since the last daily read (it is read the next day).
- `exchange`: the exchange named in a 25-NSE (`null` on an issuer's Form 25, where it is
  part of the issuer line, not a field).
- `rule_provision`: the 25-NSE's Rule 12d2-2 provision, as filed. `null` on an issuer's Form
  25 (a checkbox there). Not interpreted.

## Rules

- The class is read only from the description, by fixed rules, never guessed. Words that
  describe a class just named ("each consisting of one share and one-half of one warrant",
  "each representing four common shares", "exercisable for one share of common stock") are
  not read as further classes: such a unit is `units`, an ADS is `depositary`, a warrant is
  `warrants`.
- A part naming an ETF or fund is `fund`, whatever else its name says ("High Yield Bond ETF").
- Information about what the filing says, not about the company's other securities. A Form 25
  for `debt` does not mean the common stock left the exchange.

## Source and coverage

- Form 25-NSE (exchange-filed, XML since 2006) and Form 25 (issuer-filed, HTML or text), with
  their amendments: about 14,600 filings, each read once through the SEC client.
- A daily step reads the Form 25s filed since the last run (the connections job).
- Gate: 30 random filings checked against the documents, at most 1 wrong (record in
  provenance-review/2026-12-08/).
