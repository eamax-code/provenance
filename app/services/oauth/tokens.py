"""OAuth tokens for the MCP server: opaque random strings, stored as peppered hashes only.

- Access tokens ("pvat_...") last at most an hour and are bound to one resource, this server's
  MCP endpoint (RFC 8707): the MCP route accepts a token only when its stored resource is the
  endpoint's own URL. Refresh tokens ("pvrt_...") rotate on every use; a used one presented again
  revokes its whole family (every token of that grant).
- Scopes follow the plan: "mcp" on every plan, and "mcp:<plan>" for each paid plan at or below
  the account's (mcp:analyst, mcp:builder, mcp:team). A token never holds more than the plan gave.
- Every agent of an account acts through one API key made for them ("prv_oauth_" prefix, label
  "MCP sign-in (agents)"; its secret is thrown away at once, so it cannot be used directly). All
  the account's agents share its quota and rate limit, it counts toward the plan's keys (QA
  F-019), its plan is the account's plan at every request (QA F-022), and revoking it on
  /account/ ends every agent's access.
"""

from __future__ import annotations

import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core import plans
from app.core.config import Settings
from app.core.security import generate_api_key, hash_api_key
from app.db.models import Account, ApiKey, AuditEvent, OAuthToken
from app.services.billing.catalog import SELLABLE

ACCESS_PREFIX = "pvat_"
REFRESH_PREFIX = "pvrt_"
OAUTH_KEY_ENV = "oauth"  # API keys made for a grant: prv_oauth_<8>...
AGENT_KEY_LABEL = "MCP sign-in (agents)"
BASE_SCOPE = "mcp"
PLAN_SCOPES = tuple(f"mcp:{p}" for p in SELLABLE)
SCOPES = (BASE_SCOPE, *PLAN_SCOPES)


def now() -> datetime:
    return datetime.now(UTC)


def token_hash(raw: str, settings: Settings) -> str:
    return hash_api_key("oauth:" + raw, settings.api_key_pepper)


def new_token(prefix: str) -> str:
    return prefix + secrets.token_urlsafe(32)


def _rank(plan: str) -> int:
    return plans.PLAN_RANK.index(plan) if plan in plans.PLAN_RANK else 0


def scopes_for_plan(plan: str) -> list[str]:
    return [BASE_SCOPE] + [f"mcp:{p}" for p in SELLABLE if _rank(p) <= _rank(plan)]


def grantable(requested: str | None, plan: str) -> str:
    """The scope a grant gets: what was asked for (everything when nothing was) that the plan
    allows, always with the base scope."""
    allowed = scopes_for_plan(plan)
    asked = (requested or "").split() or allowed
    return " ".join(s for s in allowed if s in asked or s == BASE_SCOPE)


def plan_needed(scope: str) -> str | None:
    return scope.removeprefix("mcp:") if scope in PLAN_SCOPES else None


def is_oauth_key(key: ApiKey) -> bool:
    return key.key_prefix.startswith(f"prv_{OAUTH_KEY_ENV}_")


def account_plan(db: Session, account: Account) -> str:
    """The plan an agent signing in gets: the account's billing plan, or a better plan an
    operator gave one of its keys (pilot, enterprise); never anything a client said."""
    from app.services.accounts import account_keys, best_plan
    from app.services.billing import service as billing

    granted = best_plan([k for k in account_keys(db, account) if not is_oauth_key(k)])
    billed = billing.entitled_plan(db, account)
    return max(granted, billed, key=_rank)


class NoKeySlot(Exception):
    """The account has the most keys its plan allows; an agent cannot get one (QA F-019)."""


def agent_key(db: Session, account: Account) -> ApiKey | None:
    from app.services.accounts import account_keys

    return next((k for k in account_keys(db, account) if k.is_active and is_oauth_key(k)), None)


def agent_slot_free(db: Session, settings: Settings, account: Account) -> bool:
    """The account can sign in an agent: it already has its agents' key, or it has room for one
    more key on its plan (the agents' key counts as a key like any other)."""
    from app.core.config import plan_limits
    from app.services.accounts import account_keys, best_plan

    if agent_key(db, account) is not None:
        return True
    manual = [k for k in account_keys(db, account) if k.is_active and not is_oauth_key(k)]
    limit = min(
        settings.account_max_active_keys, plan_limits(best_plan(manual), settings)["max_keys"]
    )
    return len(manual) < limit


