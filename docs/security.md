# Security review before the pilot (GH #18)

Reviewed 2026-11-15. Each point is checked by a test in `tests/integration/test_security_headers.py`,
`tests/unit/test_ssrf.py` or `tests/unit/test_security.py` unless marked "owner".

## Browser
- **Headers on every response:** `X-Content-Type-Options: nosniff`, `Referrer-Policy:
  strict-origin-when-cross-origin`, `X-Frame-Options: DENY`, `Cross-Origin-Opener-Policy`,
  `Permissions-Policy` (no camera, microphone, location or payment). In production,
  `Strict-Transport-Security` for a year (`app/core/security_headers.py`).
- **Content security policy:** scripts load only from this site. Inline scripts are allowed
  only by their SHA-256 hash, computed from the pages when the app starts, so an injected script
  never runs. Fonts are self-hosted (`font-src 'self'`), so no visitor address goes to a font
  CDN. Pages cannot be framed (`frame-ancestors 'none'`)
  and no plugins load (`object-src 'none'`). Style attributes need `'unsafe-inline'` for
  styles only. Every page was loaded in Chrome with no policy violations.
- **No markup from data:** site scripts build the page with `textContent`. The only `innerHTML`
  writes clear a box or insert static markup from the same file, and a test enforces this.
- **CORS:** off by default; the API answers same-origin only. `CORS_ALLOW_ORIGINS` lists the
  origins allowed to call it from a browser, without credentials. Keys belong on a server.
- **Prototypes:** `/poc/` returns 404 in production under any spelling of the path (`//poc/`,
  `/%2Fpoc/`, `/./poc/`, `/POC/`).

## API
- **Keys:** stored as peppered hashes, shown once, revocable, never logged (AGENTS.md §7.5).
  Admin routes need `X-Admin-Token`, compared in constant time, and return 503 when no token is
  set. Ten wrong tokens from one address in an hour block that address from every admin check
  for the rest of the hour (even the right token); production refuses to start with a token
  under 32 characters. `/readyz` tells the public only `ready` or `not_ready`; its database,
  schema and configuration details need the admin token. An MCP batch holds at most 20 messages.
- **Limits:** per-key and per-plan rate limits and monthly quotas. Per-address limits for the
  demo key and the public endpoints. Chat allows 10 questions a minute and the plan's questions a
  day per key; the demo key, counted per address, never gets more than the free plan (20 a day)
  and never runs a forecast (the reasoning model): it gets the reported trend. At most
  `LLM_MAX_CONCURRENCY` model calls (default 4) run at once in a process; a question over it gets
  503 `model_busy` with `Retry-After` instead of queueing (SEC-01 M-2). All demo-key callers
  together share one ceiling (`DEMO_REQUESTS_PER_MINUTE_ALL`, 1,200 a minute), so rotating
  addresses gains nothing. Repeat keyless views of the showcase pages (overview, statements,
  timeline, insiders, 5% holders, ownership, screener) are served from a server-side cache
  until the data changes (`app/services/showcase_cache.py`) and do not count against these
  limits; keyed requests never touch that cache.
- **Counters hold no addresses** (2026-11-23): per-address and per-email limits are keyed on a
  salted hash (SHA-256 with `API_KEY_PEPPER`), and counter rows are deleted after two days.
  `tests/integration/test_rate_limit_privacy.py` fails if any counter key holds an IP or email
  address. A database that served requests before this change runs
  `scripts/purge_rate_limit_identifiers.py` once.
- **Webhooks:** private, loopback, link-local and metadata addresses are refused when a watch is
  created, and again at delivery after DNS resolution. At creation a numeric host is parsed
  as delivery's resolver parses it, and numeric IPv4 spellings other than a plain dotted quad
  (`2130706433`, `0x7f.0.0.1`, `127.1`) are refused, as is site-local `fec0::/10`. Delivery
  resolves once and connects to
  the address it checked (the request carries the original Host and TLS name), so a DNS
  rebinding cannot swap in a private address between the check and the connection. Redirects
  are not followed. The test event answers only "destination did not accept the delivery",
  never which step failed. Deliveries are signed with HMAC-SHA256 under a per-watch secret.
- **Errors:** one JSON envelope with a request ID; no stack traces, SQL or upstream bodies.

## Language model
- The model has no tools and cannot act. It sees filing text, figures and the question, and
  never sees keys, emails or configuration.
- Filing text, news headlines and the question are data. Each prompt tells the model to ignore
  instructions inside them, and every figure in an answer is checked against the cited data
  before it is shown.
- History sent by a client only affects that client's own answer.

## Dependencies
- `pip-audit` found no known vulnerabilities in the 45 pinned packages (2026-11-15). It runs in
  CI pinned at 2.10.1, the same pin as the dev extra. Chart.js is vendored at 4.4.7 under
  `site/vendor/` and served from this site; a test pins its version and SHA-256 and fails if
  the file changes or a page loads it from anywhere else.

## Before launch (owner)
- Generate new `API_KEY_PEPPER`, `WEBHOOK_SIGNING_SECRET` and `ADMIN_TOKEN` for production;
  never reuse development values. Rotating the pepper invalidates every key, so do it before
  the first customer key.
- Client addresses (per-address limits): uvicorn runs without `--proxy-headers`; the app takes
  the `TRUSTED_PROXY_HOPS`-th `X-Forwarded-For` entry from the right (default 1: Fly, Render, or
  one Caddy in front). Entries further left are client-written and never used, so a forged
  header cannot pick a rate-limit bucket. Set it to the number of proxies that append to the
  header (2 for a CDN in front of Fly), or 0 when nothing is in front. **The hop count must equal
  the real number of proxies, and 0 when the app is reached directly:** with the default 1 and
  no proxy, a single client-written entry becomes the address. Production startup logs the hop
  count as a warning to check. If the container port is also reachable directly, a caller can
  send one forged entry as if it were the proxy's; do not expose it.
- **`PUBLIC_BASE_URL` is required in production** (an `https://` origin; the app refuses to
  start without one). Absolute links (sign-in emails, sitemap, robots, company page heads) use
  it and nothing from the request: the `Host` header is the client's, and a forged one would
  otherwise email a real sign-in token in a link to the attacker's site (SEC-01 H-2). Sign-in
  links are single-use (claimed atomically) and expire after 15 minutes
  (`SIGN_IN_LINK_MINUTES`). Outside production a missing value falls back to the request.
- Scheme: without `--proxy-headers` the app does not read `X-Forwarded-Proto`; nothing depends
  on it. The session cookie is `Secure` and HSTS is sent in production whatever the scheme.
  Webhooks and the OpenAPI document carry no absolute self-links.
- Set `site/shell/site.json` to the chosen domain as well (ticket 02).
- Docker Compose (a VM): the database and API ports are published on 127.0.0.1 only. A port
  Docker publishes on all interfaces bypasses the host firewall, so never widen them on a
  public server, and drop the database publish there if nothing on the host needs it.
