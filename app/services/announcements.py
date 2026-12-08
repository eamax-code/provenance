"""AV-14: company announcements from 8-K exhibits (docs/contracts/announcements.md).

The title is the exhibit's own heading, read by rules in precision mode (PM, 8 Dec 2026): the
first line of the release that is not boilerplate ("Exhibit 99.1", the file name, "News release",
"For immediate release"), a contact block or a date, when it says something (reports, announces
...) on one line and the next line clearly ends it (a bullet, the dateline, a subhead). A
headline wrapped over lines, or any doubt, gives no heading: the 8-K item's label is used. The
excerpt starts at the release's dateline, else there is none. Never generated; no sentiment or
score anywhere.
"""

from __future__ import annotations

import re

from app.services.dividend_events import DATE_RE

PHASE1_ITEMS = ("2.02", "1.01", "2.01", "5.02")
MAX_EXCERPT = 300
MAX_TITLE = 250
BOILERPLATE = re.compile(
    r"^(?:ex(?:hibit)?[-\s]*99(?:\.\d+)?|document|[\w.-]+\.html?|[\w.-]+\.txt|"
    r"(?:news|press)(?:\s+release)?|for\s+immediate(?:\s+news)?\s+release|immediate\s+release|"
    r"shareholder\s+letter|for\s+additional\s+information|"
    r"media\s+(?:contact|release)|investor\s+(?:contact|relations)|contacts?:?|"
    r"(?:first|second|third|fourth)\s+quarter\s+\d{4}\s+earnings\s+release|"
    r"earnings\s+release|page\s+\d+|-+\s*more\s*-+|.{0,60}\bnews\s+release|\W*)\s*[:.]?$",
    re.I,
)
DATELINE = re.compile(r"--\s*\((?:BUSINESS\s+WIRE|GLOBE\s+NEWSWIRE|PR\s+NEWSWIRE)\)\s*--|"
                      r"/\s*PRNewswire\s*/|/\s*GlobeNewswire\s*/", re.I)  # fmt: skip
CONTINUES = re.compile(
    r"^(?:(?-i:[a-z(])|(?:reports?|announces?|declares?|results?|appoints?|names?|completes?|"
    r"enters?|"
    r"agrees?|provides?|posts?|delivers?|raises?|signs?|closes?|elects?|to\s)\b)",
    re.I,
)
BULLET = re.compile(r"^\s*(?:[•·▪●◦\-–*]|\|)")
# contact blocks and letterheads: names with phone numbers, e-mail and web addresses
CONTACT = re.compile(
    r"@|\bwww\.|https?://|^[\w.-]+\.com$|\(\d{3}\)\s*\d{3}|\b\d{3}[-.]\d{3}[-.]\d{4}\b|"
    r"\b(?:contacts?|investors?|media|relations|analysts?)\s*:|\b(?:media|investor)\s+contacts?\b",
    re.I,
)
HEADLINE_VERB = re.compile(
    r"\b(?:reports?|reported|announces?|announced|declares?|declared|provides?|posts?|delivers?|"
    r"releases?|earnings|"
    r"completes?|completed|appoints?|appointed|names?|named|enters?|agrees?|acquires?|acquire|"
    r"signs?|closes?|elects?|elected|raises?|launches?|updates?|issues?|prices?|priced|"
    r"expands?|achieves?|increases?|reaffirms?|confirms?|results?|retires?|steps?\s+down|"
    r"succeeds?|joins?|promotes?|sells?|divests?|merges?|combine)\b",
    re.I,
)
PREFIX = re.compile(
    r"^(?:ex(?:hibit)?[-\s]*99(?:\.\d+)?\s+|page\s+\d+\s+of\s+\d+\s+|news\s+(?=for\b)|"
    r"(?:news|press)\s+release\s+|for\s+immediate\s+release\s+|"
    r"[\w.-]*-ex[-\s]*99(?:\.\d+)?\s+\d*\s*)+",
    re.I,
)
# a line that can only continue the one above: lower case, "and ...", "& ...", "2025 Results"
WRAPPED = re.compile(r"^(?:[a-z]|(?i:and|plus)\b|&|(?:19|20)\d\d\b)")
DATED_HEADER = re.compile(r"^(?:press|news)\s+release,?\s+(?:of\s+[^,]{1,60},\s+)?dated\b|"
                          r"^(?:press|news)\s+release\s+of\s+.{1,60},\s+dated\b", re.I)  # fmt: skip
