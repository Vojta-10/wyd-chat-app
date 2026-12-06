from uuid import uuid7

from pytest import Subtests
from sqlalchemy import delete, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User
from app.models.user_profile import UserProfile
from tests.helpers import ClientFactory, LoginUser, PostType


async def test_post_get_unknown_id_malformed_id(
    post: PostType, subtests: Subtests
) -> None:
    _, user = post

    with subtests.test(msg="GET post unknown id"):
        response = await user.client.get(f"/v1/posts/{uuid7()}")
        assert response.status_code == 404
        assert response.json()["detail"] == "Post not found"

    with subtests.test(msg="GET post malformed id"):
        response = await user.client.get("/v1/posts/abc")
        assert response.status_code == 422
        assert response.json()["detail"][0]["type"] == "uuid_parsing"
        assert response.json()["detail"][0]["loc"] == ["path", "post_id"]


async def test_post_get_post_by_inactive_author(
    post: PostType, login: LoginUser, session: AsyncSession
) -> None:
    created_post, author = post
    stranger = await login(username="vojta123", email="vojta123@example.com")

    await session.execute(
        update(User).where(User.id == author.id).values(is_active=False)
    )

    response = await stranger.client.get(f"/v1/posts/{created_post.id}")
    assert response.status_code == 404
    assert response.json()["detail"] == "Post not found"


async def test_post_get_author_without_user_profile_row(
    post: PostType,
    login: LoginUser,
    session: AsyncSession,
    create_client: ClientFactory,
) -> None:
    created_post, author = post
    stranger = await login(username="vojta123", email="vojta123@example.com")
    client = create_client()
    # a like by the author, so is_liked == False below can fail for the viewers
    like = await author.client.put(f"/v1/posts/{created_post.id}/like")
    assert like.status_code == 200
    await session.execute(delete(UserProfile).where(UserProfile.user_id == author.id))
    anonymous_response = await client.get(f"/v1/posts/{created_post.id}")
    assert anonymous_response.status_code == 200
    assert anonymous_response.json()["is_liked"] is False

    stranger_response = await stranger.client.get(f"/v1/posts/{created_post.id}")
    assert stranger_response.status_code == 200

    assert anonymous_response.json() == stranger_response.json()
    assert (
        stranger_response.json()["author"]["display_name"]
        == stranger_response.json()["author"]["username"]
        == author.username
    )
    assert stranger_response.json()["author"]["pronouns"] == ""
