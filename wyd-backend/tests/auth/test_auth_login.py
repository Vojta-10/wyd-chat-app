import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from http.cookies import SimpleCookie
from ipaddress import IPv4Address, IPv6Address, ip_address
from secrets import token_urlsafe

from argon2 import PasswordHasher
from httpx import Request
from pytest import MonkeyPatch, mark
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.constants import (
    ACCESS_COOKIE_NAME,
    DUMMY_HASH_PASSWORD,
    REFRESH_COOKIE_NAME,
    SESSION_ABSOLUTE_LIFETIME,
)
from app.core.security import ph
from app.models.session import TokenSession
from app.models.user import User
from tests.helpers import (
    JSON_HEADERS,
    LONE_SURROGATE,
    TEST_PASSWORD,
    ClientFactory,
    HIBPClientFactory,
    LoginUser,
    recording_handler,
)


async def test_auth_login_happy_path(login: LoginUser) -> None:
    user = await login(
        username="ahojda123", password="secret123123", email="vojta@example.com"
    )
    assert user.username == "ahojda123"
    assert user.client.cookies.get(ACCESS_COOKIE_NAME)


@mark.parametrize(
    "stored_email, login_email",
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
    session: AsyncSession,
    stored_email: str,
    login_email: str,
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    # Register lowercases the email, but older accounts can be stored with capitals.
    await session.execute(
        update(User).where(User.id == user.id).values(email=stored_email)
    )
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
    assert refresh_cookie["path"] == "/v1/auth"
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


async def test_auth_login_revokes_previous_refresh_tokens_session(
    login: LoginUser, create_client: ClientFactory, session: AsyncSession
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    current_token_hash = user.client.cookies.get(name=REFRESH_COOKIE_NAME)
    assert current_token_hash is not None

    other_device = create_client()
    other_device.cookies.set(
        REFRESH_COOKIE_NAME, value=current_token_hash, path="/v1/auth"
    )
    assert (await other_device.post("/v1/auth/refresh")).status_code == 204

    response = await user.client.post(
        "/v1/auth/login",
        json={"email": "vojta123@example.com", "password": TEST_PASSWORD},
    )
    assert response.status_code == 200

    assert (await other_device.post("/v1/auth/refresh")).status_code == 401


@mark.parametrize(
    "refresh_cookie",
    [None, "garbage", "unknown"],
    ids=["missing", "garbage", "unknown"],
)
async def test_auth_login_without_usable_refresh_cookie_revokes_nothing(
    login: LoginUser,
    create_client: ClientFactory,
    session: AsyncSession,
    refresh_cookie: str | None,
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    # now() is frozen in the test's transaction, so created_at can't order them.
    first_session_id = (
        await session.scalars(
            select(TokenSession.family_id).where(TokenSession.user_id == user.id)
        )
    ).one()
    client = create_client()
    if refresh_cookie == "garbage":
        client.cookies.set(REFRESH_COOKIE_NAME, value="garbage", path="/v1/auth")
    elif refresh_cookie == "unknown":
        client.cookies.set(
            REFRESH_COOKIE_NAME, value=token_urlsafe(32), path="/v1/auth"
        )

    response = await client.post(
        "/v1/auth/login",
        json={"email": "vojta123@example.com", "password": TEST_PASSWORD},
    )
    assert response.status_code == 200

    revoked_at = (
        await session.execute(
            select(TokenSession.revoked_at).where(
                TokenSession.family_id == first_session_id
            )
        )
    ).scalar_one()
    assert revoked_at is None
    assert (await user.client.get("/v1/users/me")).status_code == 200


async def test_auth_login_wrong_password_keeps_previous_session(
    login: LoginUser, session: AsyncSession
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")

    # the jar still holds the live refresh cookie of the current session
    response = await user.client.post(
        "/v1/auth/login",
        json={"email": "vojta123@example.com", "password": "wrong-password-123"},
    )
    assert response.status_code == 401

    revoked_at = (
        await session.execute(
            select(TokenSession.revoked_at).where(TokenSession.user_id == user.id)
        )
    ).scalar_one()
    assert revoked_at is None
    assert (await user.client.get("/v1/users/me")).status_code == 200


async def test_auth_login_other_users_refresh_cookie_not_revoked(
    login: LoginUser, create_client: ClientFactory, session: AsyncSession
) -> None:
    owner = await login(username="vojta123", email="vojta123@example.com")
    owner_refresh = owner.client.cookies.get(name=REFRESH_COOKIE_NAME)
    assert owner_refresh is not None
    register = await create_client().post(
        "/v1/auth/register",
        json={
            "username": "vojta321",
            "email": "vojta321@example.com",
            "password": TEST_PASSWORD,
        },
    )
    assert register.status_code == 201

    # someone else logs in on a browser that still holds the owner's cookie
    shared_browser = create_client()
    shared_browser.cookies.set(
        REFRESH_COOKIE_NAME, value=owner_refresh, path="/v1/auth"
    )
    response = await shared_browser.post(
        "/v1/auth/login",
        json={"email": "vojta321@example.com", "password": TEST_PASSWORD},
    )
    assert response.status_code == 200

    revoked_at = (
        await session.execute(
            select(TokenSession.revoked_at).where(TokenSession.user_id == owner.id)
        )
    ).scalar_one()
    assert revoked_at is None
    assert (await owner.client.get("/v1/users/me")).status_code == 200


async def test_auth_login_already_revoked_previous_session_keeps_revoked_at(
    login: LoginUser, session: AsyncSession
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    first_revoked_at = datetime.now(UTC) - timedelta(days=1)
    first_session_id = (
        await session.execute(
            update(TokenSession)
            .where(TokenSession.user_id == user.id)
            .values(revoked_at=first_revoked_at)
            .returning(TokenSession.family_id)
        )
    ).scalar_one()

    response = await user.client.post(
        "/v1/auth/login",
        json={"email": "vojta123@example.com", "password": TEST_PASSWORD},
    )
    assert response.status_code == 200

    revoked_at = (
        await session.execute(
            select(TokenSession.revoked_at).where(
                TokenSession.family_id == first_session_id
            )
        )
    ).scalar_one()
    assert revoked_at == first_revoked_at


# The IP is display-only: an invalid one is stored as NULL, not rejected.
@mark.parametrize(
    "client_host, expected_ip",
    [
        ("not-an-ip", None),
        ("unknown", None),
        ("", None),
        # a network, not an address: INET would accept and store it as one
        ("1.2.3.4/24", None),
        # ipaddress accepts an IPv6 zone id, INET rejects it
        ("fe80::1%eth0", None),
        ("203.0.113.7", ip_address("203.0.113.7")),
        ("2001:db8::1", ip_address("2001:db8::1")),
        ("::ffff:203.0.113.7", ip_address("::ffff:203.0.113.7")),
    ],
    ids=[
        "garbage",
        "unknown",
        "empty",
        "cidr",
        "ipv6-zone-id",
        "ipv4",
        "ipv6",
        "ipv4-mapped-ipv6",
    ],
)
async def test_auth_login_ip(
    create_client: ClientFactory,
    override_settings: Callable[..., Settings],
    session: AsyncSession,
    client_host: str,
    expected_ip: IPv4Address | IPv6Address | None,
) -> None:
    override_settings(ENVIRONMENT="dev")
    client = create_client(client_host=client_host)
    register = await client.post(
        "/v1/auth/register",
        json={
            "username": "vojta123",
            "email": "vojta123@example.com",
            "password": TEST_PASSWORD,
        },
    )
    assert register.status_code == 201

    login = await client.post(
        "/v1/auth/login",
        json={"email": "vojta123@example.com", "password": TEST_PASSWORD},
    )
    assert login.status_code == 200
    token_session_ip = (
        await session.scalars(
            select(TokenSession.ip).where(TokenSession.user_id == login.json()["id"])
        )
    ).one()
    assert token_session_ip == expected_ip


# Argon2 can't encode it, which once gave a 500 only for registered emails.
async def test_auth_login_lone_surrogate_same_response_for_unknown_email(
    login: LoginUser, create_client: ClientFactory
) -> None:
    await login(username="vojta123", email="vojta123@example.com")
    client = create_client()
    password = f"{TEST_PASSWORD}{LONE_SURROGATE}"

    registered = await client.post(
        "/v1/auth/login",
        content=json.dumps({"email": "vojta123@example.com", "password": password}),
        headers=JSON_HEADERS,
    )
    unknown = await client.post(
        "/v1/auth/login",
        content=json.dumps({"email": "nobody@example.com", "password": password}),
        headers=JSON_HEADERS,
    )
    assert registered.status_code == 422
    assert unknown.status_code == 422
    assert registered.json() == unknown.json()


# The login fixture registers first: that register is the one recorded request.
async def test_auth_login_makes_no_hibp_request(
    login: LoginUser, hibp_client: HIBPClientFactory
) -> None:
    requests: list[Request] = []
    hibp_client(handler=recording_handler(requests))

    user = await login(username="vojta123", email="vojta123@example.com")
    again = await user.client.post(
        "/v1/auth/login",
        json={"email": "vojta123@example.com", "password": TEST_PASSWORD},
    )

    assert again.status_code == 200
    assert len(requests) == 1
