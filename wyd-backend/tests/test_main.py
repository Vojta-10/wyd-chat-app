import json
from typing import Any

from pytest import MonkeyPatch, mark, raises
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from tests.helpers import (
    JSON_HEADERS,
    LONE_SURROGATE,
    TEST_PASSWORD,
    ClientFactory,
    LoginUser,
    PostFactory,
)


async def test_root(create_client: ClientFactory) -> None:
    client = create_client()

    response = await client.get("/")
    assert response.status_code == 200
    assert response.json() == {"message": "Hello World!"}


async def test_health_db_ok(create_client: ClientFactory) -> None:
    client = create_client()

    response = await client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"message": "DB connection OK"}


async def test_health_db_down_propagates_as_500(
    create_client: ClientFactory, monkeypatch: MonkeyPatch
) -> None:
    client = create_client()

    async def raise_db_error(*args: object, **kwargs: object) -> None:
        raise DBAPIError("SELECT 1", {}, Exception("Database failed"))

    monkeypatch.setattr(AsyncSession, "execute", raise_db_error)

    with raises(DBAPIError):
        await client.get("/health")


# The default 422 handler echoed each error's raw `input`. Starlette can't
# encode a lone surrogate as UTF-8, so any 422 that contained one became a 500.
@mark.parametrize(
    "method, url, payload",
    [
        (
            "POST",
            "/v1/auth/register",
            {
                "username": "vojta999",
                "email": "vojta999@example.com",
                "password": f"{TEST_PASSWORD}{LONE_SURROGATE}",
            },
        ),
        (
            "POST",
            "/v1/auth/register",
            {
                "username": f"vojta{LONE_SURROGATE}",
                "email": "vojta999@example.com",
                "password": TEST_PASSWORD,
            },
        ),
        (
            "POST",
            "/v1/auth/login",
            {"email": f"vojta{LONE_SURROGATE}@example.com", "password": TEST_PASSWORD},
        ),
        ("POST", "/v1/posts/", {"description": f"hello{LONE_SURROGATE}"}),
        ("PATCH", "/v1/posts/{post_id}", {"description": f"hello{LONE_SURROGATE}"}),
        ("PATCH", "/v1/users/me", {"username": f"vojta{LONE_SURROGATE}"}),
        ("PATCH", "/v1/users/me/profile", {"display_name": f"Vojta{LONE_SURROGATE}"}),
        ("PATCH", "/v1/users/me/profile", {"bio": f"hello{LONE_SURROGATE}"}),
        ("PATCH", "/v1/users/me/profile", {"pronouns": f"he{LONE_SURROGATE}"}),
        ("PATCH", "/v1/users/me/profile", {"accent_color": f"#ABCDE{LONE_SURROGATE}"}),
    ],
    ids=[
        "register-password",
        "register-username",
        "login-email",
        "post-create",
        "post-patch",
        "me-username",
        "profile-display-name",
        "profile-bio",
        "profile-pronouns",
        "profile-accent-color",
    ],
)
async def test_lone_surrogate_in_body_is_422(
    login: LoginUser,
    create_post: PostFactory,
    method: str,
    url: str,
    payload: dict[str, Any],
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    post = await create_post(user)

    response = await user.client.request(
        method,
        url.format(post_id=post.id),
        content=json.dumps(payload),
        headers=JSON_HEADERS,
    )
    assert response.status_code == 422


# The default 422 handler sent a rejected password back in plain text.
@mark.parametrize(
    "url, payload",
    [
        (
            "/v1/auth/register",
            {
                "username": "vojta123",
                "email": "vojta123@example.com",
                "password": "tooshort-pw",
            },
        ),
        (
            "/v1/auth/login",
            {"email": "vojta123@example.com", "password": "too-long-pw-" * 11},
        ),
    ],
    ids=["register-too-short", "login-too-long"],
)
async def test_422_does_not_echo_the_password(
    create_client: ClientFactory, url: str, payload: dict[str, str]
) -> None:
    client = create_client()

    response = await client.post(url, json=payload)
    assert response.status_code == 422
    assert payload["password"] not in response.text
