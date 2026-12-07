from uuid import UUID, uuid7

from asyncpg import CheckViolationError  # type: ignore[import-untyped]
from pytest import MonkeyPatch, mark, raises
from sqlalchemy import delete, insert, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.post import Post
from app.models.user import User
from app.models.user_block import UserBlock
from app.repositories.post import unlike_post
from tests.helpers import ClientFactory, LoginUser, PostType, get_like_count


async def test_post_unlike_not_logged_in(
    create_client: ClientFactory, post: PostType
) -> None:
    client = create_client()
    created_post, _ = post
    response = await client.delete(f"/v1/posts/{created_post.id}/like")
    assert response.status_code == 401


async def test_post_unlike_happy_path(login: LoginUser, post: PostType) -> None:
    created_post, _ = post
    stranger = await login(username="Vojta123", email="vojta123@example.com")
    assert created_post.like_count == 0
    like = await stranger.client.put(f"/v1/posts/{created_post.id}/like")
    assert like.status_code == 200

    like_refetch = await stranger.client.get(f"/v1/posts/{created_post.id}")
    assert like_refetch.json()["is_liked"] is True
    assert like_refetch.json()["like_count"] == 1

    unlike = await stranger.client.delete(f"/v1/posts/{created_post.id}/like")
    assert unlike.status_code == 200

    unlike_refetch = await stranger.client.get(f"/v1/posts/{created_post.id}")
    assert unlike_refetch.status_code == 200
    assert unlike_refetch.json()["is_liked"] is False
    assert unlike_refetch.json()["like_count"] == 0


async def test_post_unlike_unknown_post(login: LoginUser) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")

    response = await user.client.delete(f"/v1/posts/{uuid7()}/like")
    assert response.status_code == 404
    assert response.json()["detail"] == "Post not found"


async def test_post_unlike_post_never_liked_count_unchanged(
    post: PostType, login: LoginUser
) -> None:
    created_post, owner = post
    user = await login(username="vojta123", email="vojta123@example.com")

    owner_like = await owner.client.put(f"/v1/posts/{created_post.id}/like")
    assert owner_like.status_code == 200
    assert owner_like.json()["like_count"] == 1

    unlike_unchanged = await user.client.delete(f"/v1/posts/{created_post.id}/like")
    assert unlike_unchanged.status_code == 200
    assert unlike_unchanged.json()["like_count"] == 1

    owner_like_unchanged = await owner.client.get(f"/v1/posts/{created_post.id}")
    assert owner_like_unchanged.status_code == 200
    assert owner_like_unchanged.json()["like_count"] == 1
    assert owner_like_unchanged.json()["is_liked"] is True


async def test_post_unlike_never_below_zero(
    post: PostType, login: LoginUser, session: AsyncSession
) -> None:
    created_post, _ = post
    stranger = await login(username="vojta123", email="vojta123@example.com")

    like = await stranger.client.put(f"/v1/posts/{created_post.id}/like")
    assert like.status_code == 200
    assert like.json()["like_count"] == 1
    assert like.json()["is_liked"] is True

    await session.execute(
        update(Post).where(Post.id == created_post.id).values(like_count=0)
    )

    refetch = await stranger.client.get(f"/v1/posts/{created_post.id}")
    assert refetch.status_code == 200
    assert refetch.json()["like_count"] == 0
    assert refetch.json()["is_liked"] is True

    with raises(IntegrityError) as excinfo:
        await stranger.client.delete(f"/v1/posts/{created_post.id}/like")

    assert isinstance(excinfo.value.driver_exception, CheckViolationError)
    assert (
        excinfo.value.driver_exception.constraint_name
        == "ck_posts_ck_posts_non_negative_like_count"
    )


