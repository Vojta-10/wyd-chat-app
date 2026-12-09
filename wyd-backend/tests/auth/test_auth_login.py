from http.cookies import SimpleCookie

from argon2 import PasswordHasher
from pytest import MonkeyPatch, mark
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.constants import (
    ACCESS_COOKIE_NAME,
    DUMMY_HASH_PASSWORD,
    REFRESH_COOKIE_NAME,
    SESSION_ABSOLUTE_LIFETIME,
)
from app.core.security import ph
from app.models.user import User
from tests.helpers import TEST_PASSWORD, ClientFactory, LoginUser


async def test_auth_login_happy_path(login: LoginUser) -> None:
    user = await login(
        username="ahojda123", password="secret123123", email="vojta@example.com"
    )
    assert user.username == "ahojda123"
    assert user.client.cookies.get(ACCESS_COOKIE_NAME)


@mark.parametrize(
    "registered_email, login_email",
    [
        # upper case in the login only: lower() on the input side is needed
        ("vojta123@example.com", "VOJTA123@EXAMPLE.COM"),
        # upper case in the stored email only: lower() on the column is needed
        ("Vojta123@Example.com", "vojta123@example.com"),
    ],
)
async def test_auth_login_email_case_insensitive(
    login: LoginUser,
    create_client: ClientFactory,
    registered_email: str,
    login_email: str,
) -> None:
    user = await login(username="vojta123", email=registered_email)
    client = create_client()

    response = await client.post(
        "/v1/auth/login", json={"email": login_email, "password": TEST_PASSWORD}
    )
    assert response.status_code == 200
    assert response.json()["id"] == str(user.id)
    assert client.cookies.get(ACCESS_COOKIE_NAME)


