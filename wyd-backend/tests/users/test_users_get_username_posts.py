from uuid import UUID

from httpx import AsyncClient
from pytest import Subtests, mark
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User
from tests.helpers import ClientFactory, LoginUser, PostFactory


async def test_users_get_username_posts_unknown_and_inactive_identical_404(
    login: LoginUser, create_post: PostFactory, session: AsyncSession
) -> None:
    inactive_user = await login(username="vojta123", email="vojta123@example.com")
    observer = await login(username="vojta321", email="vojta321@example.com")
    # a post exists, so a 404 can only come from the user check, not an empty list
    await create_post(inactive_user)
    await session.execute(
        update(User).where(User.id == inactive_user.id).values(is_active=False)
    )

    inactive_response = await observer.client.get(
        f"/v1/users/{inactive_user.username}/posts"
    )
    assert inactive_response.status_code == 404
    assert inactive_response.json()["detail"] == "User not found"

    unknown_response = await observer.client.get("/v1/users/abcdefg/posts")
    assert unknown_response.status_code == 404

    assert inactive_response.json() == unknown_response.json()


async def test_users_get_username_posts_no_posts_empty_page(
    login: LoginUser, create_client: ClientFactory, subtests: Subtests
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")

    with subtests.test(msg="Logged in owner"):
        response = await user.client.get(f"/v1/users/{user.username}/posts")
        assert response.status_code == 200
        assert response.json() == {"next_cursor": None, "posts": []}

    with subtests.test(msg="Anonymous user"):
        client = create_client()
        response = await client.get(f"/v1/users/{user.username}/posts")
        assert response.status_code == 200
        assert response.json() == {"next_cursor": None, "posts": []}


async def test_users_get_username_posts_case_insensitive(
    login: LoginUser, create_post: PostFactory
) -> None:
    user = await login(username="Vojta_Test", email="vojta123@example.com")
    first = await create_post(user)
    second = await create_post(user)

    for username in ("Vojta_Test", "vojta_test", "VOJTA_TEST"):
        response = await user.client.get(f"/v1/users/{username}/posts")
        assert response.status_code == 200, username
        ids = [UUID(post["id"]) for post in response.json()["posts"]]
        assert ids == [second.id, first.id], username


async def test_users_get_username_posts_is_liked_per_viewer(
    login: LoginUser,
    create_post: PostFactory,
    create_client: ClientFactory,
    subtests: Subtests,
) -> None:
    owner = await login(username="vojta123", email="vojta123@example.com")
    viewer = await login(username="vojta321", email="vojta321@example.com")
    liked_by_owner = await create_post(owner)
    liked_by_viewer = await create_post(owner)

    like = await owner.client.put(f"/v1/posts/{liked_by_owner.id}/like")
    assert like.status_code == 200
    like = await viewer.client.put(f"/v1/posts/{liked_by_viewer.id}/like")
    assert like.status_code == 200

    cases = [
        ("Owner", owner.client, {liked_by_owner.id: True, liked_by_viewer.id: False}),
        ("Viewer", viewer.client, {liked_by_owner.id: False, liked_by_viewer.id: True}),
        (
            "Anonymous",
            create_client(),
            {liked_by_owner.id: False, liked_by_viewer.id: False},
        ),
    ]
    for msg, client, expected in cases:
        with subtests.test(msg=msg):
            response = await client.get(f"/v1/users/{owner.username}/posts")
            assert response.status_code == 200
            actual = {
                UUID(post["id"]): post["is_liked"] for post in response.json()["posts"]
            }
            assert actual == expected


@mark.parametrize(
    "path, params, error_type, error_loc",
    [
        ("abcd", {}, "string_too_short", ["path", "username"]),
        ("a" * 65, {}, "string_too_long", ["path", "username"]),
        ("a b c d", {}, "string_pattern_mismatch", ["path", "username"]),
        ("abcd@", {}, "string_pattern_mismatch", ["path", "username"]),
        ("vojta123", {"page_size": 0}, "greater_than_equal", ["query", "page_size"]),
        ("vojta123", {"page_size": 101}, "less_than_equal", ["query", "page_size"]),
        ("vojta123", {"cursor": "abcd"}, "uuid_parsing", ["query", "cursor"]),
    ],
)
async def test_users_get_username_posts_validation(
    login: LoginUser,
    path: str,
    params: dict[str, str | int],
    error_type: str,
    error_loc: list[str],
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")

    response = await user.client.get(f"/v1/users/{path}/posts", params=params)
    assert response.status_code == 422
    assert response.json()["detail"][0]["type"] == error_type
    assert response.json()["detail"][0]["loc"] == error_loc


@mark.parametrize("page_size", [1, 100])
async def test_users_get_username_posts_page_size_valid_edges(
    create_client: ClientFactory, login: LoginUser, page_size: int
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    client = create_client()

    response = await client.get(
        f"/v1/users/{user.username}/posts", params={"page_size": page_size}
    )
    assert response.status_code == 200


@mark.parametrize("block_direction", ["a_b", "b_a"])
async def test_users_get_username_posts_blocked_either_direction(
    login: LoginUser, create_post: PostFactory, block_direction: str
) -> None:
    owner = await login(username="owner", email="owner@example.com")
    await create_post(owner)
    second_user = await login(username="vojta123", email="vojta123@example.com")

    if block_direction == "a_b":
        block = await owner.client.put(f"/v1/users/{second_user.username}/block")
        assert block.status_code == 204
    else:
        block = await second_user.client.put(f"/v1/users/{owner.username}/block")
        assert block.status_code == 204

    blocked_response = await second_user.client.get(f"/v1/users/{owner.username}/posts")
    assert blocked_response.status_code == 404

    unknown_response = await second_user.client.get("/v1/users/abcde/posts")
    assert unknown_response.status_code == 404
    assert unknown_response.json()["detail"] == "User not found"

    assert blocked_response.json() == unknown_response.json()


@mark.parametrize(
    "caller, visibility_rule, should_see",
    [
        ("anonymous", "everybody", True),
        ("anonymous", "logged-in", False),
        ("anonymous", "nobody", False),
        ("logged-user", "everybody", True),
        ("logged-user", "logged-in", True),
        ("logged-user", "nobody", False),
        ("owner", "everybody", True),
        ("owner", "logged-in", True),
        ("owner", "nobody", True),
    ],
)
async def test_users_get_username_posts_visibility_per_viewer(
    login: LoginUser,
    create_post: PostFactory,
    create_client: ClientFactory,
    caller: str,
    visibility_rule: str,
    should_see: bool,
) -> None:
    owner = await login(username="owner", email="owner@example.com")
    logged = await login(username="vojta123", email="vojta123@example.com")
    client = create_client()
    created_post = await create_post(owner)
    callers: dict[str, AsyncClient] = {
        "anonymous": client,
        "logged-user": logged.client,
        "owner": owner.client,
    }

    set_visibility = await owner.client.patch(
        "/v1/users/me/profile", json={"visibility": visibility_rule}
    )
    assert set_visibility.status_code == 200

    response = await callers[caller].get(f"/v1/users/{owner.username}/posts")
    assert response.status_code == 200

    if should_see:
        assert [p["id"] for p in response.json()["posts"]] == [str(created_post.id)]

    else:
        assert response.json()["posts"] == []


@mark.parametrize(
    "number_of_posts, page_size, page_expectations",
    [(9, 2, [2, 2, 2, 2, 1]), (11, 5, [5, 5, 1]), (23, 10, [10, 10, 3])],
)
async def test_users_get_username_posts_paging_only_this_users_posts(
    login: LoginUser,
    create_post: PostFactory,
    page_size: int,
    page_expectations: list[int],
    number_of_posts: int,
) -> None:
    owner = await login(username="vojta123", email="vojta123@example.com")
    stranger = await login(username="stranger", email="stranger@example.com")

    should_see_posts: list[UUID] = []
    for _ in range(number_of_posts):
        owner_post = await create_post(owner)
        await create_post(stranger)
        should_see_posts.append(owner_post.id)

    should_see_posts.reverse()

    next_cursor = None
    post_feed_seen: list[UUID] = []
    params = {"page_size": page_size}

    for current_page in range(len(page_expectations)):
        feed = await owner.client.get(
            f"/v1/users/{owner.username}/posts", params=params
        )
        assert feed.status_code == 200
        params["cursor"] = feed.json()["next_cursor"]
        assert len(feed.json()["posts"]) == page_expectations[current_page]
        next_cursor = feed.json()["next_cursor"]
        for post in feed.json()["posts"]:
            post_feed_seen.append(UUID(post["id"]))

    assert post_feed_seen == should_see_posts
    assert next_cursor is None
