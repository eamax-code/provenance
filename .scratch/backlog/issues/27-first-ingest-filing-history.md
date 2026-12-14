# 27: A newly added heavy filer gets its filings history on first ingest

**What to build:** when `ingest_company` adds a company for the first time and its submissions `recent` block starts after 2021-01-01 with older pages listed in `filings.files`, run `filings_history.backfill` for it (since 2021-01-01, the same excluded forms), behind a setting, with its reads under the same SecClient.

**Why:** the 14 Dec backfill (scripts/backfill_filing_history.py) filled about 300 companies whose filings lists started in late 2025 (JPMorgan, Bank of America, Goldman Sachs). A heavy filer first ingested after launch would again show only its last ~1,000 filings (docs/data-rights.md).

**Blocked by:** nothing.

**Status:** open (PM, 14 Dec 2026)

- [ ] First-ingest hook and setting; a test where a fake company's page reaching 2021 is read once and its rows stay history (no notification, stream_status "skipped")
- [ ] docs/data-rights.md: drop "a company added later gets its recent block only"
