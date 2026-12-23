"""The server-rendered sign-in pages (consent, device code, upgrade) in the site's shell (ui,
23 Dec): the account page's synced header, footer and head links, no inline script, and the plain
page as the fallback when the site folder is missing or a shell part would run anything inline."""

from __future__ import annotations

import re

import pytest

from app.core.security_headers import content_security_policy
from app.services.oauth import pages

SHELL = (
    "<html><head><!-- shell:head -->{head}<!-- /shell:head --></head><body>"
    "<!-- shell:header -->{header}<!-- /shell:header --><main></main>"
    "<!-- shell:footer -->{footer}<!-- /shell:footer --></body></html>"
)


@pytest.fixture
def account_page(tmp_path, monkeypatch):
    def use(**parts):
        f = tmp_path / "index.html"
        f.write_text(SHELL.format(**{"head": "", "header": "", "footer": "", **parts}))
        monkeypatch.setattr(pages, "ACCOUNT_PAGE", f)
        pages.shell_parts.cache_clear()
        return f

    yield use
    pages.shell_parts.cache_clear()


def test_the_real_account_page_gives_the_shell():
    pages.shell_parts.cache_clear()
    parts = pages.shell_parts()
    assert parts is not None, "site/account/index.html lost a shell marker or gained inline script"
    html = pages.page("Allow <b>access</b>?", "<p>body</p>").body.decode()
    assert '<header class="site-bar">' in html and '<footer class="site-foot">' in html
    assert '<script src="/shell/shell.js"></script>' in html
    # nothing inline: the CSP has no hash for it
    assert not re.search(r"<script(?![^>]*\bsrc=)", html)
    assert "<h1>Allow &lt;b&gt;access&lt;/b&gt;?</h1>" in html
    assert '<section class="panel acct-flow"><p>body</p></section>' in html
    assert "<style>" not in html


def test_the_csp_is_the_sites_with_the_redirect_origin():
    r = pages.page("Allow access?", "<p>x</p>", form_targets=("https://client.example/cb",))
    want = content_security_policy([]).replace(
        "form-action 'self'", "form-action 'self' https://client.example"
    )
    assert r.headers["content-security-policy"] == want
    assert "'unsafe-inline'" not in re.search(r"script-src[^;]*", want).group(0)


def test_sign_in_links_back_through_the_account_page():
    html = pages.sign_in("Sign in to upgrade to Builder.").body.decode()
    assert '<a href="/account/" target="_blank" rel="noopener" data-next>' in html


def test_no_site_folder_falls_back_to_the_plain_page(tmp_path, monkeypatch):
    monkeypatch.setattr(pages, "ACCOUNT_PAGE", tmp_path / "missing.html")
    pages.shell_parts.cache_clear()
    try:
        html = pages.page("Allow access?", "<p>x</p>").body.decode()
    finally:
        pages.shell_parts.cache_clear()
    assert "<style>" in html and "site-bar" not in html and "<script" not in html


@pytest.mark.parametrize(
    "part",
    [
        {"head": "<script>alert(1)</script>"},
        {"header": '<a href="/" onclick="x()">home</a>'},
        {"footer": '<a href="javascript:x()">x</a>'},
        {"head": "<SCRIPT type=module>x</SCRIPT>"},
    ],
)
def test_a_shell_part_that_would_run_inline_falls_back(account_page, part):
    account_page(**part)
    assert pages.shell_parts() is None
    html = pages.page("Allow access?", "<p>x</p>").body.decode()
    assert "<style>" in html and "alert" not in html and "onclick" not in html


def test_a_clean_shell_part_is_used(account_page):
    account_page(head='<script src="/shell/shell.js"></script>', header="<header>H</header>")
    html = pages.page("T", "<p>x</p>").body.decode()
    assert "<header>H</header>" in html and "<style>" not in html
