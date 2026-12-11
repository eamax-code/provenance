"""robots.txt and sitemap.xml for the public site (GH #21)."""

from __future__ import annotations

from xml.sax.saxutils import escape

from fastapi import APIRouter, Depends, Request
from fastapi.responses import PlainTextResponse, Response
from sqlalchemy.orm import Session

from app.api.dependencies import db_session, public_origin, settings_dep
from app.core.config import Settings
from app.core.errors import APIError
from app.services import public as public_service

router = APIRouter(include_in_schema=False)

# Pages worth finding from a search engine, most important first.
SITEMAP_PAGES = (
    "/",
    "/developers/",
    "/docs/",
    "/docs/flags/",
    "/docs/errors/",
    "/companies/",
    "/search/",
    "/insiders/",
    "/managers/",
    "/activists/",
    "/chat/",
    "/listings/",
    "/playground/",
    "/status/",
    "/coverage/",
    "/changelog/",
    "/contact/",
    "/ipos/",
    "/calendar/",
    "/legal/terms/",
    "/legal/privacy/",
    "/legal/acceptable-use/",
    "/legal/data-sources/",
)
# Never indexed: the API itself, the MCP endpoint and the prototypes.
DISALLOW = ("/v1/", "/poc/", "/mcp")


def origin(request: Request, settings: Settings) -> str:
    return public_origin(request, settings)


@router.get("/robots.txt", response_class=PlainTextResponse)
def robots(request: Request, settings: Settings = Depends(settings_dep)):
    lines = ["User-agent: *", "Allow: /"]
    lines += [f"Disallow: {path}" for path in DISALLOW]
    base = origin(request, settings)
    lines += ["", f"Sitemap: {base}/sitemap.xml", f"Sitemap: {base}/sitemap-companies.xml", ""]
    return PlainTextResponse("\n".join(lines), headers={"Cache-Control": "public, max-age=3600"})


@router.get("/sitemap.xml")
def sitemap(
    request: Request,
    db: Session = Depends(db_session),
    settings: Settings = Depends(settings_dep),
):
    base = origin(request, settings)
    ciks, _ = public_service.cached(
        "sitemap:ciks", lambda: public_service.showcase_ciks(db, settings)
    )
    urls = [f"{base}{path}" for path in SITEMAP_PAGES if settings.chat_on or path != "/chat/"]
    urls += [f"{base}/companies/{cik}" for cik in ciks]
    body = "".join(f"<url><loc>{escape(u)}</loc></url>" for u in urls)
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{body}</urlset>'
    )
    return Response(
        xml,
        media_type="application/xml",
        headers={"Cache-Control": f"public, max-age={public_service.CACHE_TTL_SECONDS}"},
    )


# P1-9: every company with a filing has a page (the stub for companies outside the showcase);
# an index of sitemaps, each at most SITEMAP_MAX_URLS pages (the sitemaps.org limit)
def _company_ciks(db: Session) -> list[str]:
    from app.services import company_stub

    return public_service.cached("sitemap:companies", lambda: company_stub.sitemap_ciks(db))


def _xml(body: str) -> Response:
    return Response(
        '<?xml version="1.0" encoding="UTF-8"?>' + body,
        media_type="application/xml",
        headers={"Cache-Control": f"public, max-age={public_service.CACHE_TTL_SECONDS}"},
    )


@router.get("/sitemap-companies.xml")
def sitemap_companies_index(
    request: Request,
    db: Session = Depends(db_session),
    settings: Settings = Depends(settings_dep),
):
    from app.services.company_stub import SITEMAP_MAX_URLS

    base = origin(request, settings)
    files = max(1, -(-len(_company_ciks(db)) // SITEMAP_MAX_URLS))
    body = "".join(
        f"<sitemap><loc>{escape(f'{base}/sitemaps/companies-{n}.xml')}</loc></sitemap>"
        for n in range(1, files + 1)
    )
    return _xml(f'<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{body}'
                "</sitemapindex>")  # fmt: skip


@router.get("/sitemaps/companies-{n}.xml")
def sitemap_companies(
    n: int,
    request: Request,
    db: Session = Depends(db_session),
    settings: Settings = Depends(settings_dep),
):
    from app.services.company_stub import SITEMAP_MAX_URLS

    ciks = _company_ciks(db)
    page = ciks[(n - 1) * SITEMAP_MAX_URLS : n * SITEMAP_MAX_URLS] if n >= 1 else []
    if not page and not (n == 1 and not ciks):
        raise APIError(404, "not_found", "No such sitemap.")
    base = origin(request, settings)
    body = "".join(f"<url><loc>{escape(f'{base}/companies/{cik}')}</loc></url>" for cik in page)
    return _xml(f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{body}</urlset>')
