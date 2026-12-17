from typing import cast
from uuid import uuid4

from limits.aio.storage import MemoryStorage
from limits.aio.strategies import MovingWindowRateLimiter
from pytest import mark

from app.core.constants import (
    ACCESS_COOKIE_NAME,
    BLOCK_USER_LIMITS,
    CREATE_POST_USER_LIMITS,
    LIKE_USER_LIMITS,
    LOGIN_IP_LIMIT,
    USERNAME_CHANGE_USER_LIMIT,
)
from tests.helpers import ClientFactory, LoginUser, PostFactory, fill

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


@mark.parametrize("cookie", [None, "garbage"], ids=["no-cookie", "garbage-cookie"])
@mark.parametrize(
    ("method", "path", "payload"),
    [
        ("POST", "/v1/posts/", {"description": "Example post"}),
        ("PUT", f"/v1/posts/{uuid4()}/like", None),
        ("DELETE", f"/v1/posts/{uuid4()}/like", None),
        ("PUT", "/v1/users/example_username/block", None),
        ("DELETE", "/v1/users/example_username/block", None),
        ("PATCH", "/v1/users/me", {"username": "new_name"}),
    ],
    ids=["create-post", "like", "unlike", "block", "unblock", "username"],
)
async def test_rate_limits_logged_out_write_401_only_the_baseline_counts(
    create_client: ClientFactory,
    rate_limiter: MovingWindowRateLimiter,
    method: str,
    path: str,
    payload: dict[str, str] | None,
    cookie: str | None,
) -> None:
    client = create_client()
    if cookie is not None:
        client.cookies.set(ACCESS_COOKIE_NAME, cookie)

    response = await client.request(method, path, json=payload)

    assert response.status_code == 401
    counters = cast(MemoryStorage, rate_limiter.storage).events
    assert {key.split("/")[0] for key in counters} == {"global-ip"}


async def test_rate_limits_edit_delete_and_profile_have_no_own_limit(
    login: LoginUser, create_post: PostFactory, rate_limiter: MovingWindowRateLimiter
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    created_post = await create_post(user)
    for limit in (
        *CREATE_POST_USER_LIMITS,
        *LIKE_USER_LIMITS,
        *BLOCK_USER_LIMITS,
        USERNAME_CHANGE_USER_LIMIT,
    ):
        await fill(rate_limiter, limit, str(user.id))

    edit = await user.client.patch(
        f"/v1/posts/{created_post.id}", json={"description": "Edited"}
    )
    profile = await user.client.patch("/v1/users/me/profile", json={"bio": "Hello"})
    delete = await user.client.delete(f"/v1/posts/{created_post.id}")

    assert edit.status_code == 200
    assert profile.status_code == 200
    assert delete.status_code == 204