@mark.parametrize(
    "password, status_code, detail",
    [
        (TEST_PASSWORD, 403, "Account is inactive"),
        # without the right password nobody learns the account is inactive
        ("wrong-password-123", 401, "Invalid credentials"),
    ],
)
async def test_auth_login_inactive_user(
    login: LoginUser,
    create_client: ClientFactory,
    session: AsyncSession,
    password: str,
    status_code: int,
    detail: str,
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    await session.execute(
        update(User).where(User.id == user.id).values(is_active=False)
    )
    client = create_client()

    response = await client.post(
        "/v1/auth/login", json={"email": "vojta123@example.com", "password": password}
    )
    assert response.status_code == status_code
    assert response.json() == {"detail": detail}
    assert client.cookies.get(ACCESS_COOKIE_NAME) is None


async def test_auth_login_cookie_flags(
    login: LoginUser, create_client: ClientFactory
) -> None:
    await login(username="vojta123", email="vojta123@example.com")
    client = create_client()

    response = await client.post(
        "/v1/auth/login",
        json={"email": "vojta123@example.com", "password": TEST_PASSWORD},
    )
    assert response.status_code == 200

    cookie = SimpleCookie()
    for header in response.headers.get_list("set-cookie"):
        cookie.load(header)

    assert ACCESS_COOKIE_NAME in cookie
    access_cookie = cookie[ACCESS_COOKIE_NAME]
    assert access_cookie["samesite"] == "strict"
    assert access_cookie["secure"] is True
    assert access_cookie["httponly"] is True
    assert access_cookie["path"] == "/"
    assert access_cookie["domain"] == ""
    assert access_cookie["max-age"] == str(
        get_settings().JWT_ACCESS_TOKEN_LIFETIME * 60
    )


async def test_auth_login_refresh_cookie_flags(
    login: LoginUser, create_client: ClientFactory
) -> None:
    await login(username="vojta123", email="vojta123@example.com")
    client = create_client()

    response = await client.post(
        "/v1/auth/login",
        json={"email": "vojta123@example.com", "password": TEST_PASSWORD},
    )
    assert response.status_code == 200

    cookie = SimpleCookie()
    for header in response.headers.get_list("set-cookie"):
        cookie.load(header)

    assert REFRESH_COOKIE_NAME in cookie
    refresh_cookie = cookie[REFRESH_COOKIE_NAME]
    assert refresh_cookie["samesite"] == "strict"
    assert refresh_cookie["secure"] is True
    assert refresh_cookie["httponly"] is True
    assert refresh_cookie["path"] == "/v1/auth/refresh"
    assert refresh_cookie["domain"] == ""
    assert refresh_cookie["max-age"] == str(
        round(SESSION_ABSOLUTE_LIFETIME.total_seconds())
    )


async def test_auth_login_enumeration_unknown_email_wrong_password_same_response(
    create_client: ClientFactory, login: LoginUser, monkeypatch: MonkeyPatch
) -> None:
    await login(username="vojta123", email="vojta123@example.com")
    client = create_client()
    called_with = []

    async def spy(plain_password: str) -> None:
        called_with.append(plain_password)

    monkeypatch.setattr("app.services.auth.hash_password", spy)
    unknown_email = await client.post(
        "/v1/auth/login", json={"email": "abcde@example.com", "password": TEST_PASSWORD}
    )
    assert unknown_email.status_code == 401
    assert len(called_with) == 1
    assert called_with[0] == DUMMY_HASH_PASSWORD

    wrong_password = await client.post(
        "/v1/auth/login",
        json={"email": "vojta123@example.com", "password": "wrong-password"},
    )
    assert wrong_password.status_code == 401

    assert unknown_email.json() == wrong_password.json()


async def test_auth_login_rehashing(
    login: LoginUser, create_client: ClientFactory, session: AsyncSession
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    client = create_client()
    outdated_ph = PasswordHasher(time_cost=2, memory_cost=1024, parallelism=1)
    outdated_hash = outdated_ph.hash(password=TEST_PASSWORD)
    assert ph.check_needs_rehash(outdated_hash) is True
    await session.execute(
        update(User).where(User.id == user.id).values(hashed_password=outdated_hash)
    )
    attempt_login = await client.post(
        "/v1/auth/login",
        json={"email": "vojta123@example.com", "password": TEST_PASSWORD},
    )
    assert attempt_login.status_code == 200
    new_hash = await session.scalar(
        select(User.hashed_password).where(User.id == user.id)
    )
    assert new_hash is not None
    assert new_hash != outdated_hash
    assert ph.check_needs_rehash(new_hash) is False

    second_login = await client.post(
        "/v1/auth/login",
        json={"email": "vojta123@example.com", "password": TEST_PASSWORD},
    )
    assert second_login.status_code == 200


async def test_auth_login_response_shape_no_email_or_hash(
    login: LoginUser, create_client: ClientFactory
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    client = create_client()

    response = await client.post(
        "/v1/auth/login",
        json={"email": "vojta123@example.com", "password": TEST_PASSWORD},
    )
    assert response.status_code == 200
    data = response.json()
    assert data.keys() == {"id", "created_at", "username", "user_profile"}
    assert data["id"] == str(user.id)
    assert data["user_profile"].keys() == {
        "display_name",
        "bio",
        "accent_color",
        "pronouns",
    }


@mark.parametrize(
    "field, value, error_type",
    [
        # the max length bounds the Argon2 work an anonymous caller can trigger
        ("password", "a" * 129, "too_long"),
        ("email", "not-an-email", "value_error"),
    ],
)
async def test_auth_login_validation_422(
    create_client: ClientFactory, field: str, value: str, error_type: str
) -> None:
    client = create_client()
    payload = {"email": "vojta123@example.com", "password": TEST_PASSWORD}
    payload[field] = value

    response = await client.post("/v1/auth/login", json=payload)
    assert response.status_code == 422
    assert response.json()["detail"][0]["type"] == error_type
    assert response.json()["detail"][0]["loc"] == ["body", field]


async def test_auth_login_extra_field_rejected_422(
    create_client: ClientFactory,
) -> None:
    client = create_client()

    response = await client.post(
        "/v1/auth/login",
        json={
            "email": "vojta123@example.com",
            "password": TEST_PASSWORD,
            "is_active": True,
        },
    )
    assert response.status_code == 422
    assert response.json()["detail"][0]["type"] == "extra_forbidden"
    assert response.json()["detail"][0]["loc"] == ["body", "is_active"]
