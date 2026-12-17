from limits import RateLimitItem
from limits.aio.strategies import MovingWindowRateLimiter
from pytest import mark
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import BLOCK_USER_LIMITS, LIKE_USER_LIMITS
from tests.helpers import LoginUser, fill, get_block_rows

PER_MINUTE, PER_HOUR = BLOCK_USER_LIMITS


async def test_users_block_rate_limits_block_and_unblock_share_one_counter(
    login: LoginUser, rate_limiter: MovingWindowRateLimiter
) -> None:
    user = await login(username="user_a", email="user_a@example.com")
    target = await login(username="user_b", email="user_b@example.com")

    block = await user.client.put(f"/v1/users/{target.username}/block")
    unblock = await user.client.delete(f"/v1/users/{target.username}/block")

    assert block.status_code == 204
    assert unblock.status_code == 204
    for limit in BLOCK_USER_LIMITS:
        stats = await rate_limiter.get_window_stats(limit, str(user.id))
        assert stats.remaining == limit.amount - 2


@mark.parametrize("method", ["PUT", "DELETE"])
@mark.parametrize("limit", BLOCK_USER_LIMITS, ids=["minute", "hour"])
async def test_users_block_rate_limits_rejected_past_limit(
    login: LoginUser,
    rate_limiter: MovingWindowRateLimiter,
    session: AsyncSession,
    limit: RateLimitItem,
    method: str,
) -> None:
    user = await login(username="user_a", email="user_a@example.com")
    target = await login(username="user_b", email="user_b@example.com")
    await fill(rate_limiter, limit, str(user.id))

    response = await user.client.request(method, f"/v1/users/{target.username}/block")

    assert response.status_code == 429
    assert response.headers["Retry-After"] == str(limit.get_expiry())
    assert await get_block_rows(session) == []


async def test_users_block_rate_limits_other_user_on_the_same_ip_still_passes(
    login: LoginUser,
) -> None:
    user = await login(username="user_a", email="user_a@example.com")
    other_user = await login(username="user_b", email="user_b@example.com")
    for _ in range(PER_MINUTE.amount):
        block = await user.client.put(f"/v1/users/{other_user.username}/block")
        assert block.status_code == 204

    limited = await user.client.put(f"/v1/users/{other_user.username}/block")
    other = await other_user.client.put(f"/v1/users/{user.username}/block")

    assert limited.status_code == 429
    assert other.status_code == 204


async def test_users_block_rate_limits_unknown_username_uses_a_slot(
    login: LoginUser, rate_limiter: MovingWindowRateLimiter
) -> None:
    user = await login(username="user_a", email="user_a@example.com")

    response = await user.client.put("/v1/users/nobody_here/block")

    assert response.status_code == 404
    stats = await rate_limiter.get_window_stats(PER_MINUTE, str(user.id))
    assert stats.remaining == PER_MINUTE.amount - 1


async def test_users_block_rate_limits_over_the_like_limit_can_still_block(
    login: LoginUser, rate_limiter: MovingWindowRateLimiter
) -> None:
    user = await login(username="user_a", email="user_a@example.com")
    harasser = await login(username="user_b", email="user_b@example.com")
    for limit in LIKE_USER_LIMITS:
        await fill(rate_limiter, limit, str(user.id))

    response = await user.client.put(f"/v1/users/{harasser.username}/block")

    assert response.status_code == 204
