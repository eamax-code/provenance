# AV-5 Reported earnings

`GET /v1/companies/{cik}/earnings[?period=quarterly|annual][&limit=8][&as_of=YYYY-MM-DD]`

Each period's diluted EPS and revenue as the company reported them, and the 8-K Item 2.02
earnings release that first stated them, with when EDGAR accepted it (before, during or after
market hours). Reported figures only: no estimate, consensus, surprise or beat/miss exists anywhere
in the response.

- `period`: `quarterly` (default) or `annual`. `limit`: 1–40 periods, newest first (default 8).
- `as_of`: only what had been filed by that date. A release filed later, or a restatement filed
  later, is not shown.
- Ticker or CIK in `{cik}`, as on every company route. `format=csv` works.

## Response

```json
{"cik": "0000320193", "period": "quarterly", "as_of": null, "currency": "USD",
 "data": [
   {"period_label": "Q1 FY2026", "period_start": "2025-09-28", "period_end": "2025-12-27",
    "calendar_period": "2025-Q4",
    "release": {"form": "8-K", "items": ["2.02", "9.01"], "filed_date": "2026-01-29",
                "accepted_at": "2026-01-29T21:30:33Z", "time_of_day": "post-market",
                "time_basis": "8-K acceptance time vs 09:30-16:00 America/New_York",
                "matched": true, "accession_number": "…",
                "source_url": "https://www.sec.gov/Archives/edgar/data/320193/…"},
    "eps_diluted": {"value": 2.84, "unit": "USD/shares", "first_reported": true,
                    "stated_as": "per share", "evidence": "Diluted earnings per share $ 2.84",
                    "release_url": "https://www.sec.gov/Archives/…/ex99.htm"},
    "eps_diluted_filed": {"value": 2.84, "unit": "USD/shares", "form": "10-Q",
                          "filed_date": "2026-01-30", "accession_number": "…",
                          "source_url": "https://www.sec.gov/Archives/…",
                          "restated_later": false},
    "revenue": {"value": 143756000000.0, "unit": "USD", "first_reported": false, "form": "10-Q",
                "accession_number": "…", "source_url": "https://www.sec.gov/Archives/…"},
    "derived": false}],
 "labels": {"disclaimer": "Reported figures only. No estimates or surprise. Not investment advice."},
 "notes": ["…"], "notes_detail": ["…"]}
```

## Fields

- **Periods** are the ones the company filed a diluted EPS for, as filed (never derived). A
  fourth quarter appears only where the company reported it as its own quarter; most report only
  the full year in the 10-K, and a Q4 worked out as the year less three quarters is never given
  here (`period=annual` has the year).
- **release**: the earnings release (8-K or 8-K/A with Item 2.02).
  - `matched: true`: a line in that release states the period's first-filed diluted EPS (else its
    revenue) to the cent (first_reported), for the same period start and end. The full year that
    ends on the quarter's last day is another period: its line never stands for the quarter.
  - `matched: false`: no release line matched; the release is the earliest Item 2.02 8-K filed
    after the period ended, no later than the 10-Q or 10-K and within 130 days. It has no release
    figure.
  - `null`: no such 8-K.
  - `accepted_at` is EDGAR's acceptance time (UTC). `time_of_day` compares it with 09:30–16:00 New
    York time: `pre-market` before 09:30, `post-market` from 16:00, else `during-market`. The press
    release can reach the wire minutes earlier, which `time_basis` says. Weekends and holidays are
    not treated differently.
- **eps_diluted**: the release's own figure, only where `matched` found it (GAAP diluted, never an
  adjusted or non-GAAP figure), with the line it was read from (`evidence`) and the exhibit's link.
  `null` otherwise.
- **eps_diluted_filed**: the figure in the latest 10-Q or 10-K for the period (as of `as_of`).
  `restated_later: true` when a later filing changed it from the first-filed figure; the release
  figure then shows the original, so both are visible side by side.
- **revenue**: the latest filed figure; `first_reported` says whether the release stated it.
- Every link is a sec.gov/Archives document.

## Gate (2026-12-06)

30 random companies with a release-stated EPS since 2024, one random period with a release each
(22 matched, 8 not): EDGAR's printed acceptance time equals ours in 30 of 30. Every release EPS
appears in its exhibit and equals the first-filed figure (one restated later: Alnylam Q2 FY2025,
-0.51 then -0.55). 30 ok, 0 wrong (provenance-review/2026-12-06/av5_gate.txt). The first run gave
Ingram Micro's Q4 FY2024 as 1.18, the full year's release line, instead of the quarter's 0.36
(av5_gate_run1.txt); release lines are now matched on period start and end and on the value.
