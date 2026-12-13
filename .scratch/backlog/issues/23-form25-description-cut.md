# 23: Keep a Form 25's whole class description

**What to build:** store the description as filed, without the 1,000-character cut (`form25.MAX_DESCRIPTION`), or keep the cut for display and match on the whole text.

**Why:** 3 Form 25s exceed 1,000 characters. Public Storage's (0000876661-23-000658) stops mid-word after its Series O preferred, so its later series and notes are never named (G-1g census, 14 Dec; ui's reading).

**Blocked by:** nothing.

**Status:** open (PM, 14 Dec 2026)

- [ ] Find why the cut exists (the column is Text) and remove or move it
- [ ] Reload the three; test with a description over 1,000 characters
- [ ] docs/contracts/form25.md and graph.md: drop the stated limit
