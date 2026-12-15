from limits.aio.strategies import MovingWindowRateLimiter

from app.core.constants import LOGIN_IP_LIMIT

ISOLATION_KEY = "203.0.113.7"


# These two run in file order on purpose. The first fills a limit, and the second
# must still start empty. If the rate_limiter fixture ever shared counters
# between tests, the second would see the first one's attempts and fail.
async def test_rate_limits_isolation_first_test_fills_a_limit(
    rate_limiter: MovingWindowRateLimiter,
) -> None:
    for _ in range(LOGIN_IP_LIMIT.amount):
        assert await rate_limiter.hit(LOGIN_IP_LIMIT, ISOLATION_KEY)

    assert not await rate_limiter.hit(LOGIN_IP_LIMIT, ISOLATION_KEY)


async def test_rate_limits_isolation_second_test_starts_empty(
    rate_limiter: MovingWindowRateLimiter,
) -> None:
    stats = await rate_limiter.get_window_stats(LOGIN_IP_LIMIT, ISOLATION_KEY)
    assert stats.remaining == LOGIN_IP_LIMIT.amount
