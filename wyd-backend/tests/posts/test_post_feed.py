from uuid import UUID

from pytest import Subtests, mark
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User
from app.schemas.post import PostPublic
from tests.helpers import ClientFactory, LoginUser, PostFactory, PostType


async def test_post_feed_logged_out_every_is_liked_false(
    create_client: ClientFactory, create_post: PostFactory, post: PostType
) -> None:
    client = create_client()
    created_post, owner = post
    _ = await create_post(owner)
    like = await owner.client.put(f"/v1/posts/{created_post.id}/like")
    assert like.status_code == 200
    assert like.json()["is_liked"] is True
    response = await client.get("/v1/posts/")
    assert response.status_code == 200
    assert len(response.json()["posts"]) == 2
    response_posts_ids: list[str] = []
    for post_ in response.json()["posts"]:
        response_posts_ids.append(post_["id"])
        assert post_["is_liked"] is False
    assert str(created_post.id) in response_posts_ids


async def test_post_feed_logged_in_correct_is_liked(
    login: LoginUser, create_post: PostFactory
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    user2 = await login(username="vojta321", email="vojta321@example.com")
    liked_post = await create_post(user)
    second_user_liked_post = await create_post(user)
    _ = await create_post(user)
    _ = await create_post(user2)
    _ = await create_post(user2)
    like = await user.client.put(f"/v1/posts/{liked_post.id}/like")
    assert like.status_code == 200
    second_user_like = await user2.client.put(
        f"/v1/posts/{second_user_liked_post.id}/like"
    )
    assert second_user_like.status_code == 200
    assert second_user_like.json()["is_liked"] is True
    response = await user.client.get("/v1/posts/")
    assert response.status_code == 200
    assert len(response.json()["posts"]) == 5
    response_posts_ids: list[str] = []
    for post_ in response.json()["posts"]:
        response_posts_ids.append(post_["id"])
        if post_["id"] == str(liked_post.id):
            assert post_["is_liked"] is True
        else:
            assert post_["is_liked"] is False
    assert str(liked_post.id) in response_posts_ids
    assert str(second_user_liked_post.id) in response_posts_ids


async def test_post_feed_inactive_authors_posts_hidden(
    create_post: PostFactory,
    login: LoginUser,
    session: AsyncSession,
    create_client: ClientFactory,
    subtests: Subtests,
) -> None:
    inactive_user = await login(username="vojta123", email="vojta123@example.com")
    inactive_post = await create_post(inactive_user)

    await session.execute(
        update(User).where(User.id == inactive_user.id).values(is_active=False)
    )

    regular_user = await login(username="vojta321", email="vojta321@example.com")
    await create_post(regular_user)
    await create_post(regular_user)

    with subtests.test(msg="Logged in regular user"):
        response = await regular_user.client.get("/v1/posts/")
        assert response.status_code == 200
        assert len(response.json()["posts"]) == 2
        for post in response.json()["posts"]:
            assert post["id"] != str(inactive_post.id)

    with subtests.test(msg="Anonymous user"):
        client = create_client()
        anonymous_response = await client.get("/v1/posts/")
        assert anonymous_response.status_code == 200
        assert len(anonymous_response.json()["posts"]) == 2
        for post in anonymous_response.json()["posts"]:
            assert post["id"] != str(inactive_post.id)


@mark.parametrize("number_of_posts, page_sizes", [(4, [2, 2]), (5, [2, 2, 1])])
async def test_post_feed_pagination(
    create_post: PostFactory,
    login: LoginUser,
    number_of_posts: int,
    page_sizes: list[int],
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")

    reverse_creation_order: list[UUID] = []
    for _ in range(number_of_posts):
        post = await create_post(user)
        reverse_creation_order.append(post.id)

    reverse_creation_order.reverse()
    page_size = 2

    next_cursor = None
    post_feed_seen: list[UUID] = []
    params = {
        "page_size": page_size,
    }

    for current_page in range(len(page_sizes)):
        feed = await user.client.get("/v1/posts/", params=params)
        assert feed.status_code == 200
        params["cursor"] = feed.json()["next_cursor"]
        assert len(feed.json()["posts"]) == page_sizes[current_page]
        next_cursor = feed.json()["next_cursor"]
        for post in feed.json()["posts"]:
            post_feed_seen.append(UUID(post["id"]))

    assert post_feed_seen == reverse_creation_order
    assert next_cursor is None


@mark.parametrize(
    "param, value, type, loc",
    [
        ("page_size", 0, "greater_than_equal", ["query", "page_size"]),
        ("page_size", 101, "less_than_equal", ["query", "page_size"]),
        ("cursor", "abcd", "uuid_parsing", ["query", "cursor"]),
    ],
)
async def test_post_feed_malformed(
    create_client: ClientFactory,
    param: str,
    value: str | int,
    type: str,
    loc: list[str],
) -> None:
    client = create_client()
    params = {param: value}
    response = await client.get("/v1/posts/", params=params)
    assert response.status_code == 422
    assert response.json()["detail"][0]["type"] == type
    assert response.json()["detail"][0]["loc"] == loc


@mark.parametrize("param, value", [("page_size", 1), ("page_size", 100)])
async def test_post_feed_valid_edge_cases(
    create_client: ClientFactory, param: str, value: int
) -> None:
    client = create_client()
    params = {param: value}
    response = await client.get("/v1/posts/", params=params)
    assert response.status_code == 200


async def test_post_feed_same_shape_as_single_get_post(post: PostType) -> None:
    created_post, user = post

    get_post_shape = await user.client.get(f"/v1/posts/{created_post.id}")
    assert get_post_shape.status_code == 200

    feed_post_shape = await user.client.get("/v1/posts/")
    assert feed_post_shape.status_code == 200
    validated_feed = PostPublic.model_validate(feed_post_shape.json()["posts"][0])
    validated_get = PostPublic.model_validate(get_post_shape.json())
    assert validated_feed == validated_get
