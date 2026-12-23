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
from app.services.form8k import ITEM_TITLES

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


_INVISIBLE = re.compile(r"[\u200b\u200c\u200d\u2060\ufeff]")
# a masthead, however spaced ("N ews Release", "PRESS RELEASE"), or a document's own title line
# ("EX 99.1 8K Press release Q3 2026 1"): never a headline (AV-14 post-write gate, 8 Dec)
MASTHEAD = re.compile(r"^(?:for)?(?:immediate)?(?:news|press|earnings)?release(?:s)?$|"
                      r"^(?:news|press)release|(?:news|press)release$")  # fmt: skip
DOC_TITLE = re.compile(r"\b8-?K\b|\bex(?:hibit)?[-\s]*99(?:\.\d+)?\b|\.html?\b", re.I)
SECTION = re.compile(r"^(?:(?:gaap|non-?gaap)\b|(?:financial|operating)\s+(?:results|highlights)\b"
                     r"|(?:selected\s+)?financial\s+(?:data|information)\b)", re.I)  # fmt: skip


def _norm(line: str) -> str:
    return " ".join(_INVISIBLE.sub("", line).replace("\xa0", " ").split())


# words a single capital letter may stand before ("Term Loan B and", "T cell")
_SHORT_WORDS = {
    "and",
    "or",
    "of",
    "the",
    "to",
    "in",
    "on",
    "for",
    "with",
    "at",
    "by",
    "as",
    "cell",
    "cells",
    "shares",
    "notes",
    "units",
    "preferred",
    "common",
    "stock",
}


def clean_title(title: str | None) -> str | None:
    """A headline candidate, normalised (invisible characters, spacing), or None when it is a
    masthead, a document-title line, a section header, cut at a wrap, or not a headline."""
    t = _norm(title or "")
    if re.match(r"^[•●▪◦■·~*]", t):
        return None  # a bullet line, not the headline (html gate G15)
    t = t.strip(" -–—|")
    if not (12 <= len(t) <= MAX_TITLE):
        return None
    if HEADLINE_VERB.match(t):
        return None  # no subject: the company's name is on the line above (html gate G21)
    t = re.sub(r"(\d)\s+(st|nd|rd|th)\b", r"\1\2", t)  # a superscript ordinal: "22 nd"
    if re.search(r"\b(?:press|news)\s+release\b", t, re.I):
        return None  # a document title ("GEV Press Release 3Q'26"), not the headline (gate H24)
    if re.search(r"(?<![\w'’‘(-])[b-z](?![\w'’‘)-])", t) or any(
            m.group(2).lower() not in _SHORT_WORDS
            for m in re.finditer(r"(?<![\w'’‘(&./-])([B-HJ-Z]) ([a-z]{2,})", t)):  # fmt: skip
        return None  # a word broken by the markup ("Re port s", "an d", "T alos"): not as written
    verbs = {v.lower() for v in HEADLINE_VERB.findall(t)} - {
        "results",
        "result",
        "earnings",
        "release",
        "releases",
        "update",
        "updates",
    }  # nouns here
    if not verbs and re.match(
        r"(?i)(?:(?:first|second|third|fourth|\d(?:st|nd|rd|th))\s+"
        r"quarter|full[\s-]+year|fiscal|q[1-4]\b|(?:19|20)\d\d\b)",
        t,
    ):
        return None  # a period line without its subject ("THIRD QUARTER 2026 FINANCIAL RESULTS")
    squashed = re.sub(r"[^a-z]", "", t.lower())
    if MASTHEAD.search(squashed) and len(squashed) < 40:
        return None
    if DOC_TITLE.search(t) or SECTION.match(t) or BOILERPLATE.match(t) or CONTACT.search(t):
        return None
    if CONNECTOR_END.search(t) or not HEADLINE_VERB.search(t):
        return None
    return t


def _lines(text: str) -> list[str]:
    return [_norm(x) for x in text.splitlines() if _norm(x)]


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


# a next line that may finish the headline above it: precision, so no heading then (PM, 8 Dec)
CONTINUATION = re.compile(r"^(?:(?:financial|operating|quarterly|annual|fiscal)\s+)?"
                          r"(?:results|earnings|dividends?|guidance)\b", re.I)  # fmt: skip


def _skippable(line: str) -> bool:
    squashed = re.sub(r"[^a-z]", "", line.lower())
    if (MASTHEAD.search(squashed) and len(squashed) < 40) or DOC_TITLE.search(line):
        return True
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
        if CONTINUATION.match(nxt):  # "... Record Third Quarter" / "Financial Results and ..."
            return None
        return clean_title(title)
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


