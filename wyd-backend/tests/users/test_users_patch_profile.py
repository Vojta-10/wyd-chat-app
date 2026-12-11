from pytest import Subtests, mark
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user_profile import UserProfile
from tests.helpers import ClientFactory, LoginUser


async def test_users_patch_profile_not_logged_in(create_client: ClientFactory) -> None:
    client = create_client()

    response = await client.patch("/v1/users/me/profile", json={"bio": "hello"})
    assert response.status_code == 401


@mark.parametrize(
    "field, value, expected_value",
    [
        ("bio", "a" * 128, "a" * 128),
        ("display_name", "b" * 64, "b" * 64),
        ("visibility", "nobody", "nobody"),
        ("pronouns", "c" * 16, "c" * 16),
        ("accent_color", "#FF33ff", "#FF33FF"),
        ("accent_color", None, None),
        ("theme", "light", "light"),
    ],
)
async def test_users_patch_profile_happy_path(
    login: LoginUser, field: str, value: str | None, expected_value: str
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")

    if field == "accent_color" and value is None:
        set = await user.client.patch(
            "/v1/users/me/profile", json={"accent_color": "#ff22ee"}
        )
        assert set.status_code == 200
    prefetch = await user.client.get("/v1/users/me")
    assert prefetch.status_code == 200

    response = await user.client.patch("/v1/users/me/profile", json={field: value})
    assert response.status_code == 200

    assert response.json().keys() == {
        "display_name",
        "bio",
        "accent_color",
        "pronouns",
        "theme",
        "visibility",
    }
    refetch = await user.client.get("/v1/users/me")
    assert refetch.status_code == 200

    for property, prop_value in refetch.json()["user_profile"].items():
        if property == field:
            assert prop_value == expected_value
        else:
            assert prefetch.json()["user_profile"][property] == prop_value


@mark.parametrize(
    "schema_field",
    [
        {"is_active": True},
        {"hashed_password": "abc"},
        {"username": "abcde"},
        {"user_id": "abc"},
    ],
)
async def test_users_patch_profile_mass_assignment(
    login: LoginUser, schema_field: dict[str, bool | str]
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")

    prefetch = await user.client.get("/v1/users/me")
    assert prefetch.status_code == 200
    response = await user.client.patch(
        "/v1/users/me/profile", json={"bio": "hello", **schema_field}
    )
    assert response.status_code == 422
    assert response.json()["detail"][0]["type"] == "extra_forbidden"

    refetch = await user.client.get("/v1/users/me")
    assert refetch.status_code == 200

    assert refetch.json() == prefetch.json()


@mark.parametrize("field", ["display_name", "visibility"])
async def test_users_patch_profile_field_null_not_allowed(
    login: LoginUser, field: str
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")

    prefetch = await user.client.get("/v1/users/me")
    assert prefetch.status_code == 200
    response = await user.client.patch(
        "/v1/users/me/profile", json={"bio": "hello", field: None}
    )
    assert response.status_code == 422
    assert response.json()["detail"][0]["type"] == "value_error"
    assert (
        response.json()["detail"][0]["msg"] == f"Value error, {field} must not be null"
    )

    refetch = await user.client.get("/v1/users/me")
    assert refetch.status_code == 200

    assert refetch.json() == prefetch.json()


async def test_users_patch_profile_visibility_setting_not_allowed(
    login: LoginUser,
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")

    prefetch = await user.client.get("/v1/users/me")
    assert prefetch.status_code == 200
    response = await user.client.patch(
        "/v1/users/me/profile", json={"bio": "hello", "visibility": "random"}
    )
    assert response.status_code == 422
    assert response.json()["detail"][0]["type"] == "literal_error"
    assert (
        response.json()["detail"][0]["msg"]
        == "Input should be 'everybody', 'logged-in' or 'nobody'"
    )

    refetch = await user.client.get("/v1/users/me")
    assert refetch.status_code == 200

    assert refetch.json() == prefetch.json()


async def test_users_patch_profile_normalizations(
    login: LoginUser, subtests: Subtests
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")

    with subtests.test(msg="Bio null to ''"):
        patch = await user.client.patch("/v1/users/me/profile", json={"bio": "hello"})
        assert patch.status_code == 200

        response = await user.client.patch("/v1/users/me/profile", json={"bio": None})
        assert response.status_code == 200
        assert response.json()["bio"] == ""

        refetch = await user.client.get("/v1/users/me")
        assert refetch.status_code == 200
        assert refetch.json()["user_profile"]["bio"] == ""

    with subtests.test(msg="Pronouns null to ''"):
        patch = await user.client.patch(
            "/v1/users/me/profile", json={"pronouns": "he/him"}
        )
        assert patch.status_code == 200

        response = await user.client.patch(
            "/v1/users/me/profile", json={"pronouns": None}
        )
        assert response.status_code == 200
        assert response.json()["pronouns"] == ""

        refetch = await user.client.get("/v1/users/me")
        assert refetch.status_code == 200
        assert refetch.json()["user_profile"]["pronouns"] == ""

    with subtests.test(msg="Theme null to 'system'"):
        patch = await user.client.patch("/v1/users/me/profile", json={"theme": "dark"})
        assert patch.status_code == 200

        response = await user.client.patch("/v1/users/me/profile", json={"theme": None})
        assert response.status_code == 200
        assert response.json()["theme"] == "system"

        refetch = await user.client.get("/v1/users/me")
        assert refetch.status_code == 200
        assert refetch.json()["user_profile"]["theme"] == "system"


@mark.parametrize(
    "value", ["#ee22", "FF33ff", "#abcdep", "a" * 10, "##ff33ff", "##ff33f"]
)
async def test_users_patch_profile_accent_color(login: LoginUser, value: str) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")

    prefetch = await user.client.get("/v1/users/me")
    assert prefetch.status_code == 200
    response = await user.client.patch(
        "/v1/users/me/profile", json={"accent_color": value}
    )
    assert response.status_code == 422
    assert response.json()["detail"][0]["type"] == "string_pattern_mismatch"
    assert (
        response.json()["detail"][0]["msg"]
        == "String should match pattern '^#[0-9a-fA-F]{6}$'"
    )

    refetch = await user.client.get("/v1/users/me")
    assert refetch.status_code == 200

    assert refetch.json() == prefetch.json()


async def test_users_patch_profile_theme(login: LoginUser) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")

    prefetch = await user.client.get("/v1/users/me")
    assert prefetch.status_code == 200
    response = await user.client.patch("/v1/users/me/profile", json={"theme": "blue"})
    assert response.status_code == 422
    assert response.json()["detail"][0]["type"] == "literal_error"
    assert (
        response.json()["detail"][0]["msg"]
        == "Input should be 'light', 'dark' or 'system'"
    )

    refetch = await user.client.get("/v1/users/me")
    assert refetch.status_code == 200

    assert refetch.json() == prefetch.json()


@mark.parametrize(
    "field, value, limit",
    [
        ("display_name", "a" * 65, 64),
        ("bio", "a" * 129, 128),
        ("pronouns", "a" * 17, 16),
    ],
)
async def test_users_patch_profile_max_lengths(
    login: LoginUser, field: str, value: str, limit: int
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")

    prefetch = await user.client.get("/v1/users/me")
    assert prefetch.status_code == 200
    response = await user.client.patch("/v1/users/me/profile", json={field: value})
    assert response.status_code == 422
    assert response.json()["detail"][0]["type"] == "string_too_long"
    assert (
        response.json()["detail"][0]["msg"]
        == f"String should have at most {limit} characters"
    )

    refetch = await user.client.get("/v1/users/me")
    assert refetch.status_code == 200

    assert refetch.json() == prefetch.json()


async def test_users_patch_profile_display_name_strip_min_length(
    login: LoginUser,
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")

    prefetch = await user.client.get("/v1/users/me")
    assert prefetch.status_code == 200
    response = await user.client.patch(
        "/v1/users/me/profile", json={"display_name": "    "}
    )
    assert response.status_code == 422
    assert response.json()["detail"][0]["type"] == "string_too_short"
    assert (
        response.json()["detail"][0]["msg"] == "String should have at least 1 character"
    )

    refetch = await user.client.get("/v1/users/me")
    assert refetch.status_code == 200

    assert refetch.json() == prefetch.json()


async def test_users_patch_profile_bio_newlines_normalize(
    login: LoginUser,
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")

    prefetch = await user.client.get("/v1/users/me")
    assert prefetch.status_code == 200
    response = await user.client.patch(
        "/v1/users/me/profile", json={"bio": "\r\nahoj\r\naho\r\nj\nahoj"}
    )
    assert response.status_code == 200
    refetch = await user.client.get("/v1/users/me")
    assert refetch.status_code == 200

    assert refetch.json()["user_profile"]["bio"] == "ahoj\naho\nj\nahoj"


async def test_users_patch_profile_bio_unicode_line_separators_normalize(
    login: LoginUser,
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")

    response = await user.client.patch(
        "/v1/users/me/profile", json={"bio": "ahoj\u2028aho\u2029j"}
    )
    assert response.status_code == 200
    refetch = await user.client.get("/v1/users/me")
    assert refetch.status_code == 200

    assert refetch.json()["user_profile"]["bio"] == "ahoj\naho\nj"


async def test_users_patch_profile_bio_newline_max_length(login: LoginUser) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")

    prefetch = await user.client.get("/v1/users/me")
    assert prefetch.status_code == 200
    response = await user.client.patch(
        "/v1/users/me/profile", json={"bio": 64 * "\r\na"}
    )
    assert response.status_code == 200
    refetch = await user.client.get("/v1/users/me")
    assert refetch.status_code == 200

    assert refetch.json()["user_profile"]["bio"] == 63 * "a\n" + "a"


async def test_users_patch_profile_bio_non_string_rejected(login: LoginUser) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")

    prefetch = await user.client.get("/v1/users/me")
    assert prefetch.status_code == 200
    response = await user.client.patch("/v1/users/me/profile", json={"bio": 123})
    assert response.status_code == 422
    assert response.json()["detail"][0]["type"] == "string_type"
    assert response.json()["detail"][0]["loc"] == ["body", "bio"]
    refetch = await user.client.get("/v1/users/me")
    assert refetch.status_code == 200

    assert refetch.json()["user_profile"] == prefetch.json()["user_profile"]


@mark.parametrize(
    "field, value",
    [
        ("display_name", "ahoj\nahoj\nah"),
        ("display_name", "ahoj\r\nahoj\r\nah"),
        ("display_name", "ahoj\u202eahoj"),
        ("display_name", "ahoj\x85ahoj"),
        ("pronouns", "he\nhim\nhis"),
        ("pronouns", "he\r\nhim\r\nhis"),
        ("pronouns", "he\u202e/him"),
        ("bio", "ahoj\u202ehello"),
        # bio exempts only \n: other control chars stay rejected
        ("bio", "ahoj\x00hello"),
        ("bio", "ahoj\thello"),
        ("bio", "ahoj\rhello"),
        ("display_name", "ahoj\x00ahoj"),
        # line/paragraph separators (Zl/Zp) aren't "C" but still break the line
        ("display_name", "ahoj\u2028ahoj"),
        ("display_name", "ahoj\u2029ahoj"),
        ("pronouns", "he\u2028him"),
        ("pronouns", "he\u2029him"),
    ],
)
async def test_users_patch_profile_reject_control_chars(
    login: LoginUser, field: str, value: str
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")

    prefetch = await user.client.get("/v1/users/me")
    assert prefetch.status_code == 200
    response = await user.client.patch("/v1/users/me/profile", json={field: value})
    assert response.status_code == 422
    assert response.json()["detail"][0]["type"] == "value_error"
    assert response.json()["detail"][0]["loc"] == ["body", field]
    refetch = await user.client.get("/v1/users/me")
    assert refetch.status_code == 200

    assert refetch.json()["user_profile"] == prefetch.json()["user_profile"]


async def test_users_patch_profile_self_heal(
    login: LoginUser, session: AsyncSession
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")

    await session.execute(delete(UserProfile).where(UserProfile.user_id == user.id))

    response = await user.client.patch(
        "/v1/users/me/profile", json={"bio": "ahoj jsem self healed"}
    )
    assert response.status_code == 200

    refetch = await user.client.get("/v1/users/me")
    assert refetch.status_code == 200
    assert refetch.json()["user_profile"] is not None
    assert refetch.json()["user_profile"].keys() == {
        "display_name",
        "bio",
        "pronouns",
        "visibility",
        "theme",
        "accent_color",
    }
    assert refetch.json()["user_profile"]["display_name"] == user.username
    assert refetch.json()["user_profile"]["theme"] == "system"
    assert refetch.json()["user_profile"]["bio"] == "ahoj jsem self healed"
    assert refetch.json()["user_profile"]["pronouns"] == ""
    assert refetch.json()["user_profile"]["accent_color"] is None
    assert refetch.json()["user_profile"]["visibility"] == "everybody"
