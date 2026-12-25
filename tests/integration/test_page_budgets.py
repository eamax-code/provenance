"""Page weight budgets and stale copy (design pass, 2026-11-22).

The heavy pages keep a compressed weight budget like the home page's 40 KB, set just above their
size when added: what the page itself ships (HTML, its own CSS and JS), not the shared shell or the
data it fetches. scripts/ui_checks/perf.mjs measures the full transfer and LCP in a throttled
browser; this test keeps the part that grows with code from creeping up unnoticed.

Counts in the copy (metrics, companies, figures) must come from data: a sentence like "the five
financial figures" went stale when coverage grew, so the words are banned outside the changelog.
"""

from __future__ import annotations

import gzip
import re
from pathlib import Path

SITE = Path(__file__).resolve().parents[2] / "site"

# page: (files it ships, budget in bytes compressed); measured 2026-11-22: company 24.8 KB,
# chat 22.6 KB, ipos 10.3 KB, shell 9.1 KB. The company page grew to 28.2 KB the same day with
# three agreed sections (13F ownership, successor registrants, segments); the sections below the
# first screens then moved to company-lower.js, loaded as they come near the screen, and the
# first-load budget went back to 28 KB. company-lower.js has its own budget, raised to 8 KB when the
# identity block (with the LEI match note) moved there from the first load (26.6 KB after), and to
# 8.5 KB with 13F share classes and ADRs (8.0 KB after trimming its comments), and to 9 KB with
# K-02b's
# roles from Forms 3/4/5 and how a role ended (11 Dec; 8.7 KB after trimming).
BUDGETS = {
    "company page": (
        [
            "companies/page/snapshot.html",
            "companies/page/page.css",
            "companies/page/page.js",
            "companies/page/company.js",
            "shell/seal.js",
        ],
        28_000,
    ),
    # the company seal (shell/seal.js, brand B-3, 24 Nov) is counted with each page that loads it
    # 9.0 KB with the leadership withheld line (23 Dec, PM-approved, pv signed off)
    # 10.0 KB (9,996) with the F-078/F-093 withheld-reason logic, PM 23 Dec (PM-approved, pv
    # signed off)
    "company page, lower sections (loaded later)": (["companies/page/company-lower.js"], 10_400),
    # the figure view (issue #10) left the first load on 24 Nov: page.js loads it on first open
    "company page, figure view (loaded on open)": (["companies/page/figure-view.js"], 5_500),
    # budget item 1 (8 Dec): the statements, events, filings and API panel, loaded once the first
    # screen is drawn: 4.5 KB
    "company page, middle sections (loaded after the first screen)": (
        ["companies/page/company-mid.js"],
        5_000,
    ),
    # AV-14 Announcements on the company page, loaded near the screen: 2.1 KB
    "company page, announcements (loaded near the screen)": (
        ["companies/page/announcements.js"],
        2_500,
    ),
    # G-3 (11 Dec): 2.1 KB, plus the SVG renderer and the layout worker on their own lines
    "company page, connections (loaded near the screen)": (
        ["companies/page/connections.js"],
        2_250,
    ),
    # chat: 25.3 KB on 23 Nov with C-01/C-02 (figure chips, how, hand-off); 27.3 KB on 24 Nov with
    # C-08
    # (CSV per table, a link per answer, a visible Copy), so the budget went to 28 KB
    # B-G1 (25 Nov): chat and ipos raised to their real first loads, app/app.css counted (no new
    # code): chat 41.0 KB with it, ipos 24.3 KB
    # UI-T1 (25 Nov): chat and ipos load app/base.css, a generated slice of app.css
    # (scripts/build_base_css.py): chat 30.8 KB, ipos 13.7 KB
    "chat": (["chat/index.html", "app/base.css", "chat.css", "chat.js"], 31_500),
    "ipos": (["ipos/index.html", "app/base.css", "ipos/ipos.css", "ipos/ipos.js"], 14_500),
    # the market calendar (P2-3, AV-9): week, month and list views, 13.4 KB at launch
    "calendar": (
        ["calendar/index.html", "app/base.css", "calendar/calendar.css", "calendar/calendar.js"],
        14_000,
    ),
    # the header search (UI-F), loaded on first use (its button or "/"): 3.0 KB
    "site search (loaded on use)": (["shell/search.js"], 3_300),
    # nonprofits (ticket 12, NP-4): search 10.1 KB and the profile 11.7 KB at launch
    "nonprofit search": (
        [
            "nonprofits/index.html",
            "app/base.css",
            "nonprofits/nonprofits.css",
            "nonprofits/nonprofits.js",
        ],
        11_000,
    ),
    "nonprofit profile": (
        [
            "nonprofits/org/index.html",
            "app/base.css",
            "nonprofits/nonprofits.css",
            "nonprofits/org.js",
        ],
        12_500,
    ),
    # the Explorer (/app/): its page, CSS and every script it loads except the shared shell. 133.4
    # KB on
    # 24 Nov after the window's new views (People, Calendar, What changed, letters and tree, What's
    # new,
    # private raises); the budget is that plus about 10% so it stops growing unnoticed. X-22 (24
    # Nov): the
    # connections graph (graph.js) loads only when Connections opens, so it left this first-load
    # list
    # (135.9 KB before, 121.2 KB after) for its own budget below.
    "explorer": (
        [
            "app/index.html",
            "app/app.css",
            "app/app.js",
            "prov-card.js",
            "app/people.js",
            "app/changes.js",
            "app/records.js",
            "app/whatsnew.js",
            "app/workspace.js",
            "shell/seal.js",
        ],
        113_600,
    ),  # P2-6: 97.1 KB after lazy views; 108.7 KB with Explorer part (b): Data status, the slim key
    # banner, plans and Form 144 under Ownership (23 Dec, PM-approved, pv signed off); 110.3 KB
    # (110,339) with the F-078/F-093 withheld-reason logic, PM 23 Dec (PM-approved, pv signed off)
    # P2-6 (6 Dec): the Explorer's views load on first use; their total when moved, plus about 10%
    "explorer views (lazy)": (
        [
            "app/console.js",
            "app/listings.js",
            "app/calendar.js",
            "app/raises.js",
            "app/screener.js",
            "app/watchlists.js",
        ],
        38_600,
    ),
    "explorer, connections graph (loaded when the tab opens)": (["app/graph.js"], 16_500),
    # Search inside filings (Q-01, 24 Nov): 9.2 KB when added
    # Q-09 (25 Nov): Read the whole section on Item 1A/7 hits
    "search": (["search/index.html", "search/search.css", "search/search.js"], 10_800),
    # budget item 1 (8 Dec): the hit renderer and the lines under the summary, loaded with the first
    # search: 1.8 KB
    "search hits (loaded with the first search)": (["search/search-hits.js"], 2_000),
    # Q-09 (25 Nov, PM-approved): a 10-K item as filed, 8.8 KB at launch
    # Q-09 + a11y: matches announced to screen readers (pre-launch checklist)
    "filing section": (
        ["filings/section.html", "filings/section.css", "filings/section.js"],
        9_400,
    ),
    # +150 for the footer photo's AVIF/WebP sources (P2-18, 6 Dec)
    "insiders": (["insiders/index.html", "insiders/insiders.css", "insiders/insiders.js"], 12_950),
    # Q-02 fund managers (25 Nov, PM-approved): about 8.8 KB and 10.5 KB gzipped at launch
    "managers": (["managers/index.html", "managers/managers.css", "managers/managers.js"], 10_000),
    # +150 for the footer photo's AVIF/WebP sources (P2-18, 6 Dec)
    "manager": (["managers/manager.html", "managers/managers.css", "managers/manager.js"], 11_150),
    # budget item 1 (8 Dec): the value chart, flags, notice-only block and sold-out table, loaded
    # with the request: 2.0 KB
    "manager parts (loaded with the request)": (["managers/manager-parts.js"], 2_300),
    # Q-04 dividends block, a shared lazy module (25 Nov): 4.1 KB gzipped at launch
    "dividends": (["app/dividends.js"], 5_000),
    # Q-07 activist stakes (25 Nov, PM-approved): the Explorer's lazy module 4.8 KB, the page 13.2
    # KB
    "activists module": (["app/activists.js"], 5_000),
    "activists": (
        [
            "activists/index.html",
            "activists/activists.css",
            "activists/activists.js",
            "app/activists.js",
        ],
        14_000,
    ),
    # Q-06 fails-to-deliver (25 Nov, PM-approved): the Explorer's lazy module, 4.4 KB gzipped
    "fails module": (["app/ftd.js"], 5_000),
    # P-01b value it at your price (1 Dec, PM-approved): the shared lazy module, 6.9 KB gzipped at
    # launch
    "valuation module": (["app/valuation.js"], 7_600),
    # Q-05 fund holders (1 Dec, PM-approved): the shared lazy module, 4.0 KB gzipped at launch
    "fund holders module": (["app/funds.js"], 4_500),
    # Key statistics on the company page (11b, AV-8), loaded only when shown: 2.1 KB
    # 2.7 KB once a 429, a server error or no answer is said under the heading (QA sweep, 23 Dec;
    # PM-approved, pv signed off)
    "key statistics module": (["companies/page/keystats.js"], 2_750),
    # Earnings, and Shares and splits on the company page (UI-C, AV-5..7), loaded only when shown:
    # 3.1 KB
    # 3.3 KB once Earnings and Shares and splits say a 429, a server error or no answer under
    # their headings (QA sweep, 23 Dec; PM-approved, pv signed off)
    "company history module": (["companies/page/history.js"], 3_350),
    # the brief (P2-1, in place of the Dossier layout), loaded only when someone downloads it: 2.5
    # KB
    "company brief (loaded on click)": (["companies/page/brief.js"], 2_800),
    # the company stub page (P1-9), loaded only when the public overview says not found or not
    # public: 2.2 KB
    "company stub page (loaded when not public)": (["companies/page/stub.js"], 2_600),
    # + chat hidden unless /v1/stats says features.chat (11 Dec): 10.6 KB; 10.9 KB with the Data
    # menu's three columns and every dropdown's scroll backstop (23 Dec, PM-approved, pv signed off)
    # 11.5 KB with the payments switches (data-when / data-unless from /v1/stats features) and the
    # sign-in pages' data-next return (23 Dec, PM-approved, pv signed off)
    "shell": (["shell/shell.css", "shell/shell.js"], 11_700),
    # the public pages' shared stylesheet (B-G1): 1.7 KB
    "public.css": (["public.css"], 2_000),
    # the Download CSV helper (P1-14, 6 Dec), loaded by search, ipos, managers and activists: 1.1 KB
    "csv helper": (["csv.js"], 1_300),
    # find a company by ticker or name (P1-5, 6 Dec): /companies/ and the search filter (pick mode):
    # 1.7 KB
    # 2.0 KB once a failed search says so instead of "no match" (QA sweep, 23 Dec; PM-approved, pv
    # signed off)
    "company search": (["company-search.js"], 2_120),
    # G-2 the knowledge graph (/graph/): the page, its controller and styles: 16.4 KB at launch;
    # declutter (PM, 10 Dec): 18.7 KB;
    # with the G-1b history strip (11 Dec): 23.3 KB. /graph/ is a feature page, its files loaded
    # only
    # there: 24.2 KB at fa64e26 after G-1g, Exhibit 21 and G-1f venues; raised to 26 KB (PM, 17
    # Dec),
    # split graph.js past that
    # 26.2 KB with the search box's Searching..., No matches and failure lines (QA F-074, F-075, 23
    # Dec; PM-approved, pv signed off)
    "graph page": (["graph/index.html", "graph/graph.css", "graph/graph.js"], 26_950),
    # site/trace/trace.js: the home hero's filing sheet (owner and PM, 22 Dec), loaded by dynamic
    # import() only after the home page has loaded and gone idle, and only with tr-on; it shares the
    # vendored three.js (site/vendor/three/0.187.0), counted on its own line below. 8.4 KB at
    # its first landing; 9.7 KB after the 22 Dec owner fixes: layout-anchored shots, row leaders,
    # the pairing readout (PM-approved, pv signed off). 10.5 KB with the F-145 hero fix (25 Dec;
    # PM-approved, pv signed off).
    "home hero filing sheet (lazy)": (["trace/trace.js"], 10_600),
    # its renderers and layout worker, each loaded on /graph/ only: SVG fallback 2.9 KB, worker
    # 2.0 KB at launch; SVG fallback 5.8 KB with the strip's unconfirmed line (11 Dec). The 3D
    # view (owner, 22 Dec) replaced gl.js, which nothing loads any more: fg3d.js and the vendored
    # stack it imports, fetched lazily on /graph/ only (three 0.178.0's official minified build
    # and the esbuild bundle of 3d-force-graph 1.79.1); 248.4 KB at landing, with the unused
    # ColorBrewer schemes stubbed out (QA F-055; PM-approved, pv signed off)
    "graph 3D (lazy, /graph/ only)": (
        [
            "graph/fg3d.js",
            "vendor/graph3d/1.79.1/graph3d.min.js",
            "vendor/three/0.178.0/three.module.min.js",
            "vendor/three/0.178.0/three.core.min.js",
        ],
        256_000,
    ),
    # 6.2 KB once it sized by kind only (QA F-054, 23 Dec; PM-approved, pv signed off)
    "graph, SVG fallback (loaded without WebGL)": (["graph/svg.js"], 6_400),
    "graph, layout worker": (["graph/layout.worker.js"], 2_300),
    # G-3 (11 Dec): 2.6 KB
    "graph model (shared by /graph/ and the company page)": (["graph/model.js"], 2_700),
    # three.js 0.187.0, the home hero's (trace.js) only since the 3D graph took 0.178.0 (22
    # Dec): the official unminified build (419 KB) until scripts/vendor_three.py writes the
    # minified one (PM, 10 Dec); this line then drops to the minified size
    "three.js, interim unminified (loaded by the home hero)": (
        ["vendor/three/0.187.0/three.module.js", "vendor/three/0.187.0/three.core.js"],
        425_000,
    ),
}


