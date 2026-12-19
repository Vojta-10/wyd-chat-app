import json
from collections.abc import Callable, Sequence
from typing import Any

from httpx import ConnectError, ReadTimeout, Request, Response
from limits.aio.strategies import MovingWindowRateLimiter
from pytest import MonkeyPatch, mark, raises
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import REGISTER_IP_LIMIT
from app.core.security import hash_password
from app.models.user import User
from tests.helpers import (
    JSON_HEADERS,
    LONE_SURROGATE,
    PWD,
    TEST_PASSWORD,
    ClientFactory,
    HIBPClientFactory,
    LoginUser,
    fill,
    hibp_response,
    recording_handler,
)


async def test_auth_register_happy_path(create_client: ClientFactory) -> None:
    client = create_client()
    created_user = await client.post(
        url="/v1/auth/register",
        json={
            "email": "vojta@example.com",
            "password": "vojtavojta123",
            "username": "Vojtaskos123",
        },
    )
    assert created_user.status_code == 201
    data = created_user.json()
    assert data.keys() == {"id", "created_at", "username"}
    assert data["username"] == "Vojtaskos123"


@mark.parametrize(
    "username, email, detail",
    [
        ("vojta321", "VOJTA123@Example.com", "Email already registered"),
        ("VOJTA123", "vojta321@example.com", "Username already in use"),
    ],
)
async def test_auth_register_taken_different_case_409(
    login: LoginUser,
    create_client: ClientFactory,
    username: str,
    email: str,
    detail: str,
) -> None:
    await login(username="vojta123", email="vojta123@example.com")
    client = create_client()
    response = await client.post(
        "/v1/auth/register",
        json={"username": username, "email": email, "password": TEST_PASSWORD},
    )
    assert response.status_code == 409
    assert response.json() == {"detail": detail}


@mark.parametrize(
    "field, value, error_type",
    [
        # SecretStr isn't a plain str schema: generic too_short / too_long
        ("password", "a" * 11, "too_short"),
        ("password", "a" * 129, "too_long"),
        ("username", "vojta 123", "string_pattern_mismatch"),
        ("username", "vojta@123", "string_pattern_mismatch"),
        ("username", "abcd", "string_too_short"),
        ("username", "a" * 65, "string_too_long"),
        ("email", "not-an-email", "value_error"),
        # 256 chars: email-validator rejects it before max_length=254 can
        (
            "email",
            "a" * 64 + "@" + "b" * 63 + "." + "c" * 63 + "." + "d" * 63,
            "value_error",
        ),
    ],
)
async def test_auth_register_validation_422(
    create_client: ClientFactory, field: str, value: str, error_type: str
) -> None:
    client = create_client()
    payload = {
        "username": "vojta123",
        "email": "vojta123@example.com",
        "password": TEST_PASSWORD,
    }
    payload[field] = value

    response = await client.post("/v1/auth/register", json=payload)
    assert response.status_code == 422
    assert response.json()["detail"][0]["type"] == error_type
    assert response.json()["detail"][0]["loc"] == ["body", field]


@mark.parametrize("password", ["a" * 12, "a" * 128])
async def test_auth_register_password_length_valid_edges(
    create_client: ClientFactory, password: str
) -> None:
    client = create_client()

    response = await client.post(
        "/v1/auth/register",
        json={
            "username": "vojta123",
            "email": "vojta123@example.com",
            "password": password,
        },
    )
    assert response.status_code == 201


@mark.parametrize(
    "extra_field, value",
    [("is_active", False), ("id", "00000000-0000-0000-0000-000000000000")],
)
async def test_auth_register_extra_field_rejected_422(
    create_client: ClientFactory, extra_field: str, value: Any
) -> None:
    client = create_client()

    response = await client.post(
        "/v1/auth/register",
        json={
            "username": "vojta123",
            "email": "vojta123@example.com",
            "password": TEST_PASSWORD,
            extra_field: value,
        },
    )
    assert response.status_code == 422
    assert response.json()["detail"][0]["type"] == "extra_forbidden"
    assert response.json()["detail"][0]["loc"] == ["body", extra_field]


async def test_auth_register_re_raise_on_unfamiliar_constraint_name(
    create_client: ClientFactory,
    monkeypatch: MonkeyPatch,
) -> None:
    client = create_client()

    async def raise_error(
        self: AsyncSession, objects: Sequence[Any] | None = None
    ) -> None:
        class FakeAsyncpgError(Exception):
            def __init__(self, constraint_name: str) -> None:
                self.constraint_name = constraint_name

        orig = Exception("driver error")
        orig.__cause__ = FakeAsyncpgError("ix_random_constraint")
        raise IntegrityError("INSERT ...", {}, orig)

    monkeypatch.setattr(AsyncSession, "flush", raise_error)
    with raises(IntegrityError):
        await client.post(
            "/v1/auth/register",
            json={
                "username": "vojta321",
                "email": "vojta321@example.com",
                "password": "secret_password",
            },
        )


@mark.parametrize("reserved_name", ["admin", "Admin", "SUPPORT", "wyd-support"])
async def test_auth_register_reserved_username_422(
    create_client: ClientFactory, reserved_name: str
) -> None:
    client = create_client()

    response = await client.post(
        "/v1/auth/register",
        json={
            "username": reserved_name,
            "email": "vojta123@example.com",
            "password": TEST_PASSWORD,
        },
    )
    assert response.status_code == 422
    assert response.json()["detail"][0]["type"] == "value_error"
    assert response.json()["detail"][0]["loc"] == ["body", "username"]
    assert response.json()["detail"][0]["msg"] == "Value error, Reserved username"


