"""Application settings loaded from environment variables / .env.

All secrets come from the environment. Nothing here is logged in full.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.plans import PLANS, REQUESTABLE_PLANS, limits_of

_PLACEHOLDER_DOMAINS = ("@example.com", "@example.org", "@example.net", "replace-with")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
        # an empty line (NAME=) means the default: deploy/.env.prod.example lists every name
        # empty, and LLM_ENABLED= would otherwise fail as a boolean (P7)
        env_ignore_empty=True,
    )

    app_env: Literal["development", "test", "staging", "production"] = "development"
    app_name: str = "Provenance"
    # Public origin for the sitemap and robots.txt, e.g. https://provenance.example; empty uses the
    # request's own host.
    public_base_url: str = ""
    # Browser origins allowed to call the API directly (comma-separated); empty means same-origin
    # only. Keys belong on a server, so most deployments leave this empty.
    cors_allow_origins: str = ""
    app_version: str = "0.2.0"  # DX-4: bumped with each release of the API document
    log_level: str = "INFO"
    log_json: bool = True

    database_url: str = "sqlite:///./dev.sqlite3"

    # SEC fair-access settings
    sec_user_agent: str = ""
    sec_min_request_interval_seconds: float = 0.25
    # one budget for every process on this machine that uses the contact UA (SEC allows 10/s)
    sec_max_requests_per_second: float = 4.0  # 0 turns it off; never above 4 (MachineLimiter)
    sec_rate_file: str = "~/.cache/provenance/sec-rate"
    # production: the volume every container that reads SEC mounts, holding the rate file and its
    # .403 and .halt neighbours, so all of them share one 4/s budget and one halt (P1, 10 Dec)
    sec_state_dir: str = ""
    sec_timeout_seconds: float = 20.0
    sec_max_retries: int = 5
    sec_max_response_bytes: int = 50 * 1024 * 1024
    sec_cache_dir: str = ".sec_cache"
    # single-run locks used without PostgreSQL (PostgreSQL uses advisory locks)
    poll_lock_file: str = ".poll_sec.lock"
    markets_lock_file: str = ".markets_daily.lock"
    tracker_lock_file: str = ".track_filings.lock"
    sec_base_data_url: str = "https://data.sec.gov"
    sec_base_www_url: str = "https://www.sec.gov"
    sec_live_tests: bool = False
    # Nightly SEC bulk archives (all filers in two downloads); stored here between runs
    sec_bulk_dir: str = ".sec_bulk"
    sec_bulk_max_bytes: int = 6 * 1024 * 1024 * 1024

    ingestion_poll_interval_seconds: int = 300
    current_8k_poll_seconds: int = 45  # scripts/poll_current_8k.py (officer changes, ticket 20)
    # Newly detected filings older than this are treated as backfill and never notified
    notify_max_filing_age_days: int = 30
    # Universe (bulk coverage) settings
    universe_refresh_interval_seconds: int = 6 * 3600
    universe_request_budget_per_run: int = 400
    universe_max_consecutive_failures: int = 10
    sec_filings_history_pages: int = 0
    freshness_stale_after_seconds: int = 24 * 3600
    on_demand_ingestion_enabled: bool = True
    # International listings (Canada/Europe/UK) sources
    markets_user_agent: str = ""  # defaults to SEC_USER_AGENT
    markets_timeout_seconds: float = 60.0
    markets_cache_dir: str = ".markets_cache"
    markets_sources_enabled: str = (
        "esma_firds,fca_firds,gleif"  # comma list; exchange adapters opt-in
    )
    markets_firds_days_back: int = 3
    markets_gleif_lookups_per_run: int = 50  # API calls of up to 200 LEIs each
    markets_gleif_refresh_days: int = 30
    # Daily scheduler: the poller runs all enabled sources once per UTC day after this hour
    # (ESMA and FCA publish deltas by 09:00 CET/UTC). Set false where a platform cron runs it.
    # Connections graph (ADR 0011): new insider data sets and showcase sources, once a day
    connections_daily_enabled: bool = True
    # Filings tracker (ADR 0012): EDGAR's latest filings every hour, the daily index once a day;
    # refreshes covered companies and adds companies going public
    filings_tracker_enabled: bool = True
    # F-038: the poller rebuilds the leadership withheld slots once a UTC day (refusal guards)
    leadership_refresh_enabled: bool = True
    # F-061: the nightly refresh first reads missing item 5.02 texts from SEC (one reader, capped)
    leadership_text_fetch_enabled: bool = True
    filings_tracker_interval_seconds: int = 3600
    filings_tracker_feed_pages: int = 25  # 100 filings a page; the feed keeps about 2,000
    filings_tracker_max_companies: int = 1500  # refreshed or added per run; the rest wait
    markets_daily_enabled: bool = True
    # NP-1..4: the nonprofit and charity routes (/v1/nonprofits*, /v1/charities*). Off until the
    # data is loaded and gated: off, they are not mounted (404), not in the OpenAPI or llms.txt
    nonprofits_enabled: bool = True  # on since the IRS and CRA data loaded (7 Dec)
    markets_daily_hour_utc: int = 10
    # Public demo key ("demo"): read-only endpoints, showcase companies, small pages, per-IP limits
    demo_key_enabled: bool = True
    # per client address (PM, 15 Dec: a company page sends about 6 demo requests; 20 a minute and
    # 300 a day gave 3-4 pages a minute and about 50 a day, less behind a shared address)
    demo_rate_limit_per_minute: int = 60
    demo_requests_per_day: int = 1500
    demo_requests_per_minute_all: int = 1200  # all demo callers together; 0 turns it off
    demo_max_limit: int = 10
    # Event feed (ADR 0007): rows reach readers only after settling, so no committed event is
    # skipped by a reader that has already moved past its publication time.
    events_settle_seconds: float = 5.0
    events_stream_poll_seconds: float = 2.0
    events_stream_heartbeat_seconds: float = 15.0
    events_stream_max_seconds: float = 900.0
    events_max_since_days: int = 30
    # Local language model (Ollama API) for the company-intelligence chat and extraction.
    # Off by default; the chat still returns the deterministic brief without it.
    llm_enabled: bool = False
    # "ollama" (a model on our own host) or "openai" (any OpenAI-compatible chat completions API,
    # e.g. a hosted model; set LLM_BASE_URL to its /v1 root and LLM_API_KEY). GH #13.
    llm_provider: Literal["ollama", "openai"] = "ollama"
    llm_api_key: str = ""
    llm_base_url: str = "http://127.0.0.1:11434"
    llm_model: str = "qwen3:4b-instruct"
    llm_timeout_seconds: float = 90.0
    llm_max_answer_tokens: int = 700
    # Prompt window; prospectus passages need more than Ollama's default.
    llm_context_tokens: int = 8192
    # Forecasts: a reasoning model thinks over the figures, filings and news before answering.
    llm_reasoning_model: str = "qwen3:30b-a3b"
    llm_reasoning_timeout_seconds: float = 300.0
    # SEC-01 M-2: model calls in flight at once in this process; over it, chat answers 503
    llm_max_concurrency: int = Field(4, ge=1, le=64)
    llm_reasoning_tokens: int = 2500
    # The chat routes and the /chat/ page (P7, owner 11 Dec: off at launch). Unset means off in
    # production and on elsewhere; off, they answer 404 and /v1/stats reports features.chat false.
    chat_enabled: bool | None = None
    # F-042 (PM and QA, 23 Dec): metrics a point-in-time screen (/v1/facts/screen?as_of=) refuses
    # at launch, as the metric or a column (comma list; production's in deploy/.env.prod.example).
    # They failed QA's dated timing on the production box; empty (the default) refuses none
    dated_screen_blocked: str = ""
    # Headlines for forecasts (Google News RSS; personal, non-commercial use only).
    news_enabled: bool = True
    # "google_rss" is personal, non-commercial use only (development); "gdelt" is the GDELT
    # Project's open index, free for commercial use with attribution (production). GH #14.
    news_provider: Literal["google_rss", "gdelt"] = "google_rss"
    news_cache_dir: str = ".news_cache"
    news_cache_hours: float = 6.0
    news_timeout_seconds: float = 10.0
    chat_rate_limit_per_minute: int = 10
    # Questions a day per key (or per address for the demo key): every answer can run a model.
    chat_requests_per_day: int = 200
    # Public statistics are served from a stored snapshot (P-01), refreshed in the background
    # by the web process every N seconds (0: only the poller refreshes it).
    stats_refresh_seconds: int = 45
    # G-1: expand the showcase companies' graph neighbourhoods at start (in-process cache)
    graph_prewarm_showcase: bool = False
    # Accounts (GH #15): one-time sign-in links by email, then a session cookie.
    sign_in_link_minutes: int = 15
    account_session_days: int = 30
    sign_in_per_email_per_hour: int = 5
    sign_in_per_ip_per_hour: int = 20
    account_max_active_keys: int = 100  # ceiling; the plan sets the real number (G-01)
    # Read 8-K item 5.02 text from EDGAR when a chat question needs it (needs SEC_USER_AGENT).
    officer_extraction_enabled: bool = True
    # Read a company's latest S-1/F-1 prospectus from EDGAR when a chat question needs it.
    prospectus_reading_enabled: bool = True
    # POC (issue #7): clean chatbot residue from model answers (blader/humanizer patterns).
    chat_humanize: bool = True
    # Public website showcase: explicit CIK list, or the most recently filed ingested companies
    public_showcase_ciks: str = ""
    public_showcase_limit: int = 12

    # Security
    api_key_pepper: str = ""
    webhook_signing_secret: str = ""
    admin_token: str = ""
    # SEC-01 H-1: proxies in front of the app that append the peer they saw to X-Forwarded-For
    # (Fly or Render: 1). The client address is the Nth entry from the right; entries further
    # left are client-written and never trusted. 0: no proxy, the socket peer is the client.
    trusted_proxy_hops: int = Field(1, ge=0, le=5)

    # Limits
    max_export_rows: int = 1000
    default_rate_limit_per_minute: int = 60
    # per-address limits on the keyless endpoints; 0 keeps the built-in value (public 60, stats
    # 30). A load test from one address raises them on its own instance only.
    public_rate_limit_per_minute: int = 0
    stats_rate_limit_per_minute: int = 0
    default_monthly_request_quota: int = 10_000

    # Webhooks
    webhook_timeout_seconds: float = 5.0
    webhook_max_attempts: int = 6
    webhook_retry_base_seconds: float = 30.0
    webhook_allow_private_destinations: bool = False

    # Email (optional)
    # "console" logs messages instead of sending them: development only, never in production.
    email_provider: Literal["none", "smtp", "console"] = "none"
    email_from: str = ""
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_use_tls: bool = True

    # Billing (payments stage 1, 22 Dec): off unless a provider and its keys are set; off, the
    # billing endpoints answer 503 billing_not_enabled. Stripe is the primary provider; Polar (a
    # merchant of record) the fallback behind the same interface (app/services/billing).
    billing_provider: Literal["none", "stripe", "polar"] = "none"
    stripe_secret_key: str = ""
    stripe_webhook_secret: str = ""
    stripe_api_version: str = ""  # optional Stripe-Version pin; empty: the account's default
    polar_access_token: str = ""
    polar_webhook_secret: str = ""
    polar_server: Literal["sandbox", "production"] = "sandbox"
    # The provider's id for each paid plan and interval (a Stripe price, a Polar product); the
    # amounts are set at the provider from app/core/plans.py (scripts/billing_catalog.py checks)
    billing_price_analyst_monthly: str = ""
    billing_price_analyst_yearly: str = ""
    billing_price_builder_monthly: str = ""
    billing_price_builder_yearly: str = ""
    billing_price_team_monthly: str = ""
    billing_price_team_yearly: str = ""
    # the launch offer, one per plan (a Stripe coupon, a Polar discount): list minus launch price
    # off, for LAUNCH_MONTHS months, monthly only; applied only while plans.py says it runs
    billing_launch_coupon_analyst: str = ""
    billing_launch_coupon_builder: str = ""
    billing_launch_coupon_team: str = ""
    billing_grace_days: int = Field(7, ge=0, le=30)  # a failed payment keeps the plan this long
    billing_webhook_tolerance_seconds: int = Field(300, ge=30, le=900)

    # OAuth 2.1 for the MCP server (agents sign in; the Free plan at once). Unset (or blank) means
    # off in production and on elsewhere (PM, 23 Dec: off at launch until QA passes it). Off: no
    # metadata, the /oauth routes are not mounted, and /mcp takes API keys only, as before.
    oauth_enabled: bool | None = None
    # /mcp without any credential: the demo key, as published on /developers/ (true), or 401 with
    # WWW-Authenticate so MCP clients start the OAuth sign-in (false: the go-live choice).
    mcp_anonymous_demo: bool = True
    oauth_access_token_seconds: int = Field(3600, ge=60, le=3600)  # at most an hour
    oauth_refresh_token_days: int = Field(30, ge=1, le=90)
    oauth_dcr_enabled: bool = True  # dynamic client registration, deprecated by MCP 2026-07-28

    # Where rate-limit counters live: "auto" (the database on PostgreSQL, so replicas share
    # them), "memory" (per process) or "database".
    rate_limit_store: str = "auto"
    # Operator alerts (Slack or Discord incoming webhook); empty sends nothing.
    alert_webhook_url: str = ""
    alert_repeat_seconds: int = 3600
    # The poller purges old usage, deliveries and rate-limit windows once a UTC day.
    retention_enabled: bool = True
    usage_retention_days: int = 90
    delivery_retention_days: int = 90

    @field_validator("sec_user_agent")
    @classmethod
    def _validate_user_agent(cls, v: str) -> str:
        return v.strip()

    @property
    def email_configured(self) -> bool:
        return self.email_provider == "smtp" and bool(self.smtp_host and self.email_from)

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    def billing_problem(self) -> str | None:
        """Why billing is off with a provider named (no secret values); None when it is usable or
        when no provider is named."""
        if self.billing_provider == "stripe":
            if not (self.stripe_secret_key and self.stripe_webhook_secret):
                return "BILLING_PROVIDER=stripe needs STRIPE_SECRET_KEY and STRIPE_WEBHOOK_SECRET"
        elif self.billing_provider == "polar":
            if not (self.polar_access_token and self.polar_webhook_secret):
                return "BILLING_PROVIDER=polar needs POLAR_ACCESS_TOKEN and POLAR_WEBHOOK_SECRET"
        else:
            return None
        names = [f"billing_price_{p}_{i}" for p in ("analyst", "builder", "team")
                 for i in ("monthly", "yearly")]  # fmt: skip
        missing = [n.upper() for n in names if not getattr(self, n)]
        if missing:  # QA F-079: every plan and interval the pricing page sells, not any one
            return "billing needs all six prices; missing: " + ", ".join(missing)
        return None

    @property
    def billing_enabled(self) -> bool:
        return self.billing_provider != "none" and self.billing_problem() is None

    @property
    def dated_screen_blocked_metrics(self) -> frozenset[str]:
        return frozenset(m.strip() for m in self.dated_screen_blocked.split(",") if m.strip())

    @property
    def chat_on(self) -> bool:
        return (not self.is_production) if self.chat_enabled is None else self.chat_enabled

    @property
    def oauth_on(self) -> bool:
        return (not self.is_production) if self.oauth_enabled is None else self.oauth_enabled

    def startup_warnings(self) -> list[str]:
        """Logged at startup in production: settings that are safe only if they match the
        deployment (no secret values)."""
        if not self.is_production:
            return []
        out = [
            f"TRUSTED_PROXY_HOPS={self.trusted_proxy_hops}: client addresses are the "
            f"X-Forwarded-For entry {self.trusted_proxy_hops} from the right; this must equal the "
            "number of proxies in front that append to it (0 when the app is reached directly), "
            "or a caller can choose its own rate-limit address"
        ]
        if self.news_enabled and not self.chat_on:
            # headlines feed only chat's forecasts (PM, 11 Dec)
            out.append("NEWS_ENABLED is on while CHAT_ENABLED is off: headlines feed only chat, "
                       "so news fetches serve nothing; turning news on also needs the "
                       "data-sources page to name GDELT again")  # fmt: skip
        if self.billing_provider == "stripe" and self.stripe_secret_key.startswith("sk_test_"):
            out.append("STRIPE_SECRET_KEY is a test-mode key: checkout takes no real payments")
        if self.billing_provider == "polar" and self.polar_server == "sandbox":
            out.append("POLAR_SERVER=sandbox: checkout takes no real payments")
        if self.billing_enabled:  # QA F-079: without its coupon a launch customer pays list
            from app.core import plans

            gaps = [f"BILLING_LAUNCH_COUPON_{n.upper()}" for n in ("analyst", "builder", "team")
                    if plans.PLANS[n].launch_price_usd_per_month
                    and not getattr(self, f"billing_launch_coupon_{n}")]  # fmt: skip
            if gaps:
                out.append("billing is on without a launch coupon for: " + ", ".join(gaps)
                           + "; those plans' launch customers would pay list")  # fmt: skip
        return out

    def fatal_problems(self) -> list[str]:
        """Settings the app refuses to start without (no secret values)."""
        problems = []
        if self.is_production and not self.public_base_url.startswith("https://"):
            # SEC-01 H-2: absolute links (sign-in emails) never come from the request's Host
            problems.append(
                "PUBLIC_BASE_URL must be set to the site's https:// origin in production"
            )
        if self.is_production and self.admin_token and len(self.admin_token) < 32:
            # an empty token disables the admin routes, which is safe (SEC-01 L-4)
            problems.append("ADMIN_TOKEN must be at least 32 characters in production")
        if self.is_production and (self.log_level or "").strip().upper() == "DEBUG":
            # debug logs carry request detail (P1, 10 Dec)
            problems.append("LOG_LEVEL=DEBUG is not allowed in production; use INFO or WARNING")
        if self.is_production and self._sec_contact_problem():
            problems.append(self._sec_contact_problem())
        if self.is_production and (p := self._sec_state_problem()):
            problems.append(p)
        if self.is_production and not self.llm_enabled:
            # nothing configured without a purpose (PM, 11 Dec): a model address or key with
            # the model off is a mistake waiting to be switched on
            for name in ("llm_provider", "llm_base_url", "llm_api_key"):
                if name in self.model_fields_set:
                    problems.append(f"{name.upper()} is set but LLM_ENABLED is false; remove it "
                                    "or turn the model on")  # fmt: skip
        return problems

    def _sec_state_problem(self) -> str | None:
        """The SEC fair-access state must be one shared, mounted directory in production: a
        per-container home directory would give each container its own budget and halt file."""
        import os
        from pathlib import Path

        if self.sec_max_requests_per_second <= 0:  # 0 turns off the limiter and the halt file
            return ("SEC_MAX_REQUESTS_PER_SECOND must be above 0 in production (the shared 4/s "
                    "budget and the 403 halt file)")  # fmt: skip
        if not self.sec_state_dir:
            return "SEC_STATE_DIR must be set in production (the volume shared by SEC readers)"
        state = Path(self.sec_state_dir).expanduser().resolve()
        if not os.path.ismount(state):
            return "SEC_STATE_DIR must be a mounted volume shared by every container reading SEC"
        rate = Path(self.sec_rate_file).expanduser().resolve()
        if rate.parent != state:
            return "SEC_RATE_FILE must be a file directly in SEC_STATE_DIR in production"
        return None

    def _sec_contact_problem(self) -> str | None:
        if not self.sec_user_agent or "contact=" not in self.sec_user_agent:
            return "SEC_USER_AGENT must be set and include 'contact=<email>'"
        if any(d in self.sec_user_agent.lower() for d in _PLACEHOLDER_DOMAINS):
            return "SEC_USER_AGENT contact address is a placeholder; use a monitored mailbox"
        return None

    def validate_for_runtime(self) -> list[str]:
        """Return a list of human-readable configuration problems (no secret values)."""
        problems: list[str] = []
        if p := self._sec_contact_problem():
            problems.append(p)
        if not self.api_key_pepper or len(self.api_key_pepper) < 16:
            problems.append("API_KEY_PEPPER must be set to a random secret of at least 16 chars")
        if not self.webhook_signing_secret or len(self.webhook_signing_secret) < 16:
            problems.append(
                "WEBHOOK_SIGNING_SECRET must be set to a random secret of at least 16 chars"
            )
        if self.is_production and self.database_url.startswith("sqlite"):
            problems.append("SQLite is not supported in production; use PostgreSQL")
        if self.is_production and self.webhook_allow_private_destinations:
            problems.append("WEBHOOK_ALLOW_PRIVATE_DESTINATIONS must be false in production")
        if self.llm_enabled and self.llm_provider == "openai" and not self.llm_api_key:
            problems.append("LLM_PROVIDER=openai needs LLM_API_KEY")
        if self.is_production and self.news_enabled and self.news_provider == "google_rss":
            problems.append("NEWS_PROVIDER=google_rss is non-commercial; use gdelt in production")
        if self.is_production and self.email_provider == "console":
            problems.append("EMAIL_PROVIDER=console is for development; use smtp in production")
        if p := self.billing_problem():
            problems.append(p)
        return problems


# Limits per plan come from app/core/plans.py, the one source of truth (launch plan G-01).
PLAN_LIMITS: dict[str, dict[str, int]] = {name: limits_of(name) for name in PLANS}
PLAN_NAMES = tuple(PLAN_LIMITS)
SELF_SERVE_PLANS = REQUESTABLE_PLANS


def plan_limits(plan: str, settings: Settings) -> dict[str, int]:
    base = dict(PLAN_LIMITS.get(plan, PLAN_LIMITS["free"]))
    if plan == "free":
        base["rate_limit_per_minute"] = settings.default_rate_limit_per_minute
        base["monthly_request_quota"] = settings.default_monthly_request_quota
    base["max_export_rows"] = min(base["max_export_rows"], settings.max_export_rows)
    return base


@lru_cache
def get_settings() -> Settings:
    return Settings()


__all__ = [
    "Settings",
    "get_settings",
    "plan_limits",
    "PLAN_LIMITS",
    "PLAN_NAMES",
    "SELF_SERVE_PLANS",
    "Field",
]