# lines every page loads, counted once on their own (B-G1)
SHARED = ("shell", "public.css", "csv helper", "company search")


def _first_load(page: str) -> set[str]:
    """Same-origin scripts and stylesheets a page's HTML loads on first load, as site paths."""
    from html.parser import HTMLParser
    from posixpath import dirname, join, normpath

    found: set[str] = set()
    base = "/" + dirname(page) + "/"

    class P(HTMLParser):
        def handle_starttag(self, tag, attrs):
            a = dict(attrs)
            ref = a.get("src") if tag == "script" else (
                a.get("href") if tag == "link" and "stylesheet" in (a.get("rel") or "").split()
                else None)  # fmt: skip
            if not ref or re.match(r"^(?:[a-z]+:)?//", ref) or ref.startswith(("data:", "#")):
                return
            path = ref.split("?", 1)[0].split("#", 1)[0]
            found.add(normpath(path if path.startswith("/") else join(base, path)).lstrip("/"))

    P().feed((SITE / page).read_text(encoding="utf-8"))
    return found


def test_every_file_a_page_loads_first_is_in_its_budget():
    """B-G1: a budgeted page's first-load scripts and stylesheets are each in its own list or in a
    shared line, so a file added to the HTML cannot ship outside every budget (chat loaded
    prov-card.js and app/app.css, about 16 KB, unlisted)."""
    shared = {f for name in SHARED for f in BUDGETS[name][0]}
    missing = []
    for name, (files, _budget) in BUDGETS.items():
        for page in (f for f in files if f.endswith(".html")):
            for f in sorted(_first_load(page) - set(files) - shared):
                if (SITE / f).exists():
                    missing.append(f"{name}: {f}")
    assert not missing, "loaded on first load but in no budget: " + "; ".join(missing)