# a mention ("Item 5.01 of this report", "Item 5.02 of Form 8-K"), not a heading
_REF = (r"(?!\s*(?:\.\s*)?(?:of\s+(?:this|the|our|form)\b|above|below|herein|hereof|is\b|are\b|"
        r"and\b|through\b|to\s+this\b|,))")  # fmt: skip
# the same, after a sub-item ("Item 5.02(e) and Item 7.01 in the Original Form 8-K"); the sub-item
# stays in the text ("(e) Approval of Amendment to ...")
# ("Item 5.02(b) and (e). Departure ..." is a heading: "and" or "," before another sub-item)
_REF_SUB = (_REF.replace("(?!", r"(?!(?:\([a-z]\))?", 1)
            .replace(r"and\b", r"and\b(?!\s*\()").replace(r"|,))", r"|,(?!\s*\()))"))  # fmt: skip
# words before a mention ("under Item 5.02", "pursuant to Item 5.02", "as set forth in Item 5.02")
_BEFORE = re.compile(r"\b(?:under|pursuant\s+to|in\s+response\s+to|required\s+by|see|in|into|"
                     r"set\s+forth\s+in|described\s+in|reported\s+in|by|this)\s*$",
                     re.I)  # fmt: skip
# mid-sentence: the word before is lower case or ends in a comma ("as described under", "and in
# this"), so the "Item N.NN" after it is a mention, not the next heading (F-091)
_MID = re.compile(r"(?:\b[a-z][a-z’']*|,)\s*$")
# an item's own title words, after its number: a heading, not a mention (F-077, QA 23 Dec);
# a sub-item may sit between ("Item 5.02(e). Compensatory Arrangements", F-091 round 2)
_SUB = r"(?:\s*\([a-z]\))?"
TITLES = {"5.02": _SUB + r"\W{0,4}(?:departure|election|appointment|compensatory)\b"}
# every other item's official title, its first two words ("Item 7.01 Regulation FD", "8.01: Other
# Events"): after a number it is that item's heading whatever comes before it, so the item ends
# there even without a full stop in front (F-091 round 2, QA 23 Dec: 21 rows ran on); round 3:
# also in quotation marks after a comma ('Item 9.01, "Financial Statements and Exhibits"'), glued
# to the number ("Item 7.01Regulation FD") and after a second number ("Item 7.01 and 9.01
# Regulation FD Disclosure")
_NEXT_TITLE = {k: r"\W+".join(map(re.escape, v.split()[:2])) for k, v in ITEM_TITLES.items()}
_ALSO = r"(?:\s*(?:and|&|,)\s*\d\.\s?\d\d)*"
# "Item" with a letter split off in the filing's HTML ("I tem", "It em", "Ite m"), or "Items"
_ITEM = r"I\s?t\s?e\s?m\s?s?"
# a number: "9.01", "9. 01" (round 3); never the start of a longer number
_NUM = r"(\d\.\s?\d\d)(?!\d)"
# the signature block, in any case ("Signatures", "SIGNATURE", letter-spaced "S I G N A T U R E S"
# or "SIGNA TURE", round 3), or its sentence alone ("Pursuant to the requirements of the Securities
# Exchange Act of 1934, Marchex has duly caused this report to be signed")
_SIGNED = re.compile(
    r"\bS ?I ?G ?N ?A ?T ?U ?R ?E ?S?\b|\bS\s?ignatures?\b|pursuant\s+to\s+the\s+"
    r"requirements\s+of\s+the\s+securities\s+(?:and\s+)?exchange\s+act\b.{0,160}?\bduly\s+"
    r"caused", re.I)  # fmt: skip
# Form 8-K's section headings ("Section 9 - Financial Statements and Exhibits"): the next item's
SECTIONS = {"1": "Registrant", "2": "Financial Information", "3": "Securities and Trading",
            "4": "Matters Related", "5": "Corporate Governance", "6": "Asset", "7": "Regulation FD",
            "8": "Other Events", "9": "Financial Statements"}  # fmt: skip
_SECTION = re.compile(r"\bSection\s+([1-9])\b\W{0,4}(" + "|".join(
    r"\W+".join(map(re.escape, v.split())) for v in SECTIONS.values()) + ")", re.I)  # fmt: skip
