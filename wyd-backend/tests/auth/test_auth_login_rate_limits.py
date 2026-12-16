import asyncio
from datetime import timedelta

from httpx import Response
from limits import RateLimitItem
from limits.aio.strategies import MovingWindowRateLimiter
from pytest import MonkeyPatch, mark
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from time_machine import travel

from app.core.constants import (
    LOGIN_EMAIL_IP_LIMITS,
    LOGIN_EMAIL_LIMIT,
    LOGIN_IP_LIMIT,
    RATE_LIMITED_MESSAGE,
)
from app.models.session import TokenSession
from tests.helpers import TEST_PASSWORD, ClientFactory, SessionFactory

EMAIL = "victim@example.com"
IP = "203.0.113.7"
WRONG_PASSWORD = "wrong-password-123"

PER_MINUTE, PER_HOUR, PER_DAY = LOGIN_EMAIL_IP_LIMITS


async def fill(
    rate_limiter: MovingWindowRateLimiter, limit: RateLimitItem, *identifiers: str
) -> None:
    for _ in range(limit.amount):
        assert await rate_limiter.hit(limit, *identifiers)


# Only the one limit is full, so the 429 can only come from it (L2-L4, L7, L8).
# Retry-After is that limit's whole window, because every slot was taken just now.
@mark.parametrize(
    ("limit", "identifiers"),
    [
        (PER_MINUTE, (EMAIL, IP)),
        (PER_HOUR, (EMAIL, IP)),
        (PER_DAY, (EMAIL, IP)),
        (LOGIN_IP_LIMIT, (IP,)),
        (LOGIN_EMAIL_LIMIT, (EMAIL,)),
    ],
    ids=["email-ip-minute", "email-ip-hour", "email-ip-day", "ip", "email"],
)
async def test_auth_login_rate_limits_each_limit_trips_on_its_own(
    create_client: ClientFactory,
    rate_limiter: MovingWindowRateLimiter,
    limit: RateLimitItem,
    identifiers: tuple[str, ...],
) -> None:
    await fill(rate_limiter, limit, *identifiers)
    client = create_client(client_host=IP)

    response = await client.post(
        "/v1/auth/login", json={"email": EMAIL, "password": WRONG_PASSWORD}
    )

    assert response.status_code == 429
    assert response.json() == {"detail": RATE_LIMITED_MESSAGE}
    assert response.headers["Retry-After"] == str(limit.get_expiry())


async def test_auth_login_rate_limits_other_email_and_ip_still_pass(
    create_client: ClientFactory,
    rate_limiter: MovingWindowRateLimiter,
) -> None:
    await fill(rate_limiter, PER_MINUTE, EMAIL, IP)

    other_email = await create_client(client_host=IP).post(
        "/v1/auth/login", json={"email": "other@example.com", "password": TEST_PASSWORD}
    )
    other_ip = await create_client(client_host="198.51.100.9").post(
        "/v1/auth/login", json={"email": EMAIL, "password": TEST_PASSWORD}
    )

    assert other_email.status_code == 401
    assert other_ip.status_code == 401


@mark.parametrize(
    "spelling",
    ["Victim@Example.com", "VICTIM@EXAMPLE.COM", "  victim@example.com  "],
    ids=["mixed-case", "upper-case", "surrounding-spaces"],
)
async def test_auth_login_rate_limits_email_spellings_share_one_counter(
    create_client: ClientFactory, spelling: str
) -> None:
    client = create_client(client_host=IP)
    for _ in range(PER_MINUTE.amount):
        response = await client.post(
            "/v1/auth/login", json={"email": EMAIL, "password": WRONG_PASSWORD}
        )
        assert response.status_code == 401

    response = await client.post(
        "/v1/auth/login", json={"email": spelling, "password": WRONG_PASSWORD}
    )

    assert response.status_code == 429


