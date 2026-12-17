import asyncio
from typing import Any
from uuid import uuid4

from httpx import Response
from limits.aio.strategies import MovingWindowRateLimiter
from pytest import MonkeyPatch, mark
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import USERNAME_CHANGE_USER_LIMIT
from app.models.user import User
from app.repositories.user import update_user
from tests.helpers import TEST_PASSWORD, ClientFactory, LoginUser, fill


async def test_users_username_rate_limits_second_change_rejected(
    login: LoginUser,
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")

    first = await user.client.patch("/v1/users/me", json={"username": "first_name"})
    second = await user.client.patch("/v1/users/me", json={"username": "second_name"})

    assert first.status_code == 200
    assert second.status_code == 429
    assert second.headers["Retry-After"] == str(USERNAME_CHANGE_USER_LIMIT.get_expiry())
    refetch = await user.client.get("/v1/users/me")
    assert refetch.json()["username"] == "first_name"


@mark.parametrize(
    ("payload", "status_code"),
    [
        ({"username": "taken_name"}, 409),
        ({"username": "admin"}, 422),
        ({"username": "vojta123"}, 200),
        ({}, 200),
    ],
    ids=["taken", "reserved", "unchanged", "empty"],
)
async def test_users_username_rate_limits_no_change_uses_no_slot(
    login: LoginUser,
    rate_limiter: MovingWindowRateLimiter,
    payload: dict[str, str],
    status_code: int,
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    await login(username="taken_name", email="taken@example.com")

    response = await user.client.patch("/v1/users/me", json=payload)

    assert response.status_code == status_code
    stats = await rate_limiter.get_window_stats(
        USERNAME_CHANGE_USER_LIMIT, str(user.id)
    )
    assert stats.remaining == 1


async def test_users_username_rate_limits_other_user_on_the_same_ip_still_passes(
    login: LoginUser,
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    other_user = await login(username="other_user", email="other@example.com")

    first = await user.client.patch("/v1/users/me", json={"username": "new_name"})
    other = await other_user.client.patch(
        "/v1/users/me", json={"username": "other_new_name"}
    )

    assert first.status_code == 200
    assert other.status_code == 200


async def test_users_username_rate_limits_over_limit_calls_for_used_username_429(
    login: LoginUser, session: AsyncSession, rate_limiter: MovingWindowRateLimiter
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    blocked = await login(username="blocked123", email="other@example.com")
    deactivated = await login(
        username="deactivated", email="other_deactivated@example.com"
    )

    await session.execute(
        update(User).where(User.id == deactivated.id).values(is_active=False)
    )
    block = await user.client.put(f"/v1/users/{blocked.username}/block")
    assert block.status_code == 204

    await fill(rate_limiter, USERNAME_CHANGE_USER_LIMIT, str(user.id))

    response1 = await user.client.patch("/v1/users/me", json={"username": "blocked123"})
    assert response1.status_code == 429
    response2 = await user.client.patch(
        "/v1/users/me", json={"username": "deactivated"}
    )
    assert response2.status_code == 429


async def test_users_username_rate_limits_current_username_passes_over_the_limit(
    login: LoginUser, rate_limiter: MovingWindowRateLimiter
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    await fill(rate_limiter, USERNAME_CHANGE_USER_LIMIT, str(user.id))

    response = await user.client.patch("/v1/users/me", json={"username": "vojta123"})

    assert response.status_code == 200
    assert response.json()["username"] == "vojta123"


async def test_users_username_rate_limits_two_changes_at_once_only_one_succeeds(
    concurrency_email: str, create_client: ClientFactory, monkeypatch: MonkeyPatch
) -> None:
    client = create_client()
    register = await client.post(
        "/v1/auth/register",
        json={
            "email": concurrency_email,
            "password": TEST_PASSWORD,
            "username": str(uuid4()),
        },
    )
    assert register.status_code == 201
    login = await client.post(
        "/v1/auth/login", json={"email": concurrency_email, "password": TEST_PASSWORD}
    )
    assert login.status_code == 200
    running = 0
    max_running = 0

    async def slow_update_user(
        session: AsyncSession, user: User, payload: dict[str, Any]
    ) -> None:
        nonlocal running, max_running
        running += 1
        max_running = max(max_running, running)
        await asyncio.sleep(0.05)
        await update_user(session, user, payload)
        running -= 1

    monkeypatch.setattr("app.services.users.update_user", slow_update_user)

    async def change_username(username: str) -> Response:
        return await client.patch("/v1/users/me", json={"username": username})

    responses = await asyncio.gather(
        change_username(str(uuid4())), change_username(str(uuid4()))
    )

    assert max_running == 2
    assert sorted(response.status_code for response in responses) == [200, 429]
    winner = next(response for response in responses if response.status_code == 200)
    refetch = await client.get("/v1/users/me")
    assert refetch.json()["username"] == winner.json()["username"]