async def test_auth_register_compromised_password(
    create_client: ClientFactory,
    monkeypatch: MonkeyPatch,
    hibp_client: HIBPClientFactory,
    session: AsyncSession,
) -> None:
    def handler(request: Request) -> Response:
        return Response(status_code=200, text=hibp_response[5:])

    hibp_client(handler=handler)
    client = create_client()
    called_times = 0

    original_hash = hash_password

    async def spy(plain_password: str) -> str:
        nonlocal called_times
        called_times += 1
        return await original_hash(plain_password=plain_password)

    monkeypatch.setattr("app.services.auth.hash_password", spy)

    response = await client.post(
        "/v1/auth/register",
        json={
            "email": "vojta123@example.com",
            "password": PWD,
            "username": "vojtavojta123",
        },
    )
    assert response.status_code == 400
    assert (
        response.json()["detail"]
        == "Given password was found on a list of compromised passwords."
    )

    second_call = await client.post(
        "/v1/auth/register",
        json={
            "email": "vojta123@example.com",
            "password": TEST_PASSWORD,
            "username": "vojtavojta123",
        },
    )
    assert second_call.status_code == 201

    assert await session.scalar(select(func.count()).select_from(User)) == 1

    assert called_times == 1


def hibp_times_out(request: Request) -> Response:
    raise ReadTimeout("timed out", request=request)


def hibp_refuses_connection(request: Request) -> Response:
    raise ConnectError("connection refused", request=request)


def hibp_answers_503(request: Request) -> Response:
    return Response(status_code=503, text="Service Unavailable")


@mark.parametrize(
    "handler, status_code, detail",
    [
        (hibp_times_out, 504, "Request timed out. Try again."),
        (hibp_refuses_connection, 503, "Something went wrong. Try again."),
        (hibp_answers_503, 503, "Something went wrong. Try again."),
    ],
    ids=["timeout", "connection-refused", "hibp-503"],
)
async def test_auth_register_hibp_unavailable_fails_closed_no_hash_no_row(
    create_client: ClientFactory,
    hibp_client: HIBPClientFactory,
    monkeypatch: MonkeyPatch,
    session: AsyncSession,
    handler: Callable[[Request], Response],
    status_code: int,
    detail: str,
) -> None:
    hibp_client(handler=handler)
    hashed = 0

    async def spy(plain_password: str) -> str:
        nonlocal hashed
        hashed += 1
        return "not-a-hash"

    monkeypatch.setattr("app.services.auth.hash_password", spy)

    response = await create_client().post(
        "/v1/auth/register",
        json={
            "email": "vojta123@example.com",
            "password": TEST_PASSWORD,
            "username": "vojta123",
        },
    )

    assert response.status_code == status_code
    assert response.json() == {"detail": detail}
    assert hashed == 0
    assert await session.scalar(select(func.count()).select_from(User)) == 0


# The valid register afterwards proves the recorder sees requests.
@mark.parametrize(
    "password",
    ["a" * 11, f"{TEST_PASSWORD}{LONE_SURROGATE}"],
    ids=["too-short", "lone-surrogate"],
)
async def test_auth_register_invalid_password_422_makes_no_hibp_request(
    create_client: ClientFactory, hibp_client: HIBPClientFactory, password: str
) -> None:
    requests: list[Request] = []
    hibp_client(handler=recording_handler(requests))
    client = create_client()

    invalid = await client.post(
        "/v1/auth/register",
        content=json.dumps(
            {
                "email": "vojta123@example.com",
                "password": password,
                "username": "vojta123",
            }
        ),
        headers=JSON_HEADERS,
    )
    assert invalid.status_code == 422
    assert requests == []

    valid = await client.post(
        "/v1/auth/register",
        json={
            "email": "vojta123@example.com",
            "password": TEST_PASSWORD,
            "username": "vojta123",
        },
    )
    assert valid.status_code == 201
    assert len(requests) == 1


async def test_auth_register_rate_limited_429_makes_no_hibp_request(
    create_client: ClientFactory,
    hibp_client: HIBPClientFactory,
    rate_limiter: MovingWindowRateLimiter,
) -> None:
    requests: list[Request] = []
    hibp_client(handler=recording_handler(requests))
    await fill(rate_limiter, REGISTER_IP_LIMIT, "203.0.113.7")
    payload = {
        "email": "vojta123@example.com",
        "password": TEST_PASSWORD,
        "username": "vojta123",
    }

    blocked = await create_client(client_host="203.0.113.7").post(
        "/v1/auth/register", json=payload
    )
    assert blocked.status_code == 429
    assert requests == []

    other_ip = await create_client(client_host="198.51.100.9").post(
        "/v1/auth/register", json=payload
    )
    assert other_ip.status_code == 201
    assert len(requests) == 1


# Otherwise testing passwords against HIBP through WYD would be free.
async def test_auth_register_breached_password_uses_a_slot(
    create_client: ClientFactory,
    hibp_client: HIBPClientFactory,
    rate_limiter: MovingWindowRateLimiter,
) -> None:
    def handler(request: Request) -> Response:
        return Response(status_code=200, text=hibp_response[5:])

    hibp_client(handler=handler)

    response = await create_client(client_host="203.0.113.7").post(
        "/v1/auth/register",
        json={"email": "vojta123@example.com", "password": PWD, "username": "vojta123"},
    )

    assert response.status_code == 400
    stats = await rate_limiter.get_window_stats(REGISTER_IP_LIMIT, "203.0.113.7")
    assert stats.remaining == REGISTER_IP_LIMIT.amount - 1
