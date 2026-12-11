from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from httpx import AsyncClient
from jwt import decode
from pytest import mark, param
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.constants import (
    ACCESS_COOKIE_NAME,
    ACCESS_TOKEN_AUDIENCE,
    ISSUER,
    REFRESH_COOKIE_NAME,
)
from app.core.security import JWT_ENCODING_ALGORITHM, hash_refresh_token
from app.models.refresh_token import RefreshToken
from app.models.user import User
from tests.helpers import (
    TEST_PASSWORD,
    ClientFactory,
    LoginUser,
    UserResponse,
    create_access_token_test_tool,
    create_token_session,
)


async def test_auth_jwt_happy_path(
    create_client: ClientFactory, login: LoginUser, session: AsyncSession
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    client = create_client()

    sid = await create_token_session(session, user.id)
    forged_token = create_access_token_test_tool(
        user_id=str(user.id),
        sid=sid,
    )

    client.cookies.set(ACCESS_COOKIE_NAME, forged_token)
    response = await client.get("/v1/users/me")
    assert response.status_code == 200
    assert response.json()["username"] == user.username


async def test_auth_jwt_bad_signature(
    login: LoginUser, create_client: ClientFactory, session: AsyncSession
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    client = create_client()

    sid = await create_token_session(session, user.id)
    forged_token = create_access_token_test_tool(
        user_id=str(user.id),
        sid=sid,
        jwt_secret="random-wrong-signature123321123321",
    )
    client.cookies.set(ACCESS_COOKIE_NAME, value=forged_token)
    response = await client.get("/v1/users/me")
    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid token"


async def test_auth_jwt_expired(
    login: LoginUser, create_client: ClientFactory, session: AsyncSession
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    client = create_client()

    sid = await create_token_session(session, user.id)
    forged_token = create_access_token_test_tool(
        user_id=str(user.id),
        sid=sid,
        exp=datetime.now(UTC) - timedelta(minutes=10),
    )
    client.cookies.set(ACCESS_COOKIE_NAME, value=forged_token)
    response = await client.get("/v1/users/me")
    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid token"


async def test_auth_jwt_alg_none(
    login: LoginUser, create_client: ClientFactory, session: AsyncSession
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    client = create_client()

    sid = await create_token_session(session, user.id)
    forged_token = create_access_token_test_tool(
        user_id=str(user.id),
        sid=sid,
        jwt_encoding_algorithm="none",
    )
    client.cookies.set(ACCESS_COOKIE_NAME, value=forged_token)
    response = await client.get("/v1/users/me")
    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid token"


# Each row turns a real, existing user id and an active session id into a token
# with exactly one defect, so the defect is the only possible reason for a
# rejection.
type TokenFactory = Callable[[str, str], str]


def _forge(**overrides: Any) -> TokenFactory:
    def _make(user_id: str, sid: str) -> str:
        return create_access_token_test_tool(
            **{"user_id": user_id, "sid": sid, **overrides}
        )

    return _make


TOKEN_DEFECTS = [
    param(lambda _, __: "not-a-jwt", id="garbage"),
    param(_forge(jwt_secret="random-wrong-signature123321123321"), id="bad-signature"),
    # a lambda, so now() runs per test, not once at import
    param(
        lambda user_id, sid: create_access_token_test_tool(
            user_id=user_id,
            sid=sid,
            iat=datetime.now(UTC) - timedelta(minutes=20),
            exp=datetime.now(UTC) - timedelta(minutes=10),
        ),
        id="expired",
    ),
    param(_forge(jwt_encoding_algorithm="none"), id="alg-none"),
    # PyJWT warns that our 43-byte secret is short for SHA512; irrelevant here,
    # the server must reject HS512 whatever the key
    param(
        _forge(jwt_encoding_algorithm="HS512"),
        id="alg-hs512",
        marks=mark.filterwarnings("ignore::jwt.warnings.InsecureKeyLengthWarning"),
    ),
    param(_forge(iss="evil api"), id="wrong-iss"),
    param(_forge(aud="refresh_token"), id="wrong-aud"),
    *[
        param(_forge(claims_to_delete=[claim]), id=f"missing-{claim}")
        for claim in ("exp", "iat", "iss", "aud", "sub", "jti", "sid")
    ],
    param(
        lambda _, sid: create_access_token_test_tool(user_id="not-a-uuid", sid=sid),
        id="sub-not-uuid",
    ),
    param(
        lambda user_id, _: create_access_token_test_tool(
            user_id=user_id, sid="not-a-uuid"
        ),
        id="sid-not-uuid",
    ),
]


@mark.parametrize("make_token", TOKEN_DEFECTS)
async def test_auth_jwt_defective_token_401(
    login: LoginUser,
    create_client: ClientFactory,
    session: AsyncSession,
    make_token: TokenFactory,
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    sid = await create_token_session(session, user.id)
    client = create_client()
    client.cookies.set(ACCESS_COOKIE_NAME, make_token(str(user.id), sid))

    response = await client.get("/v1/users/me")
    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid token"}


async def test_auth_jwt_deleted_user_401(
    login: LoginUser, create_client: ClientFactory, session: AsyncSession
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    client = create_client()
    sid = await create_token_session(session, user.id)
    client.cookies.set(
        ACCESS_COOKIE_NAME, create_access_token_test_tool(user_id=str(user.id), sid=sid)
    )
    await session.execute(delete(User).where(User.id == user.id))

    response = await client.get("/v1/users/me")
    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid token"}


async def test_auth_jwt_inactive_user_403(
    login: LoginUser, create_client: ClientFactory, session: AsyncSession
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    client = create_client()
    sid = await create_token_session(session, user.id)
    client.cookies.set(
        ACCESS_COOKIE_NAME, create_access_token_test_tool(user_id=str(user.id), sid=sid)
    )
    await session.execute(
        update(User).where(User.id == user.id).values(is_active=False)
    )

    response = await client.get("/v1/users/me")
    assert response.status_code == 403
    assert response.json() == {"detail": "Account is inactive"}


async def test_auth_jwt_sid_belongs_to_different_user(
    login: LoginUser, session: AsyncSession
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    attacker = await login(username="vojta321", email="vojta321@example.com")
    attacker_hash = attacker.client.cookies.get(name=REFRESH_COOKIE_NAME)
    assert attacker_hash is not None
    attacker_session_id = (
        await session.scalars(
            select(RefreshToken.session_id).where(
                RefreshToken.token_hash == hash_refresh_token(attacker_hash)
            )
        )
    ).one()
    user.client.cookies.set(
        name=ACCESS_COOKIE_NAME,
        value=create_access_token_test_tool(
            user_id=str(user.id), sid=str(attacker_session_id)
        ),
    )

    response = await user.client.get("/v1/users/me")
    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid token"}


async def _feed_setup(login: LoginUser) -> UserResponse:
    """A viewer, plus a post only logged-in users may see.

    If a bad token were accepted, the viewer would see that post; an anonymous
    request doesn't. So comparing with the anonymous feed catches it.
    """
    viewer = await login(username="viewer1", email="viewer1@example.com")
    author = await login(username="author1", email="author1@example.com")
    restricted = await author.client.patch(
        "/v1/users/me/profile", json={"visibility": "logged-in"}
    )
    assert restricted.status_code == 200
    created = await author.client.post("/v1/posts/", json={"description": "hi"})
    assert created.status_code == 201

    logged_in_feed = await viewer.client.get("/v1/posts/")
    assert [p["id"] for p in logged_in_feed.json()["posts"]] == [created.json()["id"]]
    return viewer


async def _anonymous_feed(client: AsyncClient) -> Any:
    response = await client.get("/v1/posts/")
    assert response.status_code == 200
    return response.json()


@mark.parametrize("make_token", TOKEN_DEFECTS)
async def test_auth_optional_defective_token_is_anonymous(
    login: LoginUser,
    create_client: ClientFactory,
    session: AsyncSession,
    make_token: TokenFactory,
) -> None:
    viewer = await _feed_setup(login)
    sid = await create_token_session(session, viewer.id)
    client = create_client()
    client.cookies.set(ACCESS_COOKIE_NAME, make_token(str(viewer.id), sid))

    response = await client.get("/v1/posts/")
    assert response.status_code == 200
    assert response.json() == await _anonymous_feed(create_client())
    assert response.json()["posts"] == []


@mark.parametrize("viewer_state", ["deleted", "inactive"])
async def test_auth_optional_valid_token_unusable_user_is_anonymous(
    login: LoginUser,
    create_client: ClientFactory,
    session: AsyncSession,
    viewer_state: str,
) -> None:
    viewer = await _feed_setup(login)
    client = create_client()
    sid = await create_token_session(session, viewer.id)
    client.cookies.set(
        ACCESS_COOKIE_NAME,
        create_access_token_test_tool(user_id=str(viewer.id), sid=sid),
    )
    if viewer_state == "deleted":
        await session.execute(delete(User).where(User.id == viewer.id))
    else:
        await session.execute(
            update(User).where(User.id == viewer.id).values(is_active=False)
        )

    response = await client.get("/v1/posts/")
    assert response.status_code == 200
    assert response.json() == await _anonymous_feed(create_client())
    assert response.json()["posts"] == []


@mark.parametrize(
    "method, path, body",
    [
        ("PATCH", "/v1/users/me", {"username": "renamed123"}),
        ("PATCH", "/v1/users/me/profile", {"bio": "changed"}),
        ("PUT", "/v1/users/target123/block", None),
        ("DELETE", "/v1/users/target123/block", None),
    ],
)
async def test_auth_jwt_inactive_user_403_on_write_routes(
    login: LoginUser,
    create_client: ClientFactory,
    session: AsyncSession,
    method: str,
    path: str,
    body: dict[str, str] | None,
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    await login(username="target123", email="target123@example.com")
    client = create_client()
    sid = await create_token_session(session, user.id)
    client.cookies.set(
        ACCESS_COOKIE_NAME, create_access_token_test_tool(user_id=str(user.id), sid=sid)
    )
    await session.execute(
        update(User).where(User.id == user.id).values(is_active=False)
    )

    response = await client.request(method, path, json=body)
    assert response.status_code == 403
    assert response.json() == {"detail": "Account is inactive"}


async def test_auth_jwt_lifetime_jti_uniqueness(
    login: LoginUser, create_client: ClientFactory
) -> None:

    def _forge(jwt_token: str) -> dict[str, Any]:
        return decode(
            jwt=jwt_token,
            key=settings.JWT_SECRET.get_secret_value(),
            options={
                "require": ["exp", "iss", "sub", "iat", "jti", "sid"],
            },
            issuer=ISSUER,
            audience=ACCESS_TOKEN_AUDIENCE,
            algorithms=[JWT_ENCODING_ALGORITHM],
        )

    user = await login(username="vojta123", email="vojta123@example.com")
    client = create_client()
    token = user.client.cookies.get(ACCESS_COOKIE_NAME)
    assert token is not None
    settings = get_settings()
    body = _forge(token)
    assert (body["exp"] - body["iat"]) == settings.JWT_ACCESS_TOKEN_LIFETIME * 60
    assert body["sub"] == str(user.id)

    response = await client.post(
        "/v1/auth/login",
        json={"email": "vojta123@example.com", "password": TEST_PASSWORD},
    )
    assert response.status_code == 200
    token2 = response.cookies.get(ACCESS_COOKIE_NAME)
    assert token2 is not None
    body2 = _forge(token2)
    assert body["jti"] != body2["jti"]
