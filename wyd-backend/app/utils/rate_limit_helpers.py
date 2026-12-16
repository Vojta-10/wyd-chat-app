import time

from limits.aio.strategies import MovingWindowRateLimiter
from limits.limits import RateLimitItem

from app.core.exceptions import TooManyRequests


async def rate_limit_hit_raise_if_too_many(
    rate_limiter: MovingWindowRateLimiter, limit: RateLimitItem, *identifiers: str
) -> None:
    if not await rate_limiter.hit(limit, *identifiers):
        timeout = (
            await rate_limiter.get_window_stats(limit, *identifiers)
        ).reset_time - time.time()
        raise TooManyRequests(timeout)
