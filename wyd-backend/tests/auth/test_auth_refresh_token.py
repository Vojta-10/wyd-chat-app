from datetime import UTC, datetime, timedelta
from http.cookies import SimpleCookie
from secrets import token_urlsafe

from pytest import mark
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.constants import (
    ACCESS_COOKIE_NAME,
    REFRESH_COOKIE_NAME,
)
from app.core.security import hash_refresh_token
from app.models.refresh_token import RefreshToken
from app.models.session import TokenSession
from app.models.user import User
from tests.helpers import ClientFactory, LoginUser


async def test_auth_refresh_token_reuse_revokes_session(
    session: AsyncSession, login: LoginUser, create_client: ClientFactory
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    reuse_token = user.client.cookies.get(name=REFRESH_COOKIE_NAME)
    client = create_client()
    assert reuse_token is not None
    refresh = await user.client.post("/v1/auth/refresh")
    assert refresh.status_code == 204
    await session.execute(
        update(RefreshToken)
        .where(RefreshToken.token_hash == hash_refresh_token(reuse_token))
        .values(replaced_at=(datetime.now(UTC) - timedelta(days=1)))
    )
    client.cookies.set(
        name=REFRESH_COOKIE_NAME, value=reuse_token, path="/v1/auth/refresh"
    )
    reuse_refresh = await client.post("/v1/auth/refresh")
    assert reuse_refresh.status_code == 401

    revoked = (
        await session.execute(
            select(TokenSession.revoked_at).where(TokenSession.user_id == user.id)
        )
    ).scalar_one()
    assert revoked is not None

    me = await user.client.get("/v1/users/me")
    assert me.status_code == 401


async def test_auth_refresh_token_cookie_attributes(
    session: AsyncSession, login: LoginUser
) -> None:

    user = await login(username="vojta123", email="vojta123@example.com")
    expiry = (
        await session.execute(
            update(TokenSession)
            .where(TokenSession.user_id == user.id)
            .values(absolute_expiry=(datetime.now(UTC) + timedelta(days=7)))
            .returning(TokenSession.absolute_expiry)
        )
    ).scalar_one()
    response = await user.client.post("/v1/auth/refresh")
    assert response.status_code == 204
    cookies = SimpleCookie()
    for header in response.headers.get_list("set-cookie"):
        cookies.load(header)
    assert REFRESH_COOKIE_NAME in cookies
    refresh_cookie = cookies[REFRESH_COOKIE_NAME]

    assert refresh_cookie["httponly"] is True
    assert refresh_cookie["secure"] is True
    assert refresh_cookie["samesite"] == "strict"
    assert refresh_cookie["path"] == "/v1/auth/refresh"
    assert refresh_cookie["max-age"] == str(
        round((expiry - datetime.now(UTC)).total_seconds())
    )


async def test_auth_refresh_token_reuse_inside_grace_window_keeps_session(
    session: AsyncSession, login: LoginUser, create_client: ClientFactory
) -> None:
    # Same arrangement as the reuse test, minus the backdating: replaced_at is
    # "just now", so this is two tabs racing, not a stolen token.
    user = await login(username="vojta123", email="vojta123@example.com")
    old_token = user.client.cookies.get(name=REFRESH_COOKIE_NAME)
    assert old_token is not None
    refresh = await user.client.post("/v1/auth/refresh")
    assert refresh.status_code == 204

    other_tab = create_client()
    other_tab.cookies.set(
        name=REFRESH_COOKIE_NAME, value=old_token, path="/v1/auth/refresh"
    )
    late_refresh = await other_tab.post("/v1/auth/refresh")
    assert late_refresh.status_code == 401
    assert "set-cookie" not in late_refresh.headers

    revoked = (
        await session.execute(
            select(TokenSession.revoked_at).where(TokenSession.user_id == user.id)
        )
    ).scalar_one()
    assert revoked is None

    me = await user.client.get("/v1/users/me")
    assert me.status_code == 200


async def test_auth_refresh_token_access_cookie_attributes(login: LoginUser) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    response = await user.client.post("/v1/auth/refresh")
    assert response.status_code == 204
    cookies = SimpleCookie()
    for header in response.headers.get_list("set-cookie"):
        cookies.load(header)
    assert ACCESS_COOKIE_NAME in cookies
    access_cookie = cookies[ACCESS_COOKIE_NAME]

    assert access_cookie["httponly"] is True
    assert access_cookie["secure"] is True
    assert access_cookie["samesite"] == "strict"
    assert access_cookie["path"] == "/"
    assert access_cookie["max-age"] == str(
        get_settings().JWT_ACCESS_TOKEN_LIFETIME * 60
    )


async def test_auth_refresh_token_missing_cookie_401(
    create_client: ClientFactory,
) -> None:
    response = await create_client().post("/v1/auth/refresh")
    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid token"}
    assert "set-cookie" not in response.headers


async def test_auth_refresh_token_unknown_token_401(
    login: LoginUser, create_client: ClientFactory
) -> None:
    # A logged-in user exists, so "no rows at all" can't be why it fails.
    await login(username="vojta123", email="vojta123@example.com")
    client = create_client()
    client.cookies.set(
        name=REFRESH_COOKIE_NAME, value=token_urlsafe(32), path="/v1/auth/refresh"
    )

    response = await client.post("/v1/auth/refresh")
    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid token"}
    assert "set-cookie" not in response.headers


# Each row kills an otherwise valid session through exactly one column. Offsets,
# not datetimes, so now() runs per test and not once at import.
@mark.parametrize(
    "column, offset",
    [
        ("revoked_at", timedelta(minutes=-1)),
        ("absolute_expiry", timedelta(minutes=-1)),
        ("slide_timeout_deadline", timedelta(minutes=-1)),
    ],
    ids=["revoked", "absolute-expired", "idle-expired"],
)
async def test_auth_refresh_token_dead_session_401(
    session: AsyncSession, login: LoginUser, column: str, offset: timedelta
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    await session.execute(
        update(TokenSession)
        .where(TokenSession.user_id == user.id)
        .values({column: datetime.now(UTC) + offset})
    )

    response = await user.client.post("/v1/auth/refresh")
    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid token"}
    assert "set-cookie" not in response.headers


async def test_auth_refresh_token_inactive_user_403(
    session: AsyncSession, login: LoginUser
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    await session.execute(
        update(User).where(User.id == user.id).values(is_active=False)
    )

    response = await user.client.post("/v1/auth/refresh")
    assert response.status_code == 403
    assert response.json() == {"detail": "Account is inactive"}
    assert "set-cookie" not in response.headers
