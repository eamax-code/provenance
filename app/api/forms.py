"""Helpers for the plain server-rendered forms (MCP sign-in consent, device code, upgrade): the
/account/ session, a CSRF token bound to it, the same-origin rule, bounded form reading, and
running database work in the thread pool with a session of its own."""

from __future__ import annotations

import hashlib
import hmac
import uuid
from urllib.parse import urlsplit

from fastapi import Request
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.api.routes_account import SESSION_COOKIE
from app.core.config import Settings
from app.core.errors import APIError
from app.db.session import session_factory
from app.services import accounts

MAX_FORM_BYTES = 16 * 1024


def csrf(settings: Settings, session_id: uuid.UUID, purpose: str) -> str:
    msg = f"oauth-form:{session_id}:{purpose}".encode()
    return hmac.new(settings.api_key_pepper.encode(), msg, hashlib.sha256).hexdigest()


def csrf_ok(settings: Settings, session_id: uuid.UUID, purpose: str, given: str | None) -> bool:
    if not given:
        return False
    # bytes, so a non-ASCII token is a mismatch, not an error (QA F-026)
    return hmac.compare_digest(
        csrf(settings, session_id, purpose).encode(), given.encode("utf-8", "replace")
    )


def same_origin(request: Request) -> bool:
    origin = request.headers.get("origin") or request.headers.get("referer")
    return bool(origin) and urlsplit(origin).netloc == request.url.netloc


async def read_form(request: Request) -> list[tuple[str, str]]:
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > MAX_FORM_BYTES:
        raise APIError(413, "payload_too_large", "The request body is too large.")
    form = await request.form()
    return [(k, v) for k, v in form.multi_items() if isinstance(v, str)]


async def in_thread(fn, *args):
    """Run fn(db, *args) in the thread pool with its own session, committed when it returns: an
    OAuth error answer can still carry writes that must stay (a revoked family, a poll time).
    The session (and its connection) exists only for the call."""

    def run():
        db = session_factory()()
        try:
            out = fn(db, *args)
            db.commit()
            return out
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    return await run_in_threadpool(run)


def signed_in(db: Session, request: Request):
    return accounts.session_account(db, request.cookies.get(SESSION_COOKIE))