def test_heavy_pages_stay_in_their_compressed_budget():
    # every line over its budget is reported at once, not only the first (PM, 23 Dec)
    over = []
    for name, (files, budget) in BUDGETS.items():
        size = sum(len(gzip.compress((SITE / f).read_bytes())) for f in files)
        if size >= budget:
            over.append(f"{name} is {size} bytes compressed, over its {budget} budget")
    assert not over, "; ".join(over)


_N = r"\b(?:three|four|five|six|seven|eight|nine|ten|twenty|thirty|forty|\d+)\s+"
# "five metrics", "32 normalized metrics", "the five financial figures"; not "two reported figures"
# (how a ratio is defined) or a dated example such as "1,332 figures nobody had yet"
STALE_COUNT = re.compile(
    _N
    + r"(?:normali[sz]ed\s+|financial\s+)?metrics\b|"
    + _N
    + r"(?:normali[sz]ed\s+)?financial\s+figures\b",
    re.I,
)
# dated changelog entries describe history; example strings are not claims about coverage
ALLOWED = ("changelog/index.html",)


def test_site_copy_never_hard_codes_how_many_metrics():
    found = []
    for path in SITE.rglob("*"):
        if (
            path.suffix not in {".html", ".js", ".txt"}
            or "poc" in path.parts
            or "vendor" in path.parts
        ):
            continue
        rel = path.relative_to(SITE).as_posix()
        if rel in ALLOWED:
            continue
        for m in STALE_COUNT.finditer(path.read_text(encoding="utf-8")):
            found.append(f"{rel}: {m.group(0)!r}")
    assert not found, "counts must come from data (stats, plans, coverage): " + "; ".join(found)


