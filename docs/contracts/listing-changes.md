# P1-12 Listing changes: "ISIN changed" and "Moved venue"

A share consolidation, a new holding company or a move between markets shows up in the venue files
as a delisting and a new listing a few days apart. On the listings page the pair read as two
corporate events. Each listing event now says when it is one half of such a change.

On `GET /v1/markets/events` and `GET /v1/public/listings/events`, each event may carry `change`.
The field is derived at read time; nothing is stored:

```json
"change": {"kind": "isin_changed", "match": "lei", "derived": true,
           "from": {"isin": "FR0010641449", "mic": "ALXP", "event_date": "2026-11-20"},
           "to": {"isin": "FR001401BA75", "mic": "ALXP", "event_date": "2026-11-23"}}
```

Both events of a pair carry the same `change`. `from` is the delisted line and `to` the new one.
The UI shows the pair once: "ISIN changed" (old to new), or "Moved from EXGM to MTAA".

## Rules (app/services/markets/pairs.py)

A delisting and a new listing (or IPO) of the same instrument type, dated at most 5 days apart in
either order, pair when one of these holds:

| kind | match | when |
|---|---|---|
| `moved_venue` | `isin` | the same ISIN on a different venue |
| `isin_changed` | `lei` | a different ISIN, the same issuer LEI (a consolidation, a re-registration) |
| `isin_changed` | `name` | a different ISIN, the same issuer name, the LEIs differing or missing (a new holding company keeps the name, not the LEI) |

- **Pair once:** each event pairs at most once. Same-ISIN matches come first, then LEI, then name; then the same venue, then the nearest date. An issuer on two venues pairs each venue's old line with its own new line.
- **Not paired:** the same line delisted and relisted; a different class (a preferred share against an ordinary one); dates more than 5 days apart; a plain exit such as a takeover or a cancellation.
- **Date gap:** the venue files date a delisting by the file it left, so a Friday delisting and a Monday listing are one change.
- **Partners off the page:** a partner outside the page or the filter is still found. Pairing looks at every delisting and listing within 10 days of the page's events.

## Gate (2026-12-07)

The population is small: 28 delistings and 58 new listings. So every pair and every unpaired delisting was checked.
- **Pairs:** 8 found, 8 consistent with the issuer's or exchange's own notices (consolidations, IG Group's Jersey holding company, Intred's move to Euronext STAR Milan, Fandango's FCA notice). Wrong: 0.
- **Unpaired delistings:** 20, none with a missed partner. Spot-checked exits: Harworth, Everyman, Covestro, and AustriaCard's offer lines.
- **Record:** provenance-review/2026-12-07/p112_gate.txt.