def sync_agent_plan(db: Session, account: Account, key: ApiKey) -> str:
    """The agents' key holds the account's plan now (QA F-022): a revoked pilot key, a lapsed
    subscription or an upgrade shows on the next request, not only at the next sign-in."""
    plan = account_plan(db, account)
    if key.plan != plan:
        db.add(
            AuditEvent(
                actor="oauth",
                action=f"api_key.plan:{key.plan}->{plan}",
                subject_type="api_key",
                subject_id=str(key.id),
                occurred_at=now(),
            )
        )
        key.plan = plan
        db.flush()
    return plan


def grant_key(db: Session, settings: Settings, account: Account) -> ApiKey:
    """The one key every agent of the account acts through (QA F-019: one quota and one rate
    limit for all of them, and it counts toward the plan's keys). Made on first sign-in;
    NoKeySlot when the plan's keys are all in use."""
    key = agent_key(db, account)
    if key is not None:
        sync_agent_plan(db, account, key)
        return key
    if not agent_slot_free(db, settings, account):
        raise NoKeySlot()
    generated = generate_api_key(settings.api_key_pepper, env=OAUTH_KEY_ENV)  # secret discarded
    key = ApiKey(
        owner_email=account.email,
        key_prefix=generated.key_prefix,
        key_hash=generated.key_hash,
        plan=account_plan(db, account),
        label=AGENT_KEY_LABEL,
        is_active=True,
        created_at=now(),
    )
    db.add(key)
    db.flush()
    db.add(
        AuditEvent(
            actor=f"account:{account.id}",
            action="api_key.created_for_oauth",
            subject_type="api_key",
            subject_id=str(key.id),
            occurred_at=now(),
        )
    )
    db.flush()
    return key


def revoke_family(db: Session, family_id: uuid.UUID, reason: str) -> int:
    count = db.execute(
        update(OAuthToken)
        .where(OAuthToken.family_id == family_id, OAuthToken.revoked_at.is_(None))
        .values(revoked_at=now())
    ).rowcount
    db.add(
        AuditEvent(
            actor="oauth",
            action=f"oauth.family_revoked:{reason}",
            subject_type="oauth_grant",
            subject_id=str(family_id),
            occurred_at=now(),
        )
    )
    db.flush()
    return count


@dataclass(frozen=True)
class Principal:
    """Who an MCP request acts for, from a valid access token."""

    token_id: uuid.UUID
    account_id: uuid.UUID
    api_key_id: uuid.UUID
    scope: frozenset[str]
    plan: str


def validate_access(
    db: Session, settings: Settings, raw: str, resource: str
) -> tuple[Principal | None, str]:
    """(principal, "") for a usable token, else (None, why): unknown, expired, revoked, for
    another resource, or its key revoked."""
    if not raw.startswith(ACCESS_PREFIX) or len(raw) > 200:
        return None, "not an access token"
    row = db.scalar(
        select(OAuthToken).where(OAuthToken.access_token_hash == token_hash(raw, settings))
    )
    if row is None:
        return None, "unknown token"
    if row.revoked_at is not None or row.rotated_at is not None:
        return None, "revoked"
    if row.access_expires_at <= now():
        return None, "expired"
    if row.resource.rstrip("/") != resource.rstrip("/"):
        return None, "issued for another resource"
    key = db.get(ApiKey, row.api_key_id)
    if key is None or not key.is_active or key.revoked_at is not None:
        return None, "the grant's key was revoked"
    account = db.get(Account, row.account_id)
    plan = sync_agent_plan(db, account, key) if account is not None else key.plan
    return Principal(row.id, row.account_id, row.api_key_id, frozenset(row.scope.split()), plan), ""


def purge_expired(db: Session, when: datetime | None = None) -> dict[str, int]:
    """Daily housekeeping (the poller's purge): codes and device codes a day past expiry, and
    tokens a week past the end of their refresh token (a rotated one is kept until then, so a
    reuse is still recognised)."""
    from datetime import timedelta

    from sqlalchemy import and_, delete, or_

    from app.db.models import OAuthAuthorizationCode, OAuthDeviceCode

    when = when or now()
    day, week = when - timedelta(days=1), when - timedelta(days=7)
    codes = db.execute(
        delete(OAuthAuthorizationCode).where(OAuthAuthorizationCode.expires_at < day)
    ).rowcount
    devices = db.execute(delete(OAuthDeviceCode).where(OAuthDeviceCode.expires_at < day)).rowcount
    tokens = db.execute(
        delete(OAuthToken).where(
            or_(
                OAuthToken.refresh_expires_at < week,
                and_(OAuthToken.refresh_expires_at.is_(None), OAuthToken.access_expires_at < week),
            )
        )
    ).rowcount
    db.commit()
    return {
        "oauth_codes": int(codes),
        "oauth_device_codes": int(devices),
        "oauth_tokens": int(tokens),
    }
