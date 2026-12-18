from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import get_settings
from app.core.constants import API_CSP, DOCS_CSP, HSTS


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        settings = get_settings()

        async def attach_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                hdrs = list(message.get("headers", []))
                hdrs.append((b"x-content-type-options", b"nosniff"))
                hdrs.append((b"referrer-policy", b"no-referrer"))
                # A route that sets its own Cache-Control chose it on purpose.
                if all(name.lower() != b"cache-control" for name, _ in hdrs):
                    hdrs.append((b"cache-control", b"no-store"))

                if settings.ENVIRONMENT == "prod":
                    hdrs.append((b"strict-transport-security", HSTS.encode()))

                if scope["path"] == "/docs":
                    hdrs.append((b"content-security-policy", DOCS_CSP.encode()))
                else:
                    hdrs.append((b"content-security-policy", API_CSP.encode()))

                message["headers"] = hdrs
            await send(message)

        await self.app(scope, receive, attach_headers)
