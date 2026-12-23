"""The server-rendered pages of the sign-in flows: consent, device code, upgrade and their errors.
Every value from a client or a document is escaped. They sit in the site's shell (ui, 23 Dec): the
header, footer and stylesheets of /account/, taken from site/account/index.html as synced, and the
shell's own script file; no inline script (the CSP's hashes cover site/ pages only) and no remote
resource. Without the site folder (a bare API deployment) they fall back to the plain page."""

from __future__ import annotations

import re
from functools import lru_cache
from html import escape
from pathlib import Path

from fastapi.responses import HTMLResponse

from app.core.security_headers import content_security_policy

SCOPE_TEXT = {
    "mcp": "Read Provenance data through the MCP server, within your plan's limits",
    "mcp:analyst": "Analyst plan tools and limits",
    "mcp:builder": "Builder plan tools and limits",
    "mcp:team": "Team plan tools and limits",
}

STYLE = (
    "body{font:16px/1.5 system-ui,sans-serif;max-width:34rem;margin:3rem auto;padding:0 1rem;"
    "color:#1b1b1b;background:#fff}h1{font-size:1.4rem}code{word-break:break-all}"
    "form{display:inline}button{font:inherit;padding:.5rem 1.2rem;margin:.5rem .5rem 0 0}"
    "@media (prefers-color-scheme:dark){body{color:#eee;background:#141414}a{color:#9cf}}"
)


def form_action_source(url: str) -> str | None:
    """The CSP source for a form that ends in a redirect to `url`: its origin, or for a
    private-use scheme (com.example.app:/cb) the scheme alone."""
    import re

    from .clients import ClientInvalid, safe_split

    try:
        parts = safe_split(url)
    except ClientInvalid:
        return None
    port = parts.port
    host = parts.hostname or ""
    if parts.scheme in ("http", "https"):
        if not re.fullmatch(r"[a-z0-9.\-]+|[0-9a-f:]+", host) or ";" in parts.netloc:
            return None  # never widened to a bare "https:" (any site)
        host = f"[{host}]" if ":" in host else host
        return f"{parts.scheme}://{host}" + (f":{port}" if port else "")
    if re.fullmatch(r"[a-z][a-z0-9+.\-]*", parts.scheme or ""):
        return f"{parts.scheme}:"  # rebuilt from checked parts only (QA F-026)
    return None


ACCOUNT_PAGE = Path(__file__).resolve().parents[3] / "site" / "account" / "index.html"


UNSAFE = re.compile(r"<script(?![^>]*\bsrc=)|\son[a-z]+\s*=|javascript:", re.I)


# read once per process: a deploy restarts the processes, so a changed account page is read then
@lru_cache(maxsize=1)
def shell_parts() -> dict[str, str] | None:
    """The account page's synced shell parts (head links, header, footer), or None: the folder
    missing, a marker missing, or anything that would run inline here (a <script> without src, an
    on* attribute, a javascript: URL), which these pages' CSP would block or must never carry."""
    try:
        src = ACCOUNT_PAGE.read_text(encoding="utf-8")
    except OSError:
        return None
    parts = {}
    for name in ("head", "header", "footer"):
        m = re.search(rf"<!-- shell:{name} -->(.*?)<!-- /shell:{name} -->", src, re.S)
        if not m or UNSAFE.search(m.group(1)):
            return None
        parts[name] = m.group(1)
    return parts


def page(
    title: str, body: str, status: int = 200, form_targets: tuple[str, ...] = ()
) -> HTMLResponse:
    shell = shell_parts()
    if shell is None:
        html = (
            '<!doctype html><html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<meta name="robots" content="noindex">'
            f"<title>{escape(title)} · Provenance</title><style>{STYLE}</style></head>"
            f"<body><main><h1>{escape(title)}</h1>{body}</main></body></html>"
        )
    else:
        html = (
            '<!doctype html><html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" '
            'content="width=device-width, initial-scale=1, viewport-fit=cover">'
            '<meta name="robots" content="noindex">'
            f"<title>{escape(title)} · Provenance</title>{shell['head']}"
            '<link rel="stylesheet" href="/app/app.css"><link rel="stylesheet" href="/public.css">'
            '<link rel="stylesheet" href="/docs.css">'
            '<link rel="stylesheet" href="/account/account.css"></head>'
            f'<body class="acct-flow-page">{shell["header"]}'
            f'<main class="app" id="main"><div class="pub-head"><h1>{escape(title)}</h1></div>'
            f'<section class="panel acct-flow">{body}</section></main>'
            f"{shell['footer']}</body></html>"
        )
    headers = {"Cache-Control": "no-store"}
    sources = [s for t in form_targets if (s := form_action_source(t))]
    if sources:
        # a form whose answer redirects elsewhere needs that origin in form-action (browsers
        # apply it to the redirect too); the rest of the policy is the site's
        csp = content_security_policy([]).replace(
            "form-action 'self'", "form-action 'self' " + " ".join(sorted(set(sources)))
        )
        headers["Content-Security-Policy"] = csp
    return HTMLResponse(html, status_code=status, headers=headers)


def hidden(name: str, value: str) -> str:
    return f'<input type="hidden" name="{escape(name)}" value="{escape(value)}">'


def sign_in(what: str, status: int = 200) -> HTMLResponse:
    return page(
        "Sign in to continue",
        # the shell's script turns the link into /account/?next=<this page>, so the emailed link
        # returns here; without it, the plain account page and a reload, as before
        f'<p>{escape(what)}</p><p>Sign in on <a href="/account/" target="_blank" '
        'rel="noopener" data-next>your account page</a> in this browser (we email you a link): the '
        "link brings you back here. Or come back to this page once signed in and reload it.</p>",
        status,
    )


def error(message: str, status: int = 400) -> HTMLResponse:
    return page("This request cannot continue", f"<p>{escape(message)}</p>", status)


def scopes_list(scopes: list[str]) -> str:
    items = "".join(f"<li>{escape(SCOPE_TEXT.get(s, s))}</li>" for s in scopes)
    return f"<ul>{items}</ul>"