# a heading word left at the end once the cut is made ("... by reference. Item.", "Items")
# (round 4: "Section" before a bare "9.01 Financial Statements", 0001041061-25-000041)
_STRAY = re.compile(r"(?:\s*(?:\b(?:I\s?t\s?e\s?m\s?s?)|Table\s+of\s+Contents|(?<![a-z]\s)"
                    r"\bSection(?:\s+\d{1,2})?)\W*)+$", re.I)  # fmt: skip
# (never a sentence's own word: "the liabilities of that Section")
# a sub-item heading after the number: "(b)", " (c)"
_SUB_HEAD = r"\s*\([a-z]\)"
# the words an item's full title is made of: a "heading" followed by nothing else (and page numbers)
# is an index line or a bare heading, not the item's text (F-091, QA 23 Dec: Scripps' index page)
TITLE_WORDS = {
    "5.02": r"departures?|of|directors?|or|certain|principal|officers?|elections?|"
    r"appointments?|compensatory|arrangements?|and|the|item|no|page|signatures?|table|contents|"
    r"index"
}


def title_only(t: str | None, item: str = "5.02") -> bool:
    """True when `t` holds nothing but the item's title, numbers and punctuation."""
    words = TITLE_WORDS.get(item)
    if not words or t is None:
        return False
    left = re.sub(rf"\b(?:{words})\b|\d+(?:\.\d+)?|[^\w]", " ", t, flags=re.I)
    return len("".join(left.split())) < 12


def item_text(body: str, item: str) -> str | None:
    """An 8-K's own text for one item ("Item 5.02 Departure of ..." up to the next item). The
    heading, not a mention: every "Item N.NN" is tried; one followed by the item's own title wins,
    else the first that is neither followed by "of Form 8-K"/"of this"/"above"... nor preceded by
    "under"/"pursuant to"/"set forth in"/"this"... (Apple Hospitality's 8-K stored " of Form
    8-K. ")."""
    flat = " ".join(body.split())
    # "Item 5.02", "ITEM 5.02", "Item5.02", "I tem 5.02" (a split letter in the filing's HTML),
    # "Item 5.02e Compensatory ..." (a sub-item without brackets, round 3), with
    # a sub-item ("Item 5.02(e) and Item 7.01 in the Original Form 8-K" is a mention); and, for an
    # item whose title is known, a bare "5.02" or "5.02:" heading followed by that title (hand-reads
    # of F-078's 13 "no item text" filings, 23 Dec: every one was such a heading)
    pat = rf"\b{_ITEM}\s*{re.escape(item)}(?!\d)(?:[a-z](?=\W))?{_REF_SUB}[.:]?"
    title = TITLES.get(item)
    if title:
        pat += rf"|(?<![\d.$]){re.escape(item)}[.:]?(?={title})"
    found = [m for m in re.finditer(pat, flat, re.I) if not _mention(flat, _item_at(flat, m))]
    if not found:
        return None
    # F-091: a heading whose own text is nothing but the title (and page numbers) is an index line
    # ("Item No. Page 5.02 Departure of ... Officers 3 Signatures 4") or a bare heading; the item's
    # text is at a later heading. Round 2: its text runs to its own end (the next item, the
    # signatures), not only to the next heading of the same item
    # (round 3: and only up to the next heading of the same item, as in round 1: "5.02 Departure
    # of ... Officers 3 2 Item 5.02 Departure ...", Scripps)
    ends = [x.start() for x in found[1:]] + [len(flat)]
    found = [x for x, e in zip(found, ends, strict=True)
             if not title_only(_item_end(flat[x.end() : e], item), item)] or found  # fmt: skip
    # the heading followed by the item's title wins; then one with a sub-item ("Item 5.02(b). On
    # February 3, ..." after a cover page's "8-K - ITEM 5.02"); then the first
    # (round 3: not a title in quotation marks after a comma, an introduction's list of items:
    # 'presented below under Item 5.02, "Departure of ...')
    m = next(
        (
            x
            for x in found
            if title
            and re.match(title, flat[x.end() :], re.I)
            and not re.match(r",\s*[“\"]", flat[x.end() :])
        ),
        next((x for x in found if re.match(_SUB_HEAD, flat[x.end() :])), found[0]),
    )
    # round 4 (QA 23 Dec, Encision 0001079973-25-001851): repeated sub-headings of the item
    # ("Item 5.02 (a) ... Item 5.02 (b) ... Item 5.02 (c) Appointment of ...") continue it: the
    # text starts at the first of a run of headings that nothing between them ends
    i = found.index(m)
    while i > 0:
        p = found[i - 1]
        between = flat[p.end() : m.start()]
        heading = (title and re.match(title, flat[p.end() :], re.I)) or re.match(
            _SUB_HEAD, flat[p.end() :])  # fmt: skip
        # mid-sentence ('including Item 5.02(d) disclosure regarding ...' in an amendment's note,
        # 0001104659-26-081590) is a mention, not a heading
        mid = _MID.search(flat[max(0, p.start() - 30) : p.start()])
        ended = len(_item_end(between, item)) < len(between.rstrip(" .:;-–—")) - 25
        if mid or not heading or ended:
            break
        i, m = i - 1, p
    return _item_end(flat[m.end() :], item)


