from datetime import UTC, datetime, timedelta

from app.core.constants import ACCESS_COOKIE_NAME
from tests.helpers import ClientFactory, LoginUser, create_access_token_test_tool


async def test_auth_jwt_happy_path(
    create_client: ClientFactory, login: LoginUser
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    client = create_client()

    forged_token = create_access_token_test_tool(
        user_id=str(user.id),
    )

    client.cookies.set(ACCESS_COOKIE_NAME, forged_token)
    response = await client.get("/v1/users/me")
    assert response.status_code == 200
    assert response.json()["username"] == user.username


async def test_auth_jwt_bad_signature(
    login: LoginUser, create_client: ClientFactory
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    client = create_client()

    forged_token = create_access_token_test_tool(
        user_id=str(user.id),
        jwt_secret="random-wrong-signature123321123321",
    )
    client.cookies.set(ACCESS_COOKIE_NAME, value=forged_token)
    response = await client.get("/v1/users/me")
    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid token"


async def test_auth_jwt_expired(login: LoginUser, create_client: ClientFactory) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    client = create_client()

    forged_token = create_access_token_test_tool(
        user_id=str(user.id),
        exp=datetime.now(UTC) - timedelta(minutes=10),
    )
    client.cookies.set(ACCESS_COOKIE_NAME, value=forged_token)
    response = await client.get("/v1/users/me")
    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid token"


async def test_auth_jwt_alg_none(
    login: LoginUser, create_client: ClientFactory
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    client = create_client()

    forged_token = create_access_token_test_tool(
        user_id=str(user.id),
        jwt_encoding_algorithm="none",
    )
    client.cookies.set(ACCESS_COOKIE_NAME, value=forged_token)
    response = await client.get("/v1/users/me")
    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid token"
