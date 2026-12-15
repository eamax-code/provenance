"""Officer changes within minutes of filing (ticket 20).

EDGAR's latest-filings feed (`browse-edgar?action=getcurrent&type=8-K&output=atom`) lists each new
8-K about two minutes after the SEC accepts it, with its item codes. Every
CURRENT_8K_POLL_SECONDS this job reads the feed once and, for each 8-K with item 5.02 not read
yet, loads the company's filings (without its XBRL facts), reads the 5.02 section and extracts
the changes with their evidence. They reach the event feed as `sec.officer_change` events.

SEC fair access: one feed request per poll (cached with ETag) plus two requests per new 5.02 filing
(the company's submissions and the 8-K document), well under ten a second.

Item 5.07, by rules (ticket 21, PM 15 Dec): for an 8-K with item 5.07 from an issuer with a director
known not to stand for re-election (a 5.02 change filed within R3's 15 months), the 5.07 section
is stored the same way, so `filed_ends` R3 closes the director role at the annual meeting it
reports, with the model off. No other 5.07 is read: it would cost reads and end nothing.
"""

from __future__ import annotations

import html
import logging
import re
import time
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.logging import log_event
from app.db.models import Filing, FilingSection, OfficerChange
from app.services import officer_changes, section_fetch
from app.services.filed_ends import R3_WINDOW
from app.services.form8k import LEADERSHIP_ITEM
from app.services.ingestion import ingest_company
from app.services.sec_client import SecClient, SecClientError

logger = logging.getLogger("app.jobs.current_8k")
VOTES_ITEM = "5.07"
FEED_URL = (
    "https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type=8-K&company=&dateb="
    "&owner=include&start=0&count=100&output=atom"
)
_ENTRY = re.compile(r"<entry>(.*?)</entry>", re.S)
_TITLE = re.compile(r"<title>(.*?)</title>", re.S)
_FILER = re.compile(r"^(?P<form>\S+) - (?P<name>.*) \((?P<cik>\d{10})\) \((?P<role>[^)]*)\)$")
_ACCESSION = re.compile(r"accession-number=(\d{10}-\d{2}-\d{6})")
_ITEM = re.compile(r"Item (\d{1,2}\.\d{2})")
_UPDATED = re.compile(r"<updated>(.*?)</updated>")


@dataclass(frozen=True)
class CurrentFiling:
    cik: str
    company: str
    form: str
    accession_number: str
    items: tuple[str, ...]
    updated: datetime | None


def parse_feed(text: str) -> list[CurrentFiling]:
    """Entries of the latest-filings Atom feed; filer entries only (not reporting owners)."""
    out: list[CurrentFiling] = []
    for body in _ENTRY.findall(text):
        title = _TITLE.search(body)
        acc = _ACCESSION.search(body)
        if not title or not acc:
            continue
        m = _FILER.match(html.unescape(title.group(1)).strip())
        if not m or m.group("role") != "Filer":
            continue
        upd = _UPDATED.search(body)
        try:
            updated = datetime.fromisoformat(upd.group(1)) if upd else None
        except ValueError:
            updated = None
        out.append(
            CurrentFiling(
                cik=m.group("cik"),
                company=m.group("name"),
                form=m.group("form"),
                accession_number=acc.group(1),
                items=tuple(dict.fromkeys(_ITEM.findall(html.unescape(body)))),
                updated=updated,
            )
        )
    return out


def _already_read(db: Session, accession: str) -> bool:
    """A 5.02 section is stored, and is not a failed fetch due again (section_fetch)."""
    from datetime import UTC, datetime

    from app.services import section_fetch

    row = db.scalar(
        select(FilingSection).where(
            FilingSection.accession_number == accession,
            FilingSection.item == LEADERSHIP_ITEM,
        )
    )
    return not section_fetch.needs_fetch(row, datetime.now(UTC))


def _awaits_meeting(db: Session, cik: str) -> bool:
    """The issuer has a director known not to stand (an item 5.02 change filed within R3's window),
    so its next 5.07 can end a role."""
    since = datetime.now(UTC).date() - R3_WINDOW
    return db.scalar(select(OfficerChange.id).where(
        OfficerChange.cik == cik, OfficerChange.change_type == "not_standing_for_reelection",
        OfficerChange.filing_date >= since).limit(1)) is not None  # fmt: skip


def _filing(db: Session, sec: SecClient, entry, summary: dict) -> Filing | None:
    """The feed entry's filing, loading the company's filings (no XBRL facts) when it is new."""
    filing = db.scalar(select(Filing).where(Filing.accession_number == entry.accession_number))
    if filing is None:
        try:
            ingest_company(db, sec, entry.cik, include_facts=False, history_pages=0)
        except SecClientError as exc:
            log_event(logger, logging.WARNING, "8-K filer ingest failed", cik=entry.cik,
                      error=str(exc))  # fmt: skip
            summary["errors"] += 1
            return None
        filing = db.scalar(select(Filing).where(Filing.accession_number == entry.accession_number))
    return filing  # None: not in the submissions yet; the next poll tries again


def _read_votes(db: Session, sec: SecClient, entry, summary: dict) -> None:
    """Store the 5.07 section of an issuer whose next annual meeting can end a director role."""
    summary["with_507"] += 1
    if not _awaits_meeting(db, entry.cik):
        return
    row = db.scalar(select(FilingSection).where(
        FilingSection.accession_number == entry.accession_number,
        FilingSection.item == VOTES_ITEM))  # fmt: skip
    if not section_fetch.needs_fetch(row, datetime.now(UTC)):
        return
    filing = _filing(db, sec, entry, summary)
    if filing is None:
        return
    if officer_changes._fetch_section(db, sec, filing, item=VOTES_ITEM, row=row) is not None:
        summary["read_507"] += 1
        db.commit()


def run_once(db: Session, settings: Settings, sec: SecClient, llm=None) -> dict:
    summary = {"entries": 0, "with_502": 0, "read": 0, "extracted": 0, "with_507": 0,
               "read_507": 0, "errors": 0}  # fmt: skip
    try:
        feed = sec.get_text(FEED_URL)
    except SecClientError as exc:
        log_event(logger, logging.WARNING, "current 8-K feed unavailable", error=str(exc))
        summary["errors"] += 1
        return summary
    entries = parse_feed(feed.data)
    summary["entries"] = len(entries)
    for entry in entries:
        if entry.form not in ("8-K", "8-K/A"):
            continue
        if VOTES_ITEM in entry.items:
            _read_votes(db, sec, entry, summary)
        if LEADERSHIP_ITEM not in entry.items:
            continue
        summary["with_502"] += 1
        if _already_read(db, entry.accession_number):
            continue
        filing = _filing(db, sec, entry, summary)
        if filing is None:
            continue
        done = officer_changes.ensure_extracted(db, [filing], sec=sec, llm=llm)
        summary["read"] += done["fetched"]
        summary["extracted"] += done["extracted"]
    log_event(logger, logging.INFO, "current 8-K poll", **summary)
    return summary


def run_forever(session_maker, settings: Settings) -> None:
    from app.services.llm import LocalLLM

    sec = SecClient(settings)
    llm = LocalLLM(settings) if settings.llm_enabled else None
    while True:
        db = session_maker()
        try:
            run_once(db, settings, sec, llm)
        except Exception:  # noqa: BLE001 - the loop must survive one bad poll
            logger.exception("current 8-K poll crashed")
            db.rollback()
        finally:
            db.close()
        time.sleep(settings.current_8k_poll_seconds)
