import time
from logging import getLogger

from limits.aio.strategies import MovingWindowRateLimiter
from starlette.requests import Request
from starlette.types import ASGIApp, Receive, Scope, Send

from app.core.config import get_settings
from app.core.constants import GLOBAL_IP_LIMIT
from app.core.exceptions import (
    GenericServerError,
    TooManyRequests,
    generic_server_error_handler,
    too_many_requests_error_handler,
)
from app.utils.ip_rule import get_valid_client_ip
from app.utils.rate_limit_keys import ip_identifier

middleware_logger = getLogger(__name__)


class BaselineRateLimitMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        if scope["path"] == "/health":
            return await self.app(scope, receive, send)

        settings = get_settings()

        request = Request(scope)
        valid_ip: str | None
        try:
            ip = get_valid_client_ip(request, settings, middleware_logger)
        except GenericServerError as e:
            response = await generic_server_error_handler(request, e)
            await response(scope, receive, send)
            return

        valid_ip = ip_identifier(ip)
        rate_limiter: MovingWindowRateLimiter = request.app.state.rate_limiter
        try:
            if not await rate_limiter.hit(GLOBAL_IP_LIMIT, valid_ip):
                timeout = (
                    await rate_limiter.get_window_stats(GLOBAL_IP_LIMIT, valid_ip)
                ).reset_time - time.time()
                raise TooManyRequests(timeout)
        except TooManyRequests as e:
            response = await too_many_requests_error_handler(request, e)
            await response(scope, receive, send)
            return

        await self.app(scope, receive, send)