SUBHEAD = re.compile(r"^(?:selected\s+)?(?:financial\s+)?highlights?\b|^key\s+", re.I)
# a headline cut at a line wrap: it ends on a comma, a connector, an ordinal or its verb
CONNECTOR_END = re.compile(
    r"(?:[,;&]|\b(?:of|and|to|for|in|with|the|a|an|on|by|at|from|as|first|second|third|fourth|"
    r"full|fiscal|reports?|announces?|declares?|provides?))$",
    re.I,
)


def _lines(text: str) -> list[str]:
    return [" ".join(x.split()) for x in text.splitlines() if x.strip()]


def _is_dateline(line: str) -> bool:
    if DATELINE.search(line):
        return True
    m = DATE_RE.search(line)
    # a date in the first 60 characters: "HOUSTON, July 31, 2026 - ..." or a date line "July 30,
    # 2025"; a headline that merely contains a date keeps going past it
    if not (m and m.group("year") and m.start() < 60):
        return False
    if re.search(r"\b(?:ended|ending|as\s+of|through|dated|since)\s*$", line[: m.start()], re.I):
        return False
    return len(line) - m.end() < 6 or bool(re.match(r"\s*[-–—/(]", line[m.end() :]))


def _caps(line: str) -> bool:
    letters = [c for c in line if c.isalpha()]
    return len(letters) >= 6 and sum(c.isupper() for c in letters) / len(letters) > 0.85


def _content(text: str) -> list[str]:
    """The release's lines without EDGAR's header (type, file name, its description, up to a
    "Document" line), "Exhibit 99.1" prefixes, page numbers and bullets run onto a line."""
    raw = _lines(text)[:40]
    doc = next((i for i, x in enumerate(raw[:6]) if x.lower() == "document"), None)
    if doc is not None:
        raw = raw[doc + 1 :]
    lines = [re.sub(r"^\d{1,2}\s+(?=[A-Z])", "", PREFIX.sub("", x)) for x in raw]
    return [re.split(r"\s+[•▪●]\s+", x)[0] for x in lines if x]


def _skippable(line: str) -> bool:
    return bool(BOILERPLATE.match(line) or _is_dateline(line) or BULLET.match(line)
                or CONTACT.search(line) or "|" in line
                or (len(line) < 12 and not re.search(r"[a-z]", line))
                or re.match(r"^\(?(?:nyse|nasdaq)\b", line, re.I))  # fmt: skip


def _clear_break(nxt: str, title: str) -> bool:
    """Whether the line after a headline ends it: a bullet, the dateline, boilerplate, a contact,
    a table, a label ("Highlights:"), or a long line of its own (a subhead). A short line, a line
    that can only continue (lower case, "and ...", "2025 Results") or all-capitals under an
    all-capitals headline could be its wrap: no heading then."""
    if (BULLET.match(nxt) or _is_dateline(nxt) or _excerpt_dateline(nxt) or BOILERPLATE.match(nxt)
            or CONTACT.search(nxt) or "|" in nxt or nxt.endswith(":") or SUBHEAD.match(nxt)
            or re.fullmatch(r"[\W_]+", nxt)):  # fmt: skip
        return True
    if WRAPPED.match(nxt) or (_caps(title) and _caps(nxt)):
        return False
    return len(nxt) >= 30


