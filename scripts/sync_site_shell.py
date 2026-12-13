"""Write the shared header, footer and head links into every page of the static site (GH #11).

The parts live once in ``site/shell/``; each page marks where they go with
``<!-- shell:NAME -->`` and ``<!-- /shell:NAME -->``. Run this after changing a part;
``--check`` exits non-zero when a page is out of date (the tests call ``out_of_date``).
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent / "site"
SHELL = SITE / "shell"
# the brand's icons live with the tokens in site/shell/ (Trace, 24 Nov 2026): an SVG that follows the
# reader's light or dark scheme, a PNG tile for browsers without SVG icons, the home-screen icon
ICONS = (
    '<link rel="icon" href="/shell/favicon.svg" type="image/svg+xml">\n'
    '<link rel="icon" href="/shell/favicon-32.png" sizes="32x32" type="image/png">\n'
    '<link rel="apple-touch-icon" href="/shell/apple-touch-icon.png">\n'
)
HEAD = ICONS + '<link rel="stylesheet" href="/shell/shell.css">\n<script src="/shell/shell.js"></script>'
PAGES = (
    "index.html",
    "companies/index.html",
    "companies/page/snapshot.html",
    "listings/index.html",
    "status/index.html",
    "playground/index.html",
    "app/index.html",
    "chat/index.html",
    "developers/index.html",
    "docs/index.html",
    "changelog/index.html",
    "not-found.html",
    "error.html",
    "account/index.html",
    "account/verify/index.html",
    "contact/index.html",
    "ipos/index.html",
    "calendar/index.html",
    "graph/index.html",
    "nonprofits/index.html",
    "nonprofits/org/index.html",
    "coverage/index.html",
    "search/index.html",
    "insiders/index.html",
    "managers/index.html",
    "managers/manager.html",
    "filings/section.html",
    "activists/index.html",
    "docs/flags/index.html",
    "docs/errors/index.html",
    "legal/terms/index.html",
    "legal/privacy/index.html",
    "legal/acceptable-use/index.html",
    "legal/data-sources/index.html",
)


# The address each page is published at, for its canonical link (GH #21). The company page's is
# set by the server, one per company; the 404 and error pages are never indexed.
CANONICAL = {
    "index.html": "/",
    "companies/index.html": "/companies/",
    "listings/index.html": "/listings/",
    "status/index.html": "/status/",
    "playground/index.html": "/playground/",
    "app/index.html": "/app/",
    "chat/index.html": "/chat/",
    "developers/index.html": "/developers/",
    "docs/index.html": "/docs/",
    "changelog/index.html": "/changelog/",
    "account/index.html": "/account/",
    "contact/index.html": "/contact/",
    "ipos/index.html": "/ipos/",
    "calendar/index.html": "/calendar/",
    "graph/index.html": "/graph/",
    "nonprofits/index.html": "/nonprofits/",
    "coverage/index.html": "/coverage/",
    "search/index.html": "/search/",
    "insiders/index.html": "/insiders/",
    "managers/index.html": "/managers/",
    "activists/index.html": "/activists/",
    "docs/flags/index.html": "/docs/flags/",
    "docs/errors/index.html": "/docs/errors/",
    "legal/terms/index.html": "/legal/terms/",
    "legal/privacy/index.html": "/legal/privacy/",
    "legal/acceptable-use/index.html": "/legal/acceptable-use/",
    "legal/data-sources/index.html": "/legal/data-sources/",
}
NOINDEX = ("not-found.html", "error.html", "account/verify/index.html")
# nonprofits/org/index.html carries the shared tags: its server head (NP SSR, pv 03e50d3/74a4dc6) rewrites title,
# description, og:title and og:description and adds canonical and og:url for a known organization; the page keeps its
# own hand-written noindex, which the server drops for a known one and keeps on the 404 for an unknown id
# nonprofit pages (ticket 12): the footer names the IRS and the CRA, and says what the nonprofit data is not, never
# "investment advice" (PM); the rest of the footer as everywhere
NONPROFIT = ("nonprofits/index.html", "nonprofits/org/index.html")
NONPROFIT_FOOTER = (
    ("not affiliated with, endorsed by or sponsored by the SEC,", "not affiliated with, endorsed by or sponsored by the IRS, the CRA, the SEC,"),
    ("Data comes from the SEC's EDGAR filings,", "Nonprofit data comes from the IRS and the CRA's List of charities; other data from the SEC's EDGAR filings,"),
    ("Not investment advice; review the filing before relying on a value.", "Not a rating, and not a recommendation to give or invest."),
)
# utility pages carry no footer photo (P2-18): a reader there came to do one thing, and the photo is only decoration
NO_PHOTO = ("not-found.html", "error.html", "account/index.html", "account/verify/index.html", "legal/terms/index.html",
            "legal/privacy/index.html", "legal/acceptable-use/index.html", "legal/data-sources/index.html")
OG_IMAGE = "/img/og.png"


def origin() -> str:
    """The public origin from site/shell/site.json; empty until the domain is chosen (ticket 02)."""
    return json.loads((SHELL / "site.json").read_text()).get("origin", "").rstrip("/")


def meta(page: str, text: str) -> str | None:
    """Canonical link and link-preview tags, from the page's own title and description."""
    if page in NOINDEX:
        return None
    title = re.search(r"<title>(.*?)</title>", text, re.S)
    desc = re.search(r'<meta name="description" content="([^"]*)">', text)
    base = origin()
    og_title = html.escape(title.group(1).strip()) if title else "Provenance"
    lines = []
    if page in CANONICAL:
        lines.append(f'<link rel="canonical" href="{base}{CANONICAL[page]}">')
        lines.append(f'<meta property="og:url" content="{base}{CANONICAL[page]}">')
    lines += [
        '<meta property="og:type" content="website">',
        '<meta property="og:site_name" content="Provenance">',
        f'<meta property="og:title" content="{og_title}">',
        f'<meta property="og:description" content="{desc.group(1) if desc else ""}">',
        f'<meta property="og:image" content="{base}{OG_IMAGE}">',
        '<meta property="og:image:width" content="1200">',
        '<meta property="og:image:height" content="630">',
        '<meta property="og:image:alt" content="Provenance: every figure cites its SEC filing.">',
        '<meta name="twitter:card" content="summary_large_image">',
    ]
    return "\n".join(lines)


