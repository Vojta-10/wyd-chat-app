from collections.abc import Sequence
from typing import Any

from pytest import MonkeyPatch, mark, raises
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from tests.helpers import TEST_PASSWORD, ClientFactory, LoginUser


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
        # same email, other case; the username is new, so only the email can clash
        ("vojta321", "VOJTA123@Example.com", "Email already registered"),
        # same username, other case; the email is new, so only the username can clash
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
    session: AsyncSession,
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
