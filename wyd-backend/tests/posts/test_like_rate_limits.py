from uuid import uuid4

from limits import RateLimitItem
from limits.aio.strategies import MovingWindowRateLimiter
from pytest import mark

from app.core.constants import BLOCK_USER_LIMITS, LIKE_USER_LIMITS
from tests.helpers import LoginUser, PostType, fill

PER_MINUTE, PER_HOUR = LIKE_USER_LIMITS


async def test_like_rate_limits_like_and_unlike_share_one_counter(
    post: PostType, rate_limiter: MovingWindowRateLimiter
) -> None:
    created_post, user = post

    like = await user.client.put(f"/v1/posts/{created_post.id}/like")
    unlike = await user.client.delete(f"/v1/posts/{created_post.id}/like")

    assert like.status_code == 200
    assert unlike.status_code == 200
    for limit in LIKE_USER_LIMITS:
        stats = await rate_limiter.get_window_stats(limit, str(user.id))
        assert stats.remaining == limit.amount - 2


@mark.parametrize("method", ["PUT", "DELETE"])
@mark.parametrize("limit", LIKE_USER_LIMITS, ids=["minute", "hour"])
async def test_like_rate_limits_rejected_past_limit(
    post: PostType,
    rate_limiter: MovingWindowRateLimiter,
    limit: RateLimitItem,
    method: str,
) -> None:
    created_post, user = post
    await fill(rate_limiter, limit, str(user.id))

    response = await user.client.request(method, f"/v1/posts/{created_post.id}/like")

    assert response.status_code == 429
    assert response.headers["Retry-After"] == str(limit.get_expiry())
    refetch = await user.client.get(f"/v1/posts/{created_post.id}")
    assert refetch.json()["like_count"] == 0


async def test_like_rate_limits_other_user_on_the_same_ip_still_passes(
    post: PostType, login: LoginUser
) -> None:
    created_post, user = post
    other_user = await login(username="other_user", email="other@example.com")
    for _ in range(PER_MINUTE.amount):
        like = await user.client.put(f"/v1/posts/{created_post.id}/like")
        assert like.status_code == 200

    limited = await user.client.put(f"/v1/posts/{created_post.id}/like")
    other = await other_user.client.put(f"/v1/posts/{created_post.id}/like")

    assert limited.status_code == 429
    assert other.status_code == 200


async def test_like_rate_limits_unknown_post_uses_a_slot(
    login: LoginUser, rate_limiter: MovingWindowRateLimiter
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")

    response = await user.client.put(f"/v1/posts/{uuid4()}/like")

    assert response.status_code == 404
    stats = await rate_limiter.get_window_stats(PER_MINUTE, str(user.id))
    assert stats.remaining == PER_MINUTE.amount - 1


async def test_like_rate_limits_over_the_block_limit_can_still_like(
    post: PostType, rate_limiter: MovingWindowRateLimiter
) -> None:
    created_post, user = post
    for limit in BLOCK_USER_LIMITS:
        await fill(rate_limiter, limit, str(user.id))

    response = await user.client.put(f"/v1/posts/{created_post.id}/like")

    assert response.status_code == 200
