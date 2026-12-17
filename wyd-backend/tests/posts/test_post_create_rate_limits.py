from limits.aio.strategies import MovingWindowRateLimiter
from limits.limits import RateLimitItem
from pytest import mark
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import CREATE_POST_IP_LIMIT, CREATE_POST_USER_LIMITS
from app.models.post import Post
from tests.helpers import LoginUser, fill

PER_MINUTE, PER_DAY = CREATE_POST_USER_LIMITS

IP = "203.0.113.7"


@mark.parametrize(
    "limit, identifier",
    [(PER_MINUTE, "user_id"), (PER_DAY, "user_id"), (CREATE_POST_IP_LIMIT, IP)],
    ids=["PER_MINUTE", "PER_DAY", "IP_LIMIT"],
)
async def test_post_create_rate_limits_prove_endpoint_call_uses_a_slot(
    login: LoginUser,
    rate_limiter: MovingWindowRateLimiter,
    limit: RateLimitItem,
    identifier: str,
) -> None:
    user = await login(
        username="vojta123", email="vojta123@example.com", client_host=IP
    )

    response = await user.client.post("/v1/posts/", json={"description": "Ahoj"})
    assert response.status_code == 201
    assert (
        limit.amount - 1
        == (
            await rate_limiter.get_window_stats(
                limit, str(user.id) if identifier != IP else IP
            )
        ).remaining
    )


@mark.parametrize("limit", [PER_MINUTE, PER_DAY], ids=["PER_MINUTE", "PER_DAY"])
async def test_post_create_rate_limits_rejected_past_limit(
    login: LoginUser,
    rate_limiter: MovingWindowRateLimiter,
    limit: RateLimitItem,
    session: AsyncSession,
) -> None:
    user = await login(
        username="vojta123", email="vojta123@example.com", client_host=IP
    )
    await fill(rate_limiter, limit, str(user.id))

    response = await user.client.post("/v1/posts/", json={"description": "Rejected"})
    assert response.status_code == 429
    assert response.headers.get("Retry-After") == str(limit.get_expiry())

    assert (await session.scalar(select(func.count()).select_from(Post))) == 0


async def test_post_create_rate_limits_same_ip_several_accounts_rejected(
    login: LoginUser,
    rate_limiter: MovingWindowRateLimiter,
    session: AsyncSession,
) -> None:
    users = []
    for i in range(5):
        user = await login(
            username=f"vojta123{i}", email=f"vojta123{i}@example.com", client_host=IP
        )
        users.append(user)

    await fill(rate_limiter, CREATE_POST_IP_LIMIT, IP)

    for user in users:
        response = await user.client.post(
            "/v1/posts/", json={"description": "Rejected"}
        )
        assert response.status_code == 429
        assert response.headers.get("Retry-After") == str(
            CREATE_POST_IP_LIMIT.get_expiry()
        )


@mark.parametrize(
    "limit, limit_to_check, identifier, identifier_to_check",
    [
        (PER_DAY, PER_MINUTE, "user_id", "user_id"),
        (PER_MINUTE, PER_DAY, "user_id", "user_id"),
        (PER_DAY, CREATE_POST_IP_LIMIT, "user_id", "ip"),
        (PER_MINUTE, CREATE_POST_IP_LIMIT, "user_id", "ip"),
        (CREATE_POST_IP_LIMIT, PER_DAY, "ip", "user_id"),
        (CREATE_POST_IP_LIMIT, PER_MINUTE, "ip", "user_id"),
    ],
)
async def test_post_create_rate_limits_over_one_limit_no_slot_taken_from_other_limit(
    login: LoginUser,
    rate_limiter: MovingWindowRateLimiter,
    limit: RateLimitItem,
    limit_to_check: RateLimitItem,
    identifier: str,
    identifier_to_check: str,
) -> None:
    user = await login(
        username="vojta123", email="vojta123@example.com", client_host=IP
    )

    if identifier == "ip":
        await fill(rate_limiter, limit, IP)
    elif identifier == "user_id":
        await fill(rate_limiter, limit, str(user.id))

    response = await user.client.post("/v1/posts/", json={"description": "Rejected"})
    assert response.status_code == 429
    assert response.headers.get("Retry-After") == str(limit.get_expiry())
    assert (
        limit_to_check.amount
        == (
            await rate_limiter.get_window_stats(
                limit_to_check, (IP if identifier_to_check == "ip" else str(user.id))
            )
        ).remaining
    )


async def test_post_create_rate_limits_invalid_post_uses_a_slot(
    login: LoginUser, rate_limiter: MovingWindowRateLimiter
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")

    response = await user.client.post("/v1/posts/", json={})

    assert response.status_code == 422
    stats = await rate_limiter.get_window_stats(PER_MINUTE, str(user.id))
    assert stats.remaining == PER_MINUTE.amount - 1
