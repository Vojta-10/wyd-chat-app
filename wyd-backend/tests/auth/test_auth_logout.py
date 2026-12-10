from datetime import UTC, datetime, timedelta
from http.cookies import SimpleCookie
from secrets import token_urlsafe

from pytest import mark
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import (
    ACCESS_COOKIE_NAME,
    REFRESH_COOKIE_NAME,
)
from app.models.session import TokenSession
from tests.helpers import TEST_PASSWORD, ClientFactory, LoginUser, create_token_session


async def test_auth_logout_happy_path(login: LoginUser) -> None:
    user = await login(username="ahojda123", email="vojta@example.com")
    client = user.client
    logout = await client.post("/v1/auth/logout")
    assert logout.status_code == 200
    me = await client.get("/v1/users/me")
    assert me.status_code == 401


async def test_auth_logout_cookie_cleared_with_same_flags(login: LoginUser) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")

    response = await user.client.post("/v1/auth/logout")
    assert response.status_code == 200

    cookie = SimpleCookie()
    for header in response.headers.get_list("set-cookie"):
        cookie.load(header)

    assert ACCESS_COOKIE_NAME in cookie
    access_cookie = cookie[ACCESS_COOKIE_NAME]
    assert access_cookie.value == ""
    assert access_cookie["max-age"] == "0"
    # a browser only replaces the cookie if the deleting Set-Cookie is itself a
    # valid __Host- cookie (Secure, Path=/, no Domain); otherwise it is ignored
    # and the old token stays
    assert access_cookie["secure"] is True
    assert access_cookie["httponly"] is True
    assert access_cookie["samesite"] == "strict"
    assert access_cookie["path"] == "/"
    assert access_cookie["domain"] == ""


async def test_auth_logout_replay_cookies(
    login: LoginUser, create_client: ClientFactory
) -> None:
    user = await login(username="vojta123", email="vojta123@email.com")
    client = create_client()
    refresh_token = user.client.cookies.get(name=REFRESH_COOKIE_NAME)
    access_token = user.client.cookies.get(name=ACCESS_COOKIE_NAME)
    assert refresh_token is not None and access_token is not None
    logout = await user.client.post("/v1/auth/logout")
    assert logout.status_code == 200

    client.cookies.set(name=ACCESS_COOKIE_NAME, value=access_token)

    me = await client.get("/v1/users/me")
    assert me.status_code == 401

    client.cookies.set(name=REFRESH_COOKIE_NAME, value=refresh_token)

    refresh = await client.post("/v1/auth/refresh")
    assert refresh.status_code == 401


async def test_auth_logout_refresh_cookie_cleared_with_same_flags(
    login: LoginUser,
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")

    response = await user.client.post("/v1/auth/logout")
    assert response.status_code == 200

    cookie = SimpleCookie()
    for header in response.headers.get_list("set-cookie"):
        cookie.load(header)

    assert REFRESH_COOKIE_NAME in cookie
    refresh_cookie = cookie[REFRESH_COOKIE_NAME]
    assert refresh_cookie.value == ""
    assert refresh_cookie["max-age"] == "0"
    # same rule as above: the deleting Set-Cookie must match the original's
    # Path, or the browser keeps the old refresh token
    assert refresh_cookie["secure"] is True
    assert refresh_cookie["httponly"] is True
    assert refresh_cookie["samesite"] == "strict"
    assert refresh_cookie["path"] == "/v1/auth"
    assert refresh_cookie["domain"] == ""


@mark.parametrize("refresh_cookie", [None, "unknown"], ids=["missing", "unknown"])
async def test_auth_logout_without_valid_refresh_cookie_still_clears_cookies(
    login: LoginUser,
    create_client: ClientFactory,
    session: AsyncSession,
    refresh_cookie: str | None,
) -> None:
    # Someone else's live session exists, so "nothing was revoked" means
    # something: a logout that revoked the wrong row would show up here.
    bystander = await login(username="vojta123", email="vojta123@example.com")
    client = create_client()
    if refresh_cookie == "unknown":
        client.cookies.set(name=REFRESH_COOKIE_NAME, value=token_urlsafe(32))

    response = await client.post("/v1/auth/logout")
    assert response.status_code == 200
    assert response.json() == {"detail": "Successfully logged out"}

    cookie = SimpleCookie()
    for header in response.headers.get_list("set-cookie"):
        cookie.load(header)
    assert cookie[ACCESS_COOKIE_NAME]["max-age"] == "0"
    assert cookie[REFRESH_COOKIE_NAME]["max-age"] == "0"

    revoked = (
        await session.execute(
            select(TokenSession.revoked_at).where(TokenSession.user_id == bystander.id)
        )
    ).scalar_one()
    assert revoked is None


async def test_auth_logout_all_devices_other_users_sessions_unchanged_only_unrevoked_sessions(  # noqa: E501
    login: LoginUser, session: AsyncSession
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    user2 = await login(username="vojta321", email="vojta321@example.com")
    response = await user.client.post("/v1/auth/logout")
    assert response.status_code == 200
    time = datetime.now(UTC) - timedelta(days=1)
    token_session = (
        await session.execute(
            update(TokenSession)
            .where(TokenSession.user_id == user.id)
            .values(revoked_at=time)
            .returning(TokenSession)
        )
    ).scalar_one()
    assert token_session.revoked_at == time
    first_session_id = token_session.family_id
    await create_token_session(session, user.id)

    login2 = await user.client.post(
        "/v1/auth/login",
        json={"email": "vojta123@example.com", "password": TEST_PASSWORD},
    )
    assert login2.status_code == 200

    me = await user.client.get("/v1/users/me")
    assert me.status_code == 200
    logout = await user.client.post("/v1/auth/logout/all")
    assert logout.status_code == 200

    revoked_at = (
        await session.execute(
            select(TokenSession.revoked_at).where(
                TokenSession.family_id == first_session_id
            )
        )
    ).scalar_one()
    assert revoked_at == time

    sessions_revoked = (
        await session.scalars(
            select(TokenSession.revoked_at).where(TokenSession.user_id == user.id)
        )
    ).all()
    assert len(sessions_revoked) == 3
    for revoked in sessions_revoked:
        assert revoked is not None

    bystander = await user2.client.get("/v1/users/me")
    assert bystander.status_code == 200


async def test_auth_logout_all_not_logged_in(create_client: ClientFactory) -> None:
    client = create_client()

    response = await client.post("/v1/auth/logout/all")
    assert response.status_code == 401


@mark.parametrize(
    ("cookie_name", "path"),
    [(ACCESS_COOKIE_NAME, "/"), (REFRESH_COOKIE_NAME, "/v1/auth")],
    ids=["access", "refresh"],
)
async def test_auth_logout_all_cookies_cleared_with_same_flags(
    login: LoginUser, cookie_name: str, path: str
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")

    response = await user.client.post("/v1/auth/logout/all")
    assert response.status_code == 200

    cookie = SimpleCookie()
    for header in response.headers.get_list("set-cookie"):
        cookie.load(header)

    assert cookie_name in cookie
    cleared = cookie[cookie_name]
    assert cleared.value == ""
    assert cleared["max-age"] == "0"
    # the deleting Set-Cookie must match the original's flags and Path, or the
    # browser ignores it and keeps the old token (see the logout tests above)
    assert cleared["secure"] is True
    assert cleared["httponly"] is True
    assert cleared["samesite"] == "strict"
    assert cleared["path"] == path
    assert cleared["domain"] == ""
