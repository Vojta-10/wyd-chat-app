from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user_profile import UserProfile
from tests.helpers import ClientFactory, LoginUser


async def test_users_get_me_returns_correct_user(login: LoginUser) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    user2 = await login(username="vojta321", email="vojta321@example.com")
    user3 = await login(username="vojta412", email="vojta412@example.com")

    response = await user.client.get("/v1/users/me")
    assert response.status_code == 200
    assert UUID(response.json()["id"]) == user.id
    response2 = await user2.client.get("/v1/users/me")
    assert response2.status_code == 200
    assert UUID(response2.json()["id"]) == user2.id

    response3 = await user3.client.get("/v1/users/me")
    assert response3.status_code == 200
    assert UUID(response3.json()["id"]) == user3.id


async def test_users_get_me_not_logged_in(create_client: ClientFactory) -> None:
    client = create_client()

    response = await client.get("/v1/users/me")
    assert response.status_code == 401


async def test_users_get_me_exact_response_shape(login: LoginUser) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")

    response = await user.client.get("/v1/users/me")
    assert response.status_code == 200
    data = response.json()
    assert data.keys() == {
        "id",
        "email",
        "created_at",
        "updated_at",
        "username",
        "user_profile",
    }
    assert data["user_profile"].keys() == {
        "display_name",
        "bio",
        "accent_color",
        "pronouns",
        "theme",
        "visibility",
    }


async def test_users_get_me_user_profile_missing(
    session: AsyncSession, login: LoginUser
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")

    await session.execute(delete(UserProfile).where(UserProfile.user_id == user.id))

    response = await user.client.get("/v1/users/me")
    assert response.status_code == 200
    assert response.json()["user_profile"] is None

    profile_count = await session.scalar(select(func.count()).select_from(UserProfile))

    assert profile_count == 0
