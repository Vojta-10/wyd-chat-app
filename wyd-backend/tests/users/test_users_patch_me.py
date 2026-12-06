from datetime import UTC, datetime, timedelta

from pytest import Subtests, mark
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User
from tests.helpers import ClientFactory, LoginUser


async def test_users_patch_me_not_logged_in(create_client: ClientFactory) -> None:
    client = create_client()

    response = await client.patch("/v1/users/me")
    assert response.status_code == 401


async def test_users_patch_happy_path_updated_at_moves(
    login: LoginUser, session: AsyncSession
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    user_b = await login(username="unchanged", email="unchanged@example.com")
    await session.execute(
        update(User)
        .where(User.id == user.id)
        .values(updated_at=(datetime.now(UTC) - timedelta(days=3)))
    )

    prefetch = await user.client.get("/v1/users/me")
    assert prefetch.status_code == 200

    user_b_prefetch = await user_b.client.get("/v1/users/me")
    assert user_b_prefetch.status_code == 200
    response = await user.client.patch("/v1/users/me", json={"username": "abcde"})
    assert response.status_code == 200
    assert response.json()["username"] == "abcde"

    refetch = await user.client.get("/v1/users/me")
    assert refetch.status_code == 200

    assert refetch.json()["username"] == "abcde"

    data = refetch.json()

    for property, value in data.items():
        if property == "username":
            assert value == "abcde"
        elif property == "updated_at":
            assert datetime.fromisoformat(value) > datetime.fromisoformat(
                prefetch.json()["updated_at"]
            )
        else:
            assert value == prefetch.json()[property]

    user_b_unchanged = await user_b.client.get("/v1/users/me")
    assert user_b_unchanged.status_code == 200

    assert user_b_unchanged.json() == user_b_prefetch.json()


async def test_users_patch_validations(login: LoginUser, subtests: Subtests) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")

    prefetch = await user.client.get("/v1/users/me")
    assert prefetch.status_code == 200
    with subtests.test(msg="Username null test"):
        response = await user.client.patch("/v1/users/me", json={"username": None})
        assert response.status_code == 422
        assert response.json()["detail"][0]["type"] == "value_error"
        assert response.json()["detail"][0]["loc"] == ["body", "username"]
        assert (
            response.json()["detail"][0]["msg"]
            == "Value error, Username must not be null"
        )
        refetch = await user.client.get("/v1/users/me")
        assert refetch.status_code == 200

        assert refetch.json() == prefetch.json()
    with subtests.test(msg="Empty body test"):
        response = await user.client.patch("/v1/users/me", json={})
        assert response.status_code == 200

        refetch = await user.client.get("/v1/users/me")
        assert refetch.status_code == 200

        assert prefetch.json() == refetch.json()


async def test_users_patch_username_taken_by_another_user(login: LoginUser) -> None:
    user_a = await login(username="vojta123", email="vojta123@example.com")
    await login(username="vojta321", email="vojta321@example.com")

    response = await user_a.client.patch("/v1/users/me", json={"username": "VoJtA321"})
    assert response.status_code == 409
    assert response.json()["detail"] == "Username already in use"


async def test_users_patch_username_own_username_different_casing(
    login: LoginUser,
) -> None:
    user = await login(username="vojta123", email="vojta321@example.com")

    response = await user.client.patch("/v1/users/me", json={"username": "VOJTA123"})
    assert response.status_code == 200

    refetch = await user.client.get("/v1/users/me")
    assert refetch.status_code == 200

    assert refetch.json()["username"] == "VOJTA123"


test_reserved_usernames = [
    "search",
    "settings",
    "blocked",
    "support",
    "wyd-support",
    "block",
    "admin",
    "SEARCH",
    "SETTINGS",
    "BlockeD",
    "AdMiN",
]


@mark.parametrize("reserved_name", test_reserved_usernames)
async def test_users_patch_reserved_usernames(
    login: LoginUser, reserved_name: str
) -> None:
    user = await login(username="vojta123", email="vojta321@example.com")

    response = await user.client.patch("/v1/users/me", json={"username": reserved_name})
    assert response.status_code == 422
    assert response.json()["detail"][0]["type"] == "value_error"
    assert response.json()["detail"][0]["loc"] == ["body", "username"]
    assert response.json()["detail"][0]["msg"] == "Value error, Reserved username"


@mark.parametrize("reserved_name", ["me", "wyd"])
async def test_users_patch_short_reserved_names(
    login: LoginUser, reserved_name: str
) -> None:
    user = await login(username="vojta123", email="vojta321@example.com")

    response = await user.client.patch("/v1/users/me", json={"username": reserved_name})
    assert response.status_code == 422
    # min_length=5 rejects these before the reserved-name check can run
    assert response.json()["detail"][0]["type"] == "string_too_short"


@mark.parametrize(
    "username, error_type",
    [
        ("abcd", "string_too_short"),
        ("a" * 65, "string_too_long"),
        ("ab/cd", "string_pattern_mismatch"),
        ("abc@de", "string_pattern_mismatch"),
    ],
)
async def test_users_patch_username_validation_422(
    login: LoginUser, username: str, error_type: str
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")

    response = await user.client.patch("/v1/users/me", json={"username": username})
    assert response.status_code == 422
    assert response.json()["detail"][0]["type"] == error_type
    assert response.json()["detail"][0]["loc"] == ["body", "username"]

    refetch = await user.client.get("/v1/users/me")
    assert refetch.status_code == 200
    assert refetch.json()["username"] == "vojta123"
