# Leadership: who holds a role, and the 8-K news (K-02b)

Served as `leadership` on `GET /v1/companies/{cik}/overview`, and as the roles of
`GET /v1/companies/{cik}/insiders` and the company graph's insiders layer.

## One rule for roles in force

A role (officer, director, 10% owner) is in force by the knowledge graph's own rule
(`leadership.roles_in_force`, which runs the graph's plain-view code; docs/contracts/graph.md):

- a Form 3, 4 or 5 filed by the date shows it, and the last one showing it is within two years;
- an original Form 4 or 5 ticking "no longer subject to Section 16" ends every role there;
- the 8-K ends of G-1d part 2 end it: a successor named to the title (R1), a role change to a
  non-officer role (R2), not standing for re-election, at the annual meeting a 5.07 reports (R3);
- a later filing showing the role reopens it.

Roles end only by these filings rules. **8-K departure and retirement news does not end a role
here** (the graph's departure path is off until ticket G-1d-dep passes its census): an
announcement in `people[].events` may be more recent than the roles shown. Read the linked filing.
The company page, the insiders list and the graph agree on every role in force (a test and a scan
of the 40 showcase companies, difference 0).

## Fields (breaking change, 11 Dec 2026)

`people[]`, one per person named in an 8-K item 5.02 since `since`:
- `current`: any of the matched reporting owner's roles is in force; null when the person matches
  no reporting owner.
- `roles[]` (new): `role` (officer_of, director_of, ten_pct_owner_of), `in_force`, `title` (the
  officer title on the latest Form 3/4/5 showing it), `since` and `last_seen` (the first and latest
  Form 3/4/5 showing it), `ended` (null while in force; otherwise `{to, ended_on, to_basis,
  citation}`, the graph history's end: `to` is the day the filings first showed the end, `ended_on`
  the date a filing states when earlier, `to_basis` filing, no_longer_subject or
  two_years_without_filing).
- `events[]`: the 8-K announcements as filed (filing date, `accession_number` (new), change and
  label, role, effective as written, the item text excerpt, verified, link).
- **Removed:** `status` (appointed, departed, leaving, in office) and `leaving_on`. No status is
  derived from 8-K news until ticket G-1d-dep passes.

`current_leadership.ceo`, `.cfo`, `.chair`: from roles in force only. The CEO and CFO are the
officers whose Form 3/4/5 officer title names the role; the chair is an officer or director whose
officer title or other text ("Chairman of the Board") names it. A title naming the role for a
business unit or another entity does not ("CEO CIB", "CFO, Consumer Banking", "Chairman of Fund";
K-02c, 18 Dec): the words after the role must be another title, the board, or the issuer's own name
or ticker ("Chairman & CEO", "President and CEO of NCLH"). When more than one person in force
has the title, the one whose filing showing it is the most recent wins. `basis` is always
"Form 3/4/5"; `since` is the first filing showing the title, `filing_date` and `source_url` the
latest. An 8-K appointment is news (`people[].events`) until the appointee's Form 3 is filed.
Known limitation: one value per role, so co-CEOs show as one (ticket).

A title naming the person the filer serves does not name the role either ("Exec. Advisor to CEO",
"Office of the CEO", "Chief of Staff to the Chairman & CEO"; launch fix, 22 Dec).

`withheld` (additive, launch fix, 22 Dec): `{"ceo" | "cfo" | "chair": {"reason", "filing_date",
"source_url"}}`, `{}` when nothing is withheld. A slot is null with an entry here when an 8-K item
5.02 filed after the person's last Form 3/4/5 naming the role reports a change in that role: the
person leaving it (`departure_filed`) or another person appointed to it (`appointment_filed`),
read from the 8-K's own sentences, never from a model; a change whose stated effective date is
still ahead does not count. `filing_date` and `source_url` are that 8-K's (sec.gov/Archives).
A CEO or CFO slot is also withheld (`officer_title_dropped`) when the person's latest Form 3/4/5
at the company, filed after their last one naming the role, no longer marks them an officer (never
the chair, who may file as a director); `filing_date` and `source_url` are then that Form's.
Nothing says who holds the role now: the page reads "Not confirmed: an 8-K filed <date> reports a
change in this role", or "Not confirmed: the latest Form 4, filed <date>, no longer names an
officer role". The 8-K decisions live in the `leadership_withheld` table, read on every request: seeded from the
reviewed app/data/leadership_withheld.csv (the C1 census read data to 7 Dec 2026) and rebuilt once
a UTC day by the poller (F-038) with the same rule on current data, reading each 8-K's item 5.02
text from filing_sections or `leadership_8k_text`. A company with an 8-K whose text no source holds
keeps its rows as they were (counted and logged); every other company is rebuilt. The whole night's
refresh is refused, every row kept, only when a row's 8-K text that existed is gone, when a row
would drop without a reason (a newer titled form, or the 8-K no longer reading as a change), or when
the share of new 8-Ks without text jumps (above 10%, or above twice the last 7 runs', once at least
3 lack text). A later departure is therefore withheld after the next nightly refresh that can read
its filing. A withhold also lapses by itself when the person files a newer Form 3/4/5 naming the
role.

`/v1/companies/{cik}/insiders`: `current` (and the default list, without `former`) is any role in
force by the same rule, not "a filing within two years". The role flags stay as filed on the
latest filing; `other_companies` keeps its own reading.
