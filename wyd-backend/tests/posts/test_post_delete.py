from uuid import uuid7

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User
from tests.helpers import LoginUser, PostType, get_like_count


async def test_post_delete_happy_path_second_delete_not_found(post: PostType) -> None:
    created_post, owner = post

    deletion = await owner.client.delete(f"/v1/posts/{created_post.id}")
    assert deletion.status_code == 204
    assert deletion.text == ""

    refetch = await owner.client.get(f"/v1/posts/{created_post.id}")
    assert refetch.status_code == 404
    assert refetch.json()["detail"] == "Post not found"

    second_delete = await owner.client.delete(f"/v1/posts/{created_post.id}")
    assert second_delete.status_code == 404
    assert second_delete.json()["detail"] == "Post not found"


async def test_post_delete_unknown_id(post: PostType) -> None:
    _, user = post

    response = await user.client.delete(f"/v1/posts/{uuid7()}")
    assert response.status_code == 404
    assert response.json()["detail"] == "Post not found"


async def test_post_delete_likes_are_gone_cascade(
    post: PostType, login: LoginUser, session: AsyncSession
) -> None:
    created_post, owner = post
    stranger = await login(username="vojta123", email="vojta123@example.com")

    first_like = await owner.client.put(f"/v1/posts/{created_post.id}/like")
    assert first_like.status_code == 200

    second_like = await stranger.client.put(f"/v1/posts/{created_post.id}/like")
    assert second_like.status_code == 200

    before_like_count = await get_like_count(created_post.id, session)
    assert before_like_count == 2

    deletion = await owner.client.delete(f"/v1/posts/{created_post.id}")
    assert deletion.status_code == 204

    after_like_count = await get_like_count(created_post.id, session)
    assert after_like_count == 0


async def test_post_delete_stranger_on_inactive_authors_post_404(
    post: PostType, login: LoginUser, session: AsyncSession
) -> None:
    created_post, author = post
    stranger = await login(username="vojta123", email="vojta123@example.com")
    await session.execute(
        update(User).where(User.id == author.id).values(is_active=False)
    )

    response = await stranger.client.delete(f"/v1/posts/{created_post.id}")
    assert response.status_code == 404
    assert response.json() == {"detail": "Post not found"}
