"""G-1: the knowledge graph, neighbourhoods and paths with every edge cited
(docs/contracts/graph.md)."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.orm import Session

from app.api.dependencies import db_session, require_reader, settings_dep, strict_query
from app.core.config import Settings
from app.core.errors import APIError
from app.schemas import documented
from app.schemas.common import ErrorEnvelope
from app.services import graph

router = APIRouter(tags=["connections"])

_ERRORS = {
    401: {"model": ErrorEnvelope},
    403: {"model": ErrorEnvelope},
    404: {"model": ErrorEnvelope},
    422: {"model": ErrorEnvelope},
    429: {"model": ErrorEnvelope},
}


def _list(value: str | None, allowed: tuple[str, ...], param: str) -> list[str] | None:
    if not value:
        return None
    got = [v.strip() for v in value.split(",") if v.strip()]
    bad = [v for v in got if v not in allowed]
    if bad:
        raise APIError(422, "invalid_parameter", f"{param} must be among {', '.join(allowed)}.",
                       details={"param": param})  # fmt: skip
    return got


def _showcase(db: Session, settings: Settings) -> set[str]:
    from app.services.public import showcase_ciks

    return set(showcase_ciks(db, settings)[0])


def _demo_check(request: Request, db: Session, settings: Settings, *ids: str) -> None:
    if not getattr(request.state, "demo", False):
        return
    allowed = _showcase(db, settings)
    for i in ids:
        if not (i.startswith("company:") and i.split(":", 1)[1].zfill(10) in allowed):
            raise APIError(403, "demo_scope", "The demo key covers the showcase companies; use "
                           "a free key for any node.")  # fmt: skip


def _run(fn, param: str):
    try:
        return fn()
    except graph.BadNode as exc:
        raise APIError(422, "invalid_parameter", f"{param} is not a node id (kind:key, e.g. "
                       "company:0000320193).", details={"param": param}) from exc  # fmt: skip
    except graph.NodeNotFound as exc:
        raise APIError(404, "not_found", f"No node {exc.args[0]} here.") from exc


def _neighborhood(db, node, depth, kinds, edge_kinds, as_of, limit, history=False):
    if history and (as_of or depth != 1):
        raise APIError(422, "invalid_parameter", "history works at depth 1 and without as_of.",
                       details={"param": "history"})  # fmt: skip
    k = _list(kinds, graph.NODE_KINDS, "kinds")
    ek = _list(edge_kinds, graph.EDGE_KINDS, "edge_kinds")
    return _run(lambda: graph.neighborhood(db, node, depth, k, ek, as_of, limit,
                                           history=history), "node")  # fmt: skip


@router.get(
    "/v1/graph/neighborhood",
    responses={**_ERRORS, 200: {"model": documented.KnowledgeGraphNeighborhoodResponse}},
    summary="A node's neighbourhood: companies, people, funds, securities and places, every "
    "edge cited to its filing",
    description="Depth 1 or 2, at most 300 nodes; point-in-time with as_of, or every edge with "
    "its spans with history=true (depth 1). No scores. Contract: docs/contracts/graph.md.",
    dependencies=[Depends(strict_query)],
)
def neighborhood(
    request: Request,
    node: str = Query(
        ..., max_length=graph.NODE_ID_MAX, description="A node id, e.g. company:0000320193"
    ),
    depth: int = Query(1, ge=1, le=2),
    kinds: str | None = Query(None, max_length=100, description="Node kinds, comma-separated"),
    edge_kinds: str | None = Query(None, max_length=300, description="Edge kinds"),
    as_of: date | None = Query(None, description="Edges in force on this date"),
    history: bool = Query(False, description="Every edge ever in force, with its spans"),
    limit: int = Query(150, ge=1, le=graph.MAX_LIMIT),
    db: Session = Depends(db_session),
    settings: Settings = Depends(settings_dep),
    _key=Depends(require_reader),
):
    _demo_check(request, db, settings, node)
    if getattr(request.state, "demo", False):
        depth = 1
    return _neighborhood(db, node, depth, kinds, edge_kinds, as_of, limit, history)


@router.get(
    "/v1/graph/path",
    responses={**_ERRORS, 200: {"model": documented.KnowledgeGraphPathResponse}},
    summary="How two nodes are connected: the shortest paths, each hop a cited edge",
    description="Up to 4 hops and 5 paths; found:false means none within max_hops (never a "
    "guessed link). Contract: docs/contracts/graph.md.",
    dependencies=[Depends(strict_query)],
)
def path(
    request: Request,
    from_: str = Query(..., alias="from", max_length=graph.NODE_ID_MAX),
    to: str = Query(..., max_length=graph.NODE_ID_MAX),
    max_hops: int = Query(graph.MAX_HOPS, ge=1, le=graph.MAX_HOPS),
    edge_kinds: str | None = Query(None, max_length=300),
    as_of: date | None = Query(None),
    db: Session = Depends(db_session),
    settings: Settings = Depends(settings_dep),
    _key=Depends(require_reader),
):
    _demo_check(request, db, settings, from_, to)
    ek = _list(edge_kinds, graph.EDGE_KINDS, "edge_kinds")
    try:
        return graph.path(db, from_, to, max_hops, ek, as_of)
    except graph.BadNode as exc:
        param = "from" if str(exc) == from_ else "to"
        raise APIError(422, "invalid_parameter", f"{param} is not a node id.",
                       details={"param": param}) from exc  # fmt: skip
    except graph.NodeNotFound as exc:
        raise APIError(404, "not_found", f"No node {exc.args[0]} here.") from exc


@router.get(
    "/v1/graph/nodes",
    responses={**_ERRORS, 200: {"model": documented.KnowledgeGraphNodesResponse}},
    summary="Find a node to start from: companies, people, funds and nonprofits by name or id",
    description="People are shown by name, SEC CIK and roles as filed. Contract: "
    "docs/contracts/graph.md.",
    dependencies=[Depends(strict_query)],
)
def nodes(
    q: str = Query(..., min_length=2, max_length=100),
    kinds: str | None = Query(None, max_length=60),
    limit: int = Query(10, ge=1, le=25),
    db: Session = Depends(db_session),
    _key=Depends(require_reader),
):
    k = _list(kinds, ("company", "person", "fund", "nonprofit"), "kinds")
    return {"data": graph.search_nodes(db, q, k, limit), "meta": {"limit": limit}}


@router.get(
    "/v1/public/graph/neighborhood",
    tags=["public"],
    responses={**_ERRORS, 200: {"model": documented.KnowledgeGraphNeighborhoodResponse}},
    summary="A showcase company's depth-1 neighbourhood, without a key (public)",
    description="Depth 1, at most 100 nodes, showcase companies only; as_of works as on "
    "/v1/graph/neighborhood. Contract: docs/contracts/graph.md.",
    dependencies=[Depends(strict_query)],
)
def public_neighborhood(
    request: Request,
    response: Response,
    node: str = Query(..., max_length=graph.NODE_ID_MAX),
    kinds: str | None = Query(None, max_length=100),
    edge_kinds: str | None = Query(None, max_length=300),
    as_of: date | None = Query(None),
    history: bool = Query(False),
    limit: int = Query(graph.PUBLIC_LIMIT, ge=1, le=graph.PUBLIC_LIMIT),
    db: Session = Depends(db_session),
    settings: Settings = Depends(settings_dep),
):
    from app.api.routes_public import _cached, _guard

    _guard(request, response)
    if not (node.startswith("company:") and node.split(":", 1)[1].zfill(10)
            in _showcase(db, settings)):  # fmt: skip
        raise APIError(404, "not_found", "Only the showcase companies are public; use a free key "
                       "for any node.")  # fmt: skip
    key = ("graph", node, kinds, edge_kinds, as_of, limit, history)
    return _cached(
        key, lambda: _neighborhood(db, node, 1, kinds, edge_kinds, as_of, limit, history)
    )


def prewarm(settings: Settings) -> int:
    """Expand each showcase company's neighbourhood at the shapes the graph page asks for
    (depth 1 and 2 at the default limit, and the public twin), so first views are warm."""
    from app.db.session import session_factory
    from app.services.public import showcase_ciks

    db = session_factory()()
    done = 0
    try:
        for cik in showcase_ciks(db, settings)[0]:
            for depth, limit in ((1, 150), (2, 150), (1, graph.PUBLIC_LIMIT)):
                try:
                    graph.neighborhood(db, f"company:{cik}", depth, None, None, None, limit)
                    done += 1
                except graph.NodeNotFound:
                    break
    finally:
        db.close()
    return done


def start_prewarm(settings: Settings) -> None:
    import logging
    import threading

    def run():
        try:
            n = prewarm(settings)
            logging.getLogger("app.graph").warning("graph prewarm done: %d expansions", n)
        except Exception:  # noqa: BLE001 - a cold cache is only slower
            logging.getLogger("app.graph").exception("graph prewarm failed")

    threading.Thread(target=run, name="graph-prewarm", daemon=True).start()