def heading(text: str) -> str | None:
    """The release's own one-line headline, as written; None when there is none or any doubt."""
    lines = _content(text)
    dated_header = name_above = False
    for i, line in enumerate(lines):
        if DATED_HEADER.match(line):  # EDGAR's description: "PRESS RELEASE, DATED ..., OF ..."
            dated_header = True
            continue
        if dated_header and _caps(line):
            continue  # its continuation line
        dated_header = False
        if re.match(r"^(?:dear|to\s+our|fellow)\s+\w*\s*(?:share|stock|unit)holders\b", line, re.I):
            return None  # a letter to shareholders has no headline
        if _skippable(line):
            continue
        if not HEADLINE_VERB.search(line):
            if not name_above and len(line) < 40:
                name_above = True  # a letterhead or a name above the headline
                continue
            return None
        if WRAPPED.match(line) or CONTINUES.match(line):
            return None  # it continues a line above ("ONCOR" / "REPORTS THIRD QUARTER ...")
        title = line.strip()
        if CONNECTOR_END.search(title) or re.search(r"(?<!\bInc)(?<!\bCorp)(?<!\bCo)\.$", title):
            return None  # cut at a wrap, or a sentence
        d = DATE_RE.search(title)
        if d and d.group("year") and d.start() > 20 and not re.search(
                r"\b(?:ended|ending|through|as\s+of)\s*$", title[: d.start()], re.I):  # fmt: skip
            return None  # a dateline on the headline's line
        nxt = lines[i + 1] if i + 1 < len(lines) else ""
        if nxt and not _clear_break(nxt, title):
            return None
        return title if 12 <= len(title) <= MAX_TITLE else None
    return None


def excerpt(text: str, title: str | None = None) -> str | None:
    """The release's first words from its dateline (after the headline), at most 300 characters,
    cut at a word; None without a dateline."""
    lines = _content(text) + _lines(text)[40:]
    after = 0
    if title:
        at = next((i for i, x in enumerate(lines[:40]) if title[:20] in x), None)
        after = at + 1 if at is not None else 0
    start = next((i for i in range(after, min(len(lines), 60)) if _excerpt_dateline(lines[i])),
                 None)  # fmt: skip
    if start is None:
        return None
    body = " ".join(lines[start:])
    body = re.sub(r"[\u200b\ufeff]|\s\|\s|(?:^|\s)[•●▪◦■·](?=\s)", " ", body)  # marks, not words
    body = " ".join(body.split()).strip(" -–—|")
    if len(body) <= MAX_EXCERPT:
        return body
    cut = body[: MAX_EXCERPT - 1].rsplit(" ", 1)[0]
    return cut.rstrip(",;:") + "…"


def item_text(body: str, item: str) -> str | None:
    """An 8-K's own text for one item ("Item 5.02 Departure of ..." up to the next item)."""
    flat = " ".join(body.split())
    m = re.search(rf"\bItem\s+{re.escape(item)}\b\.?", flat, re.I)
    if not m:
        return None
    rest = flat[m.end() :]
    nxt = re.search(r"\bItem\s+\d\.\d\d\b|\bSIGNATURES?\b", rest)
    return rest[: nxt.start()] if nxt else rest


def _excerpt_dateline(line: str) -> bool:
    """Where an excerpt starts: a dateline that leads into the story ("DALLAS (August 5, 2026) -
    Atmos ...", "ATLANTA, GEORGIA, July 22, 2026: Rollins ..."); never a date line alone, a
    "DATE:" label, a page header or a call notice."""
    if re.search(r"\bpage\s+\d+\b", line, re.I) or re.match(r"^date\s*:", line, re.I):
        return False
    if re.match(r"^(?:conference\s+call|webcast|call)\b", line, re.I):
        return False
    if DATELINE.search(line):
        return True
    m = DATE_RE.search(line)
    if not (m and m.group("year") and m.start() < 60):
        return False
    if re.search(r"\b(?:ended|ending|as\s+of|through|dated|since)\s*$", line[: m.start()], re.I):
        return False
    lead = re.match(r"\s*\)?\s*(?:[-–—:]|/\w+/)\s*\S", line[m.end() :])
    return bool(lead) and len(line) - m.end() >= 15


# -- reading one 8-K (the shared reader pass: AV-14 here, AV-17's dividends from the same text) --

_ROW = re.compile(r"(?is)<tr\b.*?</tr>")
_TD = re.compile(r"(?is)<td\b[^>]*>(.*?)</td>")
_HREF = re.compile(r'href="(/Archives/[^"]+)"')