def test_coverage_mapping_exceptions_sentence_matches_the_csv():
    # /coverage/ states the mapping exceptions in one static sentence; it must match the reviewed
    # list
    import csv

    text = (SITE.parent / "app" / "data" / "mapping_exceptions.csv").read_text(encoding="utf-8")
    rows = list(csv.DictReader(text.splitlines()))
    figures, companies = sum(int(r["rows"]) for r in rows), len({r["cik"] for r in rows})
    versions = sorted({r["mapping_version"] for r in rows})
    html = (SITE / "coverage" / "index.html").read_text(encoding="utf-8")
    m = re.search(
        r'id="cov-map-exceptions">([\d,]+) figures at (\d+) compan\w+ stay on mapping ([\d.]+)',
        html,
    )
    assert m, "the mapping-exceptions sentence is missing from /coverage/"
    assert (int(m.group(1).replace(",", "")), int(m.group(2)), [m.group(3)]) == (
        figures,
        companies,
        versions,
    )


def test_the_explorer_budget_counts_every_script_the_page_loads():
    html = (SITE / "app" / "index.html").read_text()
    loaded = {
        m.lstrip("/")
        for m in re.findall(r'(?:src|href)="(/[^"]+\.(?:js|css))"', html)
        if not m.startswith("/shell/")
    }
    assert loaded <= set(BUDGETS["explorer"][0]), sorted(loaded - set(BUDGETS["explorer"][0]))


def test_base_css_is_generated_from_app_css():
    # UI-T1: site/app/base.css is derived from app/app.css; an edit to app.css must regenerate it
    import subprocess
    import sys

    r = subprocess.run(
        [sys.executable, "scripts/build_base_css.py", "--check"],
        cwd=SITE.parent,
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stdout + r.stderr