async def test_auth_login_rate_limits_success_clears_only_email_ip(
    create_client: ClientFactory,
    rate_limiter: MovingWindowRateLimiter,
) -> None:
    client = create_client(client_host=IP)
    register = await client.post(
        "/v1/auth/register",
        json={"username": "victim", "email": EMAIL, "password": TEST_PASSWORD},
    )
    assert register.status_code == 201
    for _ in range(3):
        response = await client.post(
            "/v1/auth/login", json={"email": EMAIL, "password": WRONG_PASSWORD}
        )
        assert response.status_code == 401

    response = await client.post(
        "/v1/auth/login", json={"email": EMAIL, "password": TEST_PASSWORD}
    )
    assert response.status_code == 200

    for limit in LOGIN_EMAIL_IP_LIMITS:
        stats = await rate_limiter.get_window_stats(limit, EMAIL, IP)
        assert stats.remaining == limit.amount
    ip_stats = await rate_limiter.get_window_stats(LOGIN_IP_LIMIT, IP)
    assert ip_stats.remaining == LOGIN_IP_LIMIT.amount - 4
    email_stats = await rate_limiter.get_window_stats(LOGIN_EMAIL_LIMIT, EMAIL)
    assert email_stats.remaining == LOGIN_EMAIL_LIMIT.amount - 4


async def test_auth_login_rate_limits_correct_password_over_limit_429_no_session(
    create_client: ClientFactory,
    session: AsyncSession,
) -> None:
    client = create_client(client_host=IP)
    register = await client.post(
        "/v1/auth/register",
        json={"username": "victim", "email": EMAIL, "password": TEST_PASSWORD},
    )
    assert register.status_code == 201
    for _ in range(PER_MINUTE.amount):
        response = await client.post(
            "/v1/auth/login", json={"email": EMAIL, "password": WRONG_PASSWORD}
        )
        assert response.status_code == 401

    response = await client.post(
        "/v1/auth/login", json={"email": EMAIL, "password": TEST_PASSWORD}
    )

    assert response.status_code == 429
    assert "set-cookie" not in response.headers
    no_session = (
        await session.scalars(select(func.count()).select_from(TokenSession))
    ).one()
    assert no_session == 0


# Minute and hour both full: retrying after the minute would still hit the hour.
async def test_auth_login_rate_limits_retry_after_is_longest_wait(
    create_client: ClientFactory,
    rate_limiter: MovingWindowRateLimiter,
) -> None:
    await fill(rate_limiter, PER_MINUTE, EMAIL, IP)
    await fill(rate_limiter, LOGIN_EMAIL_LIMIT, EMAIL)
    client = create_client(client_host=IP)

    response = await client.post(
        "/v1/auth/login", json={"email": EMAIL, "password": WRONG_PASSWORD}
    )

    assert response.status_code == 429
    assert response.headers["Retry-After"] == str(LOGIN_EMAIL_LIMIT.get_expiry())


async def test_auth_login_rate_limits_blocked_now_open_after_a_minute(
    rate_limiter: MovingWindowRateLimiter, create_client: ClientFactory
) -> None:
    client = create_client(client_host=IP)
    response = await client.post(
        "/v1/auth/register",
        json={"email": EMAIL, "password": TEST_PASSWORD, "username": "Vojta123"},
    )
    assert response.status_code == 201

    with travel(0, tick=False) as traveller:
        traveller.shift(timedelta(seconds=50))
        response_1 = await client.post(
            "/v1/auth/login", json={"email": EMAIL, "password": "wrong-password"}
        )
        assert response_1.status_code == 401

        response_2 = await client.post(
            "/v1/auth/login", json={"email": EMAIL, "password": "wrong-password"}
        )
        assert response_2.status_code == 401

        response_3 = await client.post(
            "/v1/auth/login", json={"email": EMAIL, "password": "wrong-password"}
        )
        assert response_3.status_code == 401

        response_4 = await client.post(
            "/v1/auth/login", json={"email": EMAIL, "password": "wrong-password"}
        )
        assert response_4.status_code == 401

        response_5 = await client.post(
            "/v1/auth/login", json={"email": EMAIL, "password": "wrong-password"}
        )
        assert response_5.status_code == 401

        traveller.shift(timedelta(seconds=15))
        response_fine = await client.post(
            "/v1/auth/login", json={"email": EMAIL, "password": "wrong-password"}
        )
        assert response_fine.status_code == 429

        traveller.shift(timedelta(seconds=55))
        response_fine = await client.post(
            "/v1/auth/login", json={"email": EMAIL, "password": "wrong-password"}
        )
        assert response_fine.status_code == 401


