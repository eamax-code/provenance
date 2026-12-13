"""HEAD answered as GET, without the body (RFC 9110 9.3.2; PM, 14 Dec 2026).

FastAPI's GET routes do not accept HEAD, so a HEAD fell through to the static mount and answered
404 for every API route, the health checks and the server-rendered pages: uptime monitors
(UptimeRobot's HTTP check sends HEAD) would page "down" for a healthy site. This runs a HEAD as
the GET it stands for, through every rule (keys, limits, caching headers), and sends the status
and headers with an empty body. The outermost middleware, so nothing else sees a HEAD.
"""

from __future__ import annotations

from starlette.types import ASGIApp, Message, Receive, Scope, Send


class HeadAsGetMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] != "HEAD":
            await self.app(scope, receive, send)
            return
        ended = False

        async def without_body(message: Message) -> None:
            nonlocal ended
            if message["type"] == "http.response.body":
                if ended:
                    return
                if message.get("more_body", False):
                    return  # the body's chunks are not sent; the last message ends the response
                ended = True
                message = {"type": "http.response.body", "body": b"", "more_body": False}
            await send(message)

        await self.app({**scope, "method": "GET"}, receive, without_body)
