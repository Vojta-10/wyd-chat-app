from pytest import mark
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User
from app.models.user_profile import UserProfile
from tests.helpers import ClientFactory, LoginUser


async def test_users_get_username_unknown_username(login: LoginUser) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    response = await user.client.get("/v1/users/abcde")
    assert response.status_code == 404
    assert response.json()["detail"] == "User not found"


async def test_users_get_username_get_me_its_me_route(
    create_client: ClientFactory,
) -> None:
    client = create_client()

    response = await client.get("/v1/users/me")
    assert response.status_code == 401


async def test_users_get_username_happy_path_case_insensitive(login: LoginUser) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")

    response = await user.client.get(f"/v1/users/{user.username.upper()}")
    assert response.status_code == 200
    data = response.json()
    assert data["id"] == str(user.id)
    assert data.keys() == {"id", "created_at", "username", "user_profile"}
    assert data["user_profile"].keys() == {
        "display_name",
        "bio",
        "accent_color",
        "pronouns",
    }


async def test_users_get_username_inactive_user_identical_shape_to_unknown(
    login: LoginUser, session: AsyncSession
) -> None:
    inactive_user = await login(username="vojta123", email="vojta123@example.com")
    observer = await login(username="vojta321", email="vojta321@example.com")
    await session.execute(
        update(User).where(User.id == inactive_user.id).values(is_active=False)
    )

    inactive_response = await observer.client.get(f"/v1/users/{inactive_user.username}")
    assert inactive_response.status_code == 404
    assert inactive_response.json()["detail"] == "User not found"

    unknown_response = await observer.client.get("/v1/users/abcdefg")
    assert unknown_response.status_code == 404
    assert unknown_response.json()["detail"] == "User not found"

    assert inactive_response.json() == unknown_response.json()


async def test_users_get_username_missing_profile_row(
    login: LoginUser, session: AsyncSession
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")

    await session.execute(delete(UserProfile).where(UserProfile.user_id == user.id))

    response = await user.client.get(f"/v1/users/{user.username}")
    assert response.status_code == 200
    assert response.json()["user_profile"] is None

    profile_count = await session.scalar(select(func.count()).select_from(UserProfile))

    assert profile_count == 0


@mark.parametrize(
    "value, error_type, error_loc",
    [
        ("abcd", "string_too_short", ["path", "username"]),
        ("a" * 65, "string_too_long", ["path", "username"]),
        ("     ", "string_pattern_mismatch", ["path", "username"]),
        ("abcd@", "string_pattern_mismatch", ["path", "username"]),
        ("abcd.", "string_pattern_mismatch", ["path", "username"]),
    ],
)
async def test_users_get_username_validation(
    login: LoginUser, value: str, error_type: str, error_loc: list[str]
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")

    response = await user.client.get(f"/v1/users/{value}")
    assert response.status_code == 422
    assert response.json()["detail"][0]["type"] == error_type
    assert response.json()["detail"][0]["loc"] == error_loc


@mark.parametrize("value", ["abcde", "a" * 64, "_____", "-----"])
async def test_users_get_username_valid_edge_cases(
    login: LoginUser, value: str
) -> None:
    user = await login(username=value, email="vojta123@example.com")

    response = await user.client.get(f"/v1/users/{value}")
    assert response.status_code == 200


@mark.parametrize("block_direction", [("a_to_b"), ("b_to_a")])
async def test_users_get_username_block_either_direction(
    login: LoginUser, block_direction: str
) -> None:
    user_a = await login(username="vojta123", email="vojta123@example.com")
    user_b = await login(username="vojta321", email="vojta321@example.com")

    if block_direction == "a_to_b":
        block = await user_a.client.put(f"/v1/users/{user_b.username}/block")
        assert block.status_code == 204
    elif block_direction == "b_to_a":
        block = await user_b.client.put(f"/v1/users/{user_a.username}/block")
        assert block.status_code == 204

    response = await user_a.client.get(f"/v1/users/{user_b.username}")
    assert response.status_code == 404
    assert response.json()["detail"] == "User not found"

    response2 = await user_b.client.get(f"/v1/users/{user_a.username}")
    assert response2.status_code == 404
    assert response2.json()["detail"] == "User not found"

    response3 = await user_a.client.get(f"/v1/users/{user_a.username}")
    assert response3.status_code == 200

    response4 = await user_b.client.get(f"/v1/users/{user_b.username}")
    assert response4.status_code == 200


@mark.parametrize("viewer", ["stranger", "anonymous"])
async def test_users_get_username_other_viewer_public_shape(
    login: LoginUser, create_client: ClientFactory, viewer: str
) -> None:
    target = await login(username="vojta123", email="vojta123@example.com")
    if viewer == "stranger":
        client = (await login(username="vojta321", email="vojta321@example.com")).client
    elif viewer == "anonymous":
        client = create_client()

    response = await client.get(f"/v1/users/{target.username}")
    assert response.status_code == 200
    data = response.json()
    assert data["id"] == str(target.id)
    assert data.keys() == {"id", "created_at", "username", "user_profile"}
    assert data["user_profile"].keys() == {
        "display_name",
        "bio",
        "accent_color",
        "pronouns",
    }
