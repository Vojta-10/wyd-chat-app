from limits.aio.strategies import MovingWindowRateLimiter
from pytest import MonkeyPatch
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import RATE_LIMITED_MESSAGE, REGISTER_IP_LIMIT
from app.models.user import User
from tests.helpers import TEST_PASSWORD, ClientFactory

IP = "203.0.113.7"


def new_user(n: int) -> dict[str, str]:
    return {
        "username": f"user{n}",
        "email": f"user{n}@example.com",
        "password": TEST_PASSWORD,
    }


# R1: five registrations pass, the sixth gets 429 before Argon2 and the insert.
async def test_auth_register_rate_limits_6th_from_one_ip_429_no_hash_no_row(
    create_client: ClientFactory,
    session: AsyncSession,
    monkeypatch: MonkeyPatch,
) -> None:
    client = create_client(client_host=IP)
    for n in range(REGISTER_IP_LIMIT.amount):
        response = await client.post("/v1/auth/register", json=new_user(n))
        assert response.status_code == 201

    hashed = 0

    async def spy(plain_password: str) -> str:
        nonlocal hashed
        hashed += 1
        return "not-a-hash"

    monkeypatch.setattr("app.services.auth.hash_password", spy)

    blocked = await client.post("/v1/auth/register", json=new_user(99))

    assert blocked.status_code == 429
    assert blocked.json() == {"detail": RATE_LIMITED_MESSAGE}
    assert blocked.headers["Retry-After"] == str(REGISTER_IP_LIMIT.get_expiry())
    assert hashed == 0
    users = (await session.scalars(select(func.count()).select_from(User))).one()
    assert users == REGISTER_IP_LIMIT.amount


async def test_auth_register_rate_limits_other_ip_still_passes(
    create_client: ClientFactory, rate_limiter: MovingWindowRateLimiter
) -> None:
    for _ in range(REGISTER_IP_LIMIT.amount):
        assert await rate_limiter.hit(REGISTER_IP_LIMIT, IP)

    response = await create_client(client_host="198.51.100.9").post(
        "/v1/auth/register", json=new_user(1)
    )

    assert response.status_code == 201


# A 409 says whether an email is taken, so a failed registration must cost a
# slot too, or probing for taken emails would be free.
async def test_auth_register_rate_limits_taken_email_uses_a_slot(
    create_client: ClientFactory, rate_limiter: MovingWindowRateLimiter
) -> None:
    client = create_client(client_host=IP)
    first = await client.post("/v1/auth/register", json=new_user(1))
    assert first.status_code == 201

    taken = await client.post(
        "/v1/auth/register", json={**new_user(2), "email": "user1@example.com"}
    )

    assert taken.status_code == 409
    stats = await rate_limiter.get_window_stats(REGISTER_IP_LIMIT, IP)
    assert stats.remaining == REGISTER_IP_LIMIT.amount - 2