def exhibit(index_html: str) -> tuple[str, str] | None:
    """(type, url) of the press release in a filing index: the EX-99.1 row, else the first EX-99."""
    found = []
    for row in _ROW.findall(index_html):
        cells = [re.sub(r"<[^>]+>|&nbsp;", " ", c).strip().upper() for c in _TD.findall(row)]
        href = _HREF.search(row)
        kind = next((c for c in cells if re.fullmatch(r"EX-99(?:\.\d+)?", c)), None)
        if href and kind:
            found.append(
                (kind not in ("EX-99.1", "EX-99.01"), kind, "https://www.sec.gov" + href.group(1))
            )
    if not found:
        return None
    _, kind, url = min(found)
    return kind, url


_BLOCK = re.compile(
    r"(?is)<(b|strong|h[1-3])\b[^>]*>(.*?)</\1>|"
    r"<(p|div|td)\b[^>]*text-align:\s*center[^>]*>(.*?)</\3>"
)


def html_heading(raw: str) -> str | None:
    """The release's headline from its HTML: the first bold, centred or heading block before the
    dateline that says something (a headline verb) and is not boilerplate or a contact. Kept for
    a later gate (PM, 8 Dec), never served before it passes."""
    import html as _html

    for m in _BLOCK.finditer(raw[:200_000]):
        inner = m.group(2) if m.group(2) is not None else m.group(4)
        text = " ".join(_html.unescape(re.sub(r"(?s)<[^>]+>", " ", inner)).split())
        text = PREFIX.sub("", text).strip(" -–—|")
        if not text or BOILERPLATE.match(text) or CONTACT.search(text) or DATED_HEADER.match(text):
            continue
        if _is_dateline(text) or _excerpt_dateline(text):
            return None  # the dateline comes first: no headline block before it
        if HEADLINE_VERB.search(text) and 12 <= len(text) <= MAX_TITLE:
            return text
    return None


def _label(items: list[str]) -> tuple[str | None, str | None]:
    from app.services.form8k import ITEM_TITLES

    first = next((i for i in items if i in PHASE1_ITEMS), None)
    return first, ITEM_TITLES.get(first) if first else None


def read_filing(sec, f, stored: tuple[str, str] | None = None) -> dict:
    """One 8-K's announcement row (no document kept): its press release's heading and
    excerpt, else the item's label and the item's own first words; plus the dividend
    declarations in the same text (AV-17), returned for the record. `stored`: (text, url) of an
    EX-99.1 already in filing_sections, which costs no request."""
    from app.services import dividend_events
    from app.services.form8k import split_items
    from app.services.prospectus import to_text

    items = split_items(f.items)
    first, label = _label(items)
    raw, html_head = None, None
    if stored:
        text, doc_type, doc_url = stored[0], "EX-99.1", stored[1]
    else:
        found = exhibit(sec.get_text(f.source_url).data or "")  # the index page (small, cached)
        if found:
            doc_type, doc_url = found
        else:
            doc_type = "8-K"
            doc_url = (f"https://www.sec.gov/Archives/edgar/data/{int(f.cik)}/"
                       f"{f.accession_number.replace('-', '')}/{f.primary_document}")  # fmt: skip
        raw = sec.get_text(doc_url, store=False).data or ""  # read, parsed, not kept
        text = to_text(raw)
        html_head = html_heading(raw) if found else None
    if doc_type.startswith("EX-99"):
        title = heading(text)
        ex = excerpt(text, title)
    else:
        title = None
        body = item_text(text, first) if first else None
        ex = None
        if body:
            body = " ".join(body.split()).lstrip(". ")
            ex = body if len(body) <= MAX_EXCERPT else (
                body[: MAX_EXCERPT - 1].rsplit(" ", 1)[0].rstrip(",;:") + "…")  # fmt: skip
    events, _ = dividend_events.parse(text, f.filing_date)
    return {
        "accession_number": f.accession_number, "cik": f.cik, "form_type": f.form_type,
        "filed_date": f.filing_date.isoformat(), "items": ",".join(items) or None,
        "title": title or label, "title_basis": "exhibit_heading" if title else "item_label",
        "excerpt": ex, "document_type": doc_type, "document_url": doc_url,
        "source_url": f.source_url, "html_heading": html_head, "dividend_events": events,
    }  # fmt: skip