def _item_at(flat: str, m: re.Match) -> int:
    """Where a heading match starts, counting an "Item" just before a bare number (the bare-number
    form also matches "Item 5.02, ..." from its digits, round 3)."""
    lead = re.search(rf"\b{_ITEM}\s*$", flat[max(0, m.start() - 12) : m.start()], re.I)
    return m.start() - len(lead.group(0)) if lead else m.start()


def _mention(flat: str, at: int) -> bool:
    """An "Item N.NN" at `at` is a mention: after "under", "pursuant to", "set forth in", ... or
    inside quotation marks ('the information set forth under "Item 5.02 Departure of ..."'); a
    straight quote opens only after a space ('... of Directors." Item 7.01' closes one, round 3)."""
    before = flat[max(0, at - 30) : at]
    return bool(_BEFORE.search(before) or re.search(r"(?:[“‘]|(?:^|\s)[\"'])\s*$", before))


def _item_end(rest: str, item: str) -> str:
    """`rest` up to the next item's heading, a Form 8-K section heading or the signatures (F-091).
    A repeat of the same item ("incorporated by reference into this Item 5.02(a). The business
    background ...") never ends it, nor a mention: after "under"/"as described in"..., in quotation
    marks, or mid-sentence ("as described under Item 9.01 below") unless the number is followed by
    that item's official title ("... by reference ITEM 8.01. Other Events"), in any case."""
    heads = rf"\b{_ITEM}\s*{_NUM}(?:\([a-z]\))?[.:]?|(?<![\d.$]){_NUM}[.:]?\s*(?=[A-Z])"
    end = len(rest)
    for nxt in re.finditer(heads, rest, re.I):
        num = (nxt.group(1) or nxt.group(2)).replace(" ", "")
        if num == item or num not in ITEM_TITLES:
            continue
        after = rest[nxt.end() :]
        titled = re.match(rf"{_ALSO}\W{{0,4}}{_NEXT_TITLE[num]}", after, re.I)
        if nxt.group(2) and not titled:
            continue  # a bare number is a heading only with its title ("8.01: Other Events")
        if _mention(rest, nxt.start()):
            continue
        before = rest[max(0, nxt.start() - 30) : nxt.start()]
        if not titled and (re.match(_REF, after, re.I) is None or _MID.search(before)):
            continue  # "Item 9.01 of this report", "and Item 9.01" (round 2's _REF, kept)
        end = nxt.start()
        break
    for sec in _SECTION.finditer(rest, 0, end):
        if not _mention(rest, sec.start()):
            end = sec.start()
            break
    return _signed(rest[:end])


def _signed(text: str) -> str:
    """`text` up to the signature block: "SIGNATURES" in capitals (letter-spaced too),
    "Signature(s)" before the block's sentence, a page number or "Page" (an index line), or the
    sentence alone ("Pursuant to the requirements of the Securities Exchange Act of 1934, the
    registrant has duly caused ..."). Never a name ("Vistana Signature Experiences", "American
    Signature, Inc.") or a mid-sentence word. A heading word left at the end goes ("Item.",
    "Table of Contents")."""
    for s in _SIGNED.finditer(text):
        word = s.group(0).replace(" ", "")
        if len(word) < 11 and not word.isupper():
            after = text[s.end() : s.end() + 12]
            before = text[max(0, s.start() - 30) : s.start()]
            if word[0] != "S" or _MID.search(before) or not re.match(
                    r"\W{0,3}(?:pursuant\b|page\b|\d|$)", after, re.I):  # fmt: skip
                continue  # "the signature page thereto", a name
        # the block's sentence after a "Signature" heading the rule above let pass ("... in euro
        # Signature Pursuant to ..."): the heading word goes too
        text = re.sub(r"\s*\bS ?I ?G ?N ?A ?T ?U ?R ?E ?S?\W*$", "", text[: s.start()], flags=re.I)
        break
    return _STRAY.sub("", text)