def parts() -> dict[str, str]:
    return {
        "head": HEAD,
        "theme": (SHELL / "theme-head.html").read_text().strip(),
        "header": (SHELL / "header.html").read_text().strip(),
        "footer": (SHELL / "footer.html").read_text().strip(),
        # the one MCP install line, so home and the developer guide never drift apart
        "mcp": (SHELL / "mcp.html").read_text().strip(),
    }


def compact(footer: str) -> str:
    """A data page's footer (budget item 1, 8 Dec): the statement, word for word, and the legal links only. The other
    tiles and the credits were hidden there by CSS; now they are left out of the HTML."""
    statement = re.search(r'\n\s*<div class="site-tile statement">.*?\n\s*</div>', footer, re.S)
    legal = re.search(r'\n\s*<nav class="site-legal".*?</nav>', footer, re.S)
    assert statement and legal, "the footer changed: update compact()"
    return f'<footer class="site-foot">\n  <div class="site-board">{statement.group(0)}\n  </div>{legal.group(0)}\n</footer>'


def render(text: str, found: dict[str, str], page: str | None = None) -> str:
    found = dict(found)
    if page is not None and (m := meta(page, text)) is not None:
        found["meta"] = m
    if page in NONPROFIT:
        for old, new in NONPROFIT_FOOTER:
            assert old in found["footer"], old  # the footer changed: update NONPROFIT_FOOTER
            found["footer"] = found["footer"].replace(old, new)
    if page in NO_PHOTO:
        found["footer"] = re.sub(r'\n\s*<figure class="site-tile photo">.*?</figure>', "", found["footer"], flags=re.S)
    if re.search(r'<body class="[^"]*\bdata-page\b', text):
        found["footer"] = compact(found["footer"])
    for name, body in found.items():
        pattern = re.compile(rf"<!-- shell:{name} -->.*?<!-- /shell:{name} -->", re.S)
        block = f"<!-- shell:{name} -->\n{body}\n<!-- /shell:{name} -->"
        text = pattern.sub(lambda m, b=block: b, text)
    return text


def out_of_date() -> list[str]:
    found = parts()
    return [p for p in PAGES if render((SITE / p).read_text(), found, p) != (SITE / p).read_text()]


def main() -> int:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from _generated import Writer, add_args  # the guard: no write over uncommitted work

    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true", help="report pages that are out of date")
    add_args(ap)  # a page someone is editing needs --allow-dirty: the shell regions are rewritten
    args = ap.parse_args()
    if args.check:
        stale = out_of_date()
        for p in stale:
            print(f"out of date: site/{p}")
        return 1 if stale else 0
    found, changed = parts(), {}
    for p in PAGES:
        path = SITE / p
        before = path.read_text()
        after = render(before, found, p)
        if after != before:
            changed[path] = after
    for path in Writer.from_args(SITE.parent, args).write_all(changed):
        print(f"updated {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
