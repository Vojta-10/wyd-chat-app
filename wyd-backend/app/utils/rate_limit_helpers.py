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


async def ratelimit_helper_test(
    rate_limiter: MovingWindowRateLimiter,
    item: RateLimitItem,
    *identifiers: str,
    max_timeout: float,
    exceeded: bool,
) -> tuple[float, bool] | None:
    if not await rate_limiter.test(item, *identifiers):
        exceeded = True
        timeout = (
            await rate_limiter.get_window_stats(item, *identifiers)
        ).reset_time - time.time()

        return max(max_timeout, timeout), exceeded
    return None


async def rate_limit_test_raise_hit(
    rate_limiter: MovingWindowRateLimiter,
    *limits: tuple[RateLimitItem | tuple[RateLimitItem, ...], tuple[str, ...]],
) -> None:
    exceeded = False
    max_timeout: float = 0

    for limit in limits:
        lim, identifiers = limit
        if isinstance(lim, tuple):
            for individual_limit in lim:
                val = await ratelimit_helper_test(
                    rate_limiter,
                    individual_limit,
                    *identifiers,
                    max_timeout=max_timeout,
                    exceeded=exceeded,
                )
                if val is not None:
                    max_timeout, exceeded = val
        else:
            val = await ratelimit_helper_test(
                rate_limiter,
                lim,
                *identifiers,
                max_timeout=max_timeout,
                exceeded=exceeded,
            )
            if val is not None:
                max_timeout, exceeded = val

    if exceeded:
        raise TooManyRequests(max_timeout)

    for limit in limits:
        lim, identifiers = limit
        if isinstance(lim, tuple):
            for individual_limit in lim:
                await rate_limit_hit_raise_if_too_many(
                    rate_limiter,
                    individual_limit,
                    *identifiers,
                )
        else:
            await rate_limit_hit_raise_if_too_many(
                rate_limiter,
                lim,
                *identifiers,
            )