# the caption an item's text starts with, up to its first sentence (AV-14 gate, 8 Dec: after
# leading punctuation, and whatever follows: "Officers. 2026 Omnibus ...")
_CAPTION = re.compile(r"^[^.]{0,300}?(?:officers?|agreement|assets|condition)\s*\.?\s+(?=\S)",
                      re.I)  # fmt: skip
# a cross-reference instead of the item's own words, or a start in mid-sentence
_XREF = re.compile(r"^(?:the\s+)?(?:information|disclosures?|description)\b.{0,120}?"
                   r"\b(?:set\s+forth|contained|included|reported|in\s+item|under\s+item)\b|"
                   r"^(?:the\s+)?(?:information|disclosures?)\s+(?:in|under)\s*$",
                   re.I)  # fmt: skip


def body_excerpt(body: str | None, label: str | None) -> str | None:
    """The excerpt of an 8-K item's own text: its caption dropped, None for a cross-reference,
    a fragment or a start in mid-sentence; at most 300 characters, cut at a word."""
    if not body:
        return None
    b = " ".join(body.split()).lstrip(".–—-|:;,* ")
    cap = _CAPTION.match(b)
    if cap and label and cap.group(0).split()[0].lower() == label.split()[0].lower():
        b = b[cap.end() :].lstrip(".–—-|:;,* ")
    b = b.rstrip("…").rstrip()
    if len(b) < 40 or not re.match(r"[A-Z(“\"0-9]", b) or _XREF.match(b):
        return None
    return b if len(b) <= MAX_EXCERPT else (
        b[: MAX_EXCERPT - 1].rsplit(" ", 1)[0].rstrip(",;:") + "…")  # fmt: skip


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
            return clean_title(text)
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
        if title and html_head and html_head != title and html_head.startswith(title):
            title = None  # the bold headline runs on: the text line was cut at a wrap (G9)
        ex = excerpt(text, title)
    else:
        title = None
        body = item_text(text, first) if first else None
        ex = body_excerpt(body, label)
    events, _ = dividend_events.parse(text, f.filing_date)
    return {
        "accession_number": f.accession_number, "cik": f.cik, "form_type": f.form_type,
        "filed_date": f.filing_date.isoformat(), "items": ",".join(items) or None,
        "title": title or label, "title_basis": "exhibit_heading" if title else "item_label",
        "excerpt": ex, "document_type": doc_type, "document_url": doc_url,
        "source_url": f.source_url, "html_heading": html_head, "dividend_events": events,
    }  # fmt: skip


# -- serving (docs/contracts/announcements.md) ------------------------------------------------

NOTES = [
    "The company's own words: each title is its press release's heading as written, or the 8-K "
    "item's label when no one-line heading can be read (title_basis says which); the excerpt is "
    "the release's first words from its dateline. Nothing here is a summary, a rating or a "
    "signal; open the document for the whole announcement.",
]


def as_item(a, name: str | None, ticker: str | None) -> dict:
    from app.services.form8k import ITEM_TITLES

    items = a.items.split(",") if a.items else []
    return {
        "id": f"an_{a.accession_number}", "cik": a.cik, "company_name": name, "ticker": ticker,
        "filed_date": a.filed_date.isoformat(), "items": items,
        "item_labels": [ITEM_TITLES.get(i) for i in items],
        "title": a.title, "title_basis": a.title_basis, "excerpt": a.excerpt,
        "document": {"type": a.document_type, "url": a.document_url},
        "form": a.form_type, "accession_number": a.accession_number, "source_url": a.source_url,
    }  # fmt: skip


def search(db, ciks: list[str], from_=None, to=None, items: list[str] | None = None,
           as_of=None, limit: int = 50, offset: int = 0) -> tuple[list[dict], bool]:  # fmt: skip
    """Newest first (filed date, then accession) for these companies; (rows, has_more)."""
    from sqlalchemy import or_, select

    from app.db.models import Announcement, Company

    q = (select(Announcement, Company.legal_name, Company.ticker)
         .join(Company, Company.cik == Announcement.cik)
         .where(Announcement.cik.in_(ciks)))  # fmt: skip
    if from_:
        q = q.where(Announcement.filed_date >= from_)
    if to:
        q = q.where(Announcement.filed_date <= to)
    if as_of:
        q = q.where(Announcement.filed_date <= as_of)
    if items:
        q = q.where(or_(*[Announcement.items.like(f"%{i}%") for i in items]))
    q = q.order_by(Announcement.filed_date.desc(), Announcement.accession_number.desc())
    rows = db.execute(q.offset(offset).limit(limit + 1)).all()
    return [as_item(a, n, t) for a, n, t in rows[:limit]], len(rows) > limit
