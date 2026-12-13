# 24: Placeholder trading symbols on covers

**What to build:** treat a cover `TradingSymbol` that is a placeholder (a CIK-like "ck0000731288", and any similar pattern found by a scan) as no symbol, so the class is keyed by its title.

**Why:** PACCAR's covers tag "ck0000731288" on its Series O medium-term notes and later on its Series P notes. The symbol keys both as one class, so the Series P notes take over the Series O class's node and history (G-1g census, 14 Dec; ui flagged the placeholder).

**Blocked by:** nothing.

**Status:** open (PM, 14 Dec 2026)

- [ ] Scan the cover rows for placeholder patterns; list them with counts
- [ ] `cover_securities`: a placeholder symbol is no symbol; tests seen failing
- [ ] docs/contracts/graph.md: one line on placeholder symbols
