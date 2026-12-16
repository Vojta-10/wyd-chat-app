from datetime import UTC, datetime, timedelta
from uuid import UUID

from limits.aio.strategies import MovingWindowRateLimiter
from pytest import mark
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from time_machine import travel

from app.core.constants import (
    RATE_LIMITED_MESSAGE,
    REFRESH_COOKIE_NAME,
    REFRESH_IP_LIMIT,
    REFRESH_SESSION_LIMIT,
)
from app.models.refresh_token import RefreshToken
from app.models.session import TokenSession
from tests.helpers import TEST_PASSWORD, ClientFactory, LoginUser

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


async def session_id_of(session: AsyncSession, user_id: UUID) -> UUID:
    return (
        await session.scalars(
            select(TokenSession.family_id).where(TokenSession.user_id == user_id)
        )
    ).one()


# R2: ten rotations pass, the eleventh gets 429 without rotating, and the same
# token works once the minute has passed.
async def test_auth_refresh_rate_limits_11th_refresh_of_a_session_429_then_works(
    session: AsyncSession, login: LoginUser
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")

    with travel(datetime.now(UTC), tick=False) as traveller:
        for _ in range(REFRESH_SESSION_LIMIT.amount):
            assert (await user.client.post("/v1/auth/refresh")).status_code == 204
        blocked = await user.client.post("/v1/auth/refresh")
        rows = (
            await session.scalars(select(func.count()).select_from(RefreshToken))
        ).one()

        traveller.shift(timedelta(seconds=61))
        after_wait = await user.client.post("/v1/auth/refresh")

    assert blocked.status_code == 429
    assert blocked.json() == {"detail": RATE_LIMITED_MESSAGE}
    assert blocked.headers["Retry-After"] == str(REFRESH_SESSION_LIMIT.get_expiry())
    assert "set-cookie" not in blocked.headers
    assert rows == 1 + REFRESH_SESSION_LIMIT.amount
    assert after_wait.status_code == 204


# R3: tokens that match no session never reach the session limit, so they can't
# use up a real session's budget. Red if the session limit ran before the lookup.
@mark.parametrize("cookie", [GARBAGE_TOKEN, None], ids=["garbage-token", "no-token"])
async def test_auth_refresh_rate_limits_bad_tokens_leave_session_budget_alone(
    create_client: ClientFactory, login: LoginUser, cookie: str | None
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    attacker = create_client(client_host=IP)
    if cookie is not None:
        attacker.cookies.set(name=REFRESH_COOKIE_NAME, value=cookie, path="/v1/auth")
    for _ in range(REFRESH_SESSION_LIMIT.amount + 5):
        assert (await attacker.post("/v1/auth/refresh")).status_code == 401

    for _ in range(REFRESH_SESSION_LIMIT.amount):
        assert (await user.client.post("/v1/auth/refresh")).status_code == 204


# R4: the key is the session, not the user. Red if it were the user id.
async def test_auth_refresh_rate_limits_two_sessions_of_one_user_separate_budgets(
    create_client: ClientFactory, login: LoginUser
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    second_device = create_client()
    second_login = await second_device.post(
        "/v1/auth/login",
        json={"email": "vojta123@example.com", "password": TEST_PASSWORD},
    )
    assert second_login.status_code == 200

    for _ in range(REFRESH_SESSION_LIMIT.amount):
        assert (await user.client.post("/v1/auth/refresh")).status_code == 204
    assert (await user.client.post("/v1/auth/refresh")).status_code == 429

    assert (await second_device.post("/v1/auth/refresh")).status_code == 204


# Decided 2026-12-16: a refresh that fails after the lookup (here: a revoked
# session) still uses a slot. Red if the limit moved below the session checks.
async def test_auth_refresh_rate_limits_refresh_of_revoked_session_uses_a_slot(
    session: AsyncSession,
    login: LoginUser,
    rate_limiter: MovingWindowRateLimiter,
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    session_id = await session_id_of(session, user.id)
    await session.execute(
        update(TokenSession)
        .where(TokenSession.family_id == session_id)
        .values(revoked_at=datetime.now(UTC))
    )

    response = await user.client.post("/v1/auth/refresh")

    assert response.status_code == 401
    stats = await rate_limiter.get_window_stats(REFRESH_SESSION_LIMIT, str(session_id))
    assert stats.remaining == REFRESH_SESSION_LIMIT.amount - 1