async def test_auth_login_rate_limits_email_with_no_account_behaves_exactly_like_a_real_one(  # noqa: E501
    rate_limiter: MovingWindowRateLimiter,
    create_client: ClientFactory,
) -> None:
    client = create_client(client_host=IP)
    register = await client.post(
        "/v1/auth/register",
        json={"email": EMAIL, "password": TEST_PASSWORD, "username": "Vojta123"},
    )
    assert register.status_code == 201

    existing_email_statuses = []
    for _ in range(PER_MINUTE.amount):
        response = await client.post(
            "/v1/auth/login",
            json={
                "email": EMAIL,
                "password": WRONG_PASSWORD,
            },
        )
        existing_email_statuses.append(response.status_code)

    response_existing_email = await client.post(
        "/v1/auth/login",
        json={
            "email": EMAIL,
            "password": WRONG_PASSWORD,
        },
    )

    non_existing_email_statuses = []
    for _ in range(PER_MINUTE.amount):
        response = await client.post(
            "/v1/auth/login",
            json={"email": "no-exist@example.com", "password": WRONG_PASSWORD},
        )
        non_existing_email_statuses.append(response.status_code)

    response_non_existing_email = await client.post(
        "/v1/auth/login",
        json={"email": "no-exist@example.com", "password": WRONG_PASSWORD},
    )

    assert existing_email_statuses == non_existing_email_statuses
    assert response_existing_email.status_code == 429
    assert (
        response_existing_email.status_code == response_non_existing_email.status_code
    )
    assert response_existing_email.text == response_non_existing_email.text
    assert (
        response_existing_email.headers["Retry-After"]
        == response_non_existing_email.headers["Retry-After"]
    )


async def test_auth_login_rate_limits_many_wrong_password_at_once_5_get_401_rest_429(
    concurrent_session_factory: SessionFactory,
    create_client: ClientFactory,
    monkeypatch: MonkeyPatch,
) -> None:
    client = create_client(client_host=IP)
    called_times = 0
    concurrent_counter = 0
    max_concurrent = 0

    async def spy(plain_password: str) -> None:
        nonlocal called_times
        nonlocal concurrent_counter
        nonlocal max_concurrent
        concurrent_counter += 1
        max_concurrent = max(concurrent_counter, max_concurrent)
        called_times += 1
        await asyncio.sleep(0.2)
        concurrent_counter -= 1

    monkeypatch.setattr("app.services.auth.hash_password", spy)

    async def make_login_attempt() -> Response:
        return await client.post(
            "v1/auth/login", json={"email": EMAIL, "password": TEST_PASSWORD}
        )

    many_calls = await asyncio.gather(
        make_login_attempt(),
        make_login_attempt(),
        make_login_attempt(),
        make_login_attempt(),
        make_login_attempt(),
        make_login_attempt(),
        make_login_attempt(),
        make_login_attempt(),
        make_login_attempt(),
    )
    assert (
        len(
            [
                response.status_code
                for response in many_calls
                if response.status_code == 401
            ]
        )
        == 5
    )
    assert (
        len(
            [
                response.status_code
                for response in many_calls
                if response.status_code == 429
            ]
        )
        == 4
    )
    assert called_times == 5
    assert max_concurrent == 5
