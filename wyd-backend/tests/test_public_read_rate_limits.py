from datetime import UTC, datetime, timedelta

from limits.aio.strategies import MovingWindowRateLimiter
from pytest import mark
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import (
    ACCESS_COOKIE_NAME,
    PUBLIC_READ_IP_LIMIT,
    PUBLIC_READ_USER_LIMIT,
)
from tests.helpers import (
    ClientFactory,
    LoginUser,
    PostFactory,
    create_access_token_test_tool,
    create_token_session,
    fill,
)

IP = "203.0.113.7"
OTHER_IP = "198.51.100.9"

PATHS = [
    "/v1/posts/",
    "/v1/posts/{post_id}",
    "/v1/users/owner",
    "/v1/users/owner/posts",
]


@mark.parametrize("logged_in", [True, False], ids=["logged-in", "logged-out"])
async def test_public_read_rate_limits_all_endpoints_share_one_budget(
    login: LoginUser,
    create_client: ClientFactory,
    create_post: PostFactory,
    rate_limiter: MovingWindowRateLimiter,
    logged_in: bool,
) -> None:
    owner = await login(username="owner", email="owner@example.com")
    post = await create_post(owner)
    client = owner.client if logged_in else create_client(client_host=IP)

    for path in PATHS:
        response = await client.get(path.format(post_id=post.id))
        assert response.status_code == 200

    limit, key = (
        (PUBLIC_READ_USER_LIMIT, str(owner.id))
        if logged_in
        else (PUBLIC_READ_IP_LIMIT, IP)
    )
    stats = await rate_limiter.get_window_stats(limit, key)
    assert stats.remaining == limit.amount - len(PATHS)


@mark.parametrize("path", PATHS, ids=["feed", "post", "profile", "user-posts"])
async def test_public_read_rate_limits_logged_out_rejected_past_the_ip_limit(
    login: LoginUser,
    create_client: ClientFactory,
    create_post: PostFactory,
    rate_limiter: MovingWindowRateLimiter,
    path: str,
) -> None:
    post = await create_post(await login(username="owner", email="owner@example.com"))
    await fill(rate_limiter, PUBLIC_READ_IP_LIMIT, IP)

    response = await create_client(client_host=IP).get(path.format(post_id=post.id))

    assert response.status_code == 429
    assert response.headers["Retry-After"] == str(PUBLIC_READ_IP_LIMIT.get_expiry())


@mark.parametrize("path", PATHS, ids=["feed", "post", "profile", "user-posts"])
async def test_public_read_rate_limits_logged_in_rejected_past_the_user_limit(
    login: LoginUser,
    create_post: PostFactory,
    rate_limiter: MovingWindowRateLimiter,
    path: str,
) -> None:
    owner = await login(username="owner", email="owner@example.com")
    post = await create_post(owner)
    await fill(rate_limiter, PUBLIC_READ_USER_LIMIT, str(owner.id))

    response = await owner.client.get(path.format(post_id=post.id))

    assert response.status_code == 429
    assert response.headers["Retry-After"] == str(PUBLIC_READ_USER_LIMIT.get_expiry())


async def test_public_read_rate_limits_logged_in_passes_when_the_ip_budget_is_used_up(
    login: LoginUser,
    create_client: ClientFactory,
    rate_limiter: MovingWindowRateLimiter,
) -> None:
    user = await login(username="owner", email="owner@example.com", client_host=IP)
    await fill(rate_limiter, PUBLIC_READ_IP_LIMIT, IP)

    logged_out = await create_client(client_host=IP).get("/v1/posts/")
    logged_in = await user.client.get("/v1/posts/")

    assert logged_out.status_code == 429
    assert logged_in.status_code == 200


async def test_public_read_rate_limits_one_user_on_two_ips_shares_one_budget(
    login: LoginUser,
    create_client: ClientFactory,
    rate_limiter: MovingWindowRateLimiter,
) -> None:
    user = await login(username="owner", email="owner@example.com", client_host=IP)
    access_token = user.client.cookies.get(ACCESS_COOKIE_NAME)
    assert access_token is not None
    other_client = create_client(client_host=OTHER_IP)
    other_client.cookies.set(ACCESS_COOKIE_NAME, access_token)

    for client in (user.client, other_client):
        assert (await client.get("/v1/posts/")).status_code == 200

    stats = await rate_limiter.get_window_stats(PUBLIC_READ_USER_LIMIT, str(user.id))
    assert stats.remaining == PUBLIC_READ_USER_LIMIT.amount - 2


@mark.parametrize("defect", ["garbage", "expired", "revoked"])
async def test_public_read_rate_limits_defective_cookie_counts_as_logged_out(
    login: LoginUser,
    create_client: ClientFactory,
    rate_limiter: MovingWindowRateLimiter,
    session: AsyncSession,
    defect: str,
) -> None:
    user = await login(username="owner", email="owner@example.com")
    now = datetime.now(UTC)
    sid = await create_token_session(
        session, user.id, revoked_at=now if defect == "revoked" else None
    )
    token = (
        "garbage"
        if defect == "garbage"
        else create_access_token_test_tool(
            user_id=str(user.id),
            sid=sid,
            exp=now - timedelta(minutes=1) if defect == "expired" else None,
        )
    )
    client = create_client(client_host=IP)
    client.cookies.set(ACCESS_COOKIE_NAME, token)

    response = await client.get("/v1/posts/")

    assert response.status_code == 200
    ip_stats = await rate_limiter.get_window_stats(PUBLIC_READ_IP_LIMIT, IP)
    assert ip_stats.remaining == PUBLIC_READ_IP_LIMIT.amount - 1
    user_stats = await rate_limiter.get_window_stats(
        PUBLIC_READ_USER_LIMIT, str(user.id)
    )
    assert user_stats.remaining == PUBLIC_READ_USER_LIMIT.amount
