from limits.aio.strategies import MovingWindowRateLimiter
from pytest import mark
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import (
    RATE_LIMITED_MESSAGE,
    REFRESH_COOKIE_NAME,
    REFRESH_IP_LIMIT,
)
from app.models.refresh_token import RefreshToken
from tests.helpers import ClientFactory, LoginUser

IP = "203.0.113.7"
GARBAGE_TOKEN = "not-a-real-refresh-token"


async def fill_ip(rate_limiter: MovingWindowRateLimiter, ip: str) -> None:
    for _ in range(REFRESH_IP_LIMIT.amount):
        assert await rate_limiter.hit(REFRESH_IP_LIMIT, ip)


# The IP limit runs before the token lookup, so a garbage token gets the 429.
async def test_auth_refresh_rate_limits_ip_full_429(
    create_client: ClientFactory, rate_limiter: MovingWindowRateLimiter
) -> None:
    await fill_ip(rate_limiter, IP)
    client = create_client(client_host=IP)
    client.cookies.set(name=REFRESH_COOKIE_NAME, value=GARBAGE_TOKEN, path="/v1/auth")

    response = await client.post("/v1/auth/refresh")

    assert response.status_code == 429
    assert response.json() == {"detail": RATE_LIMITED_MESSAGE}
    assert response.headers["Retry-After"] == str(REFRESH_IP_LIMIT.get_expiry())


async def test_auth_refresh_rate_limits_other_ip_still_passes(
    create_client: ClientFactory, rate_limiter: MovingWindowRateLimiter
) -> None:
    await fill_ip(rate_limiter, IP)
    client = create_client(client_host="198.51.100.9")
    client.cookies.set(name=REFRESH_COOKIE_NAME, value=GARBAGE_TOKEN, path="/v1/auth")

    response = await client.post("/v1/auth/refresh")

    assert response.status_code == 401


# Failed refreshes cost a slot too: that is what stops one IP trying token after
# token. Red if the limit ran only after a valid token.
@mark.parametrize("cookie", [GARBAGE_TOKEN, None], ids=["garbage-token", "no-token"])
async def test_auth_refresh_rate_limits_failed_refresh_uses_an_ip_slot(
    create_client: ClientFactory,
    rate_limiter: MovingWindowRateLimiter,
    cookie: str | None,
) -> None:
    client = create_client(client_host=IP)
    if cookie is not None:
        client.cookies.set(name=REFRESH_COOKIE_NAME, value=cookie, path="/v1/auth")

    response = await client.post("/v1/auth/refresh")

    assert response.status_code == 401
    stats = await rate_limiter.get_window_stats(REFRESH_IP_LIMIT, IP)
    assert stats.remaining == REFRESH_IP_LIMIT.amount - 1


# A valid token over the IP limit: no rotation, no new row, no cookies. Red if
# the limit ran after the service.
async def test_auth_refresh_rate_limits_valid_token_over_ip_limit_no_rotation(
    session: AsyncSession,
    login: LoginUser,
    rate_limiter: MovingWindowRateLimiter,
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    await fill_ip(rate_limiter, "127.0.0.1")  # create_client's default host
    rows_before = (
        await session.scalars(select(func.count()).select_from(RefreshToken))
    ).one()

    response = await user.client.post("/v1/auth/refresh")

    assert response.status_code == 429
    assert "set-cookie" not in response.headers
    rows_after = (
        await session.scalars(select(func.count()).select_from(RefreshToken))
    ).one()
    assert rows_after == rows_before == 1