@mark.parametrize("block_direction", ["owner_to_stranger", "stranger_to_owner"])
async def test_post_unlike_blocked(
    post: PostType, login: LoginUser, block_direction: str, session: AsyncSession
) -> None:
    created_post, owner = post
    stranger = await login(username="Vojta123", email="vojta123@example.com")

    like = await stranger.client.put(f"/v1/posts/{created_post.id}/like")
    assert like.status_code == 200
    if block_direction == "owner_to_stranger":
        block = await owner.client.put(f"/v1/users/{stranger.username}/block")
        assert block.status_code == 204
    elif block_direction == "stranger_to_owner":
        block = await stranger.client.put(f"/v1/users/{owner.username}/block")
        assert block.status_code == 204

    # Precondition, not the unlike itself: the block already removed the like both
    # ways. Unliking a visible post without a like is a 200, so the 404 below can
    # only come from the block check.
    like_count = await get_like_count(created_post.id, session)
    assert like_count == 0
    unlike_response = await stranger.client.delete(f"/v1/posts/{created_post.id}/like")
    assert unlike_response.status_code == 404
    assert unlike_response.json()["detail"] == "Post not found"


async def test_post_unlike_visibility_nobody(
    post: PostType, login: LoginUser, session: AsyncSession
) -> None:
    created_post, owner = post
    stranger = await login(username="Vojta123", email="vojta123@example.com")

    like = await stranger.client.put(f"/v1/posts/{created_post.id}/like")
    assert like.status_code == 200

    set_visibility = await owner.client.patch(
        "/v1/users/me/profile", json={"visibility": "nobody"}
    )

    assert set_visibility.status_code == 200

    unlike_response = await stranger.client.delete(f"/v1/posts/{created_post.id}/like")
    assert unlike_response.status_code == 404
    assert unlike_response.json()["detail"] == "Post not found"

    like_count = await get_like_count(created_post.id, session)
    assert like_count == 1


async def test_post_unlike_race_post_deleted_between_unlike_and_reread(
    post: PostType, login: LoginUser, monkeypatch: MonkeyPatch
) -> None:
    created_post, _ = post
    stranger = await login(username="Vojta123", email="vojta123@example.com")

    like = await stranger.client.put(f"/v1/posts/{created_post.id}/like")
    assert like.status_code == 200

    async def unlike_then_delete_post(
        session: AsyncSession, post_id: UUID, user_id: UUID
    ) -> None:
        await unlike_post(session, post_id, user_id)
        connection = await session.connection()
        await connection.execute(delete(Post).where(Post.id == post_id))

    monkeypatch.setattr("app.services.posts.unlike_post", unlike_then_delete_post)

    response = await stranger.client.delete(f"/v1/posts/{created_post.id}/like")
    assert response.status_code == 404
    assert response.json()["detail"] == "Post not found"


async def test_post_unlike_inactive_author_404(
    post: PostType, login: LoginUser, session: AsyncSession
) -> None:
    created_post, author = post
    stranger = await login(username="Vojta123", email="vojta123@example.com")
    like = await stranger.client.put(f"/v1/posts/{created_post.id}/like")
    assert like.status_code == 200
    await session.execute(
        update(User).where(User.id == author.id).values(is_active=False)
    )

    response = await stranger.client.delete(f"/v1/posts/{created_post.id}/like")
    assert response.status_code == 404
    assert response.json() == {"detail": "Post not found"}
    assert await get_like_count(created_post.id, session) == 1


@mark.parametrize("block_direction", ["owner_to_stranger", "stranger_to_owner"])
async def test_post_unlike_race_block_lands_between_unlike_and_reread(
    post: PostType, login: LoginUser, monkeypatch: MonkeyPatch, block_direction: str
) -> None:
    created_post, owner = post
    stranger = await login(username="Vojta123", email="vojta123@example.com")
    like = await stranger.client.put(f"/v1/posts/{created_post.id}/like")
    assert like.status_code == 200
    if block_direction == "owner_to_stranger":
        blocker_id, blocked_id = owner.id, stranger.id
    elif block_direction == "stranger_to_owner":
        blocker_id, blocked_id = stranger.id, owner.id

    async def unlike_then_block(
        session: AsyncSession, post_id: UUID, user_id: UUID
    ) -> None:
        await unlike_post(session, post_id, user_id)
        connection = await session.connection()
        await connection.execute(
            insert(UserBlock).values(blocker_id=blocker_id, blocked_id=blocked_id)
        )

    monkeypatch.setattr("app.services.posts.unlike_post", unlike_then_block)

    response = await stranger.client.delete(f"/v1/posts/{created_post.id}/like")
    assert response.status_code == 404
    assert response.json() == {"detail": "Post not found"}
