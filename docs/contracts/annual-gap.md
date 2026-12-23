# An annual report filed whose figures are not in SEC's data feed (F-051, 23 Dec 2026)

Served as `latest_annual_not_in_feed` on `GET /v1/companies/{cik}/overview` (and the public
overview): `{form, period_end, filed_at, archives_url}` or null.

Set when the company's latest original annual report (20-F or 40-F, by filing date; with
`as_of`, filed by that date) covers a fiscal year ending after the latest annual revenue, net income
or total assets held, and none of those three came from that filing. SEC's companyfacts takes in a
filing's statement figures only once SEC has processed its XBRL; on 23 Dec 2026 Toyota's 20-F of
10 Jun 2026 and TSMC's of 16 Apr 2026 had only their cover facts there (about 280 annual filers,
most of them 20-F and 40-F filers). Null for a company with none of the three figures at all. 10-K filers are not covered at launch
(PM, 23 Dec): for a 10-K without those figures the feed may not be the reason.

When set, the overview's first note says the latest annual report's figures are not yet in SEC's
data feed (instead of "missing values mean no mappable figure was filed"); the page reads "The
annual report for <period> was filed on <date>; its figures are not yet in SEC's data feed", with
the link. No figure is guessed or read from the document (reading the filing's own XBRL: TODO,
post-launch).
