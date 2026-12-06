from pytest import Subtests
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User
from tests.helpers import (
    ClientFactory,
    LoginUser,
    PostFactory,
    get_block_rows,
    get_like_count,
)


async def test_users_block_not_logged_in(create_client: ClientFactory) -> None:
    client = create_client()

    response = await client.put("/v1/users/example_username/block")
    assert response.status_code == 401


async def test_users_block_happy_path(
    login: LoginUser, session: AsyncSession, subtests: Subtests
) -> None:
    user_a = await login(username="user_a", email="user_a@example.com")
    user_b = await login(username="user_b", email="user_b@example.com")

    a_blocks_b = await user_a.client.put(f"/v1/users/{user_b.username}/block")
    assert a_blocks_b.status_code == 204

    block = await get_block_rows(session)
    assert len(block) == 1
    blocker_id, blocked_id = block[0]
    assert blocker_id == user_a.id
    assert blocked_id == user_b.id

    with subtests.test(msg="Idempotency test"):
        second_block = await user_a.client.put(f"/v1/users/{user_b.username}/block")
        assert second_block.status_code == 204

        block = await get_block_rows(session)
        assert len(block) == 1
        blocker_id, blocked_id = block[0]
        assert blocker_id == user_a.id
        assert blocked_id == user_b.id


async def test_users_block_self_block(login: LoginUser, session: AsyncSession) -> None:
    user = await login(username="VojTA123", email="vojta@example.com")

    response = await user.client.put(f"/v1/users/{user.username.upper()}/block")
    assert response.status_code == 400
    assert response.json() == {"detail": "Can not block yourself"}
    assert await get_block_rows(session) == []


async def test_users_block_unknown_username(login: LoginUser) -> None:
    user = await login(username="vojta123", email="vojta@example.com")

    response = await user.client.put("/v1/users/abcde/block")
    assert response.status_code == 404
    assert response.json()["detail"] == "User not found"


async def test_users_block_likes_deleted_both_direction(
    login: LoginUser,
    create_post: PostFactory,
    session: AsyncSession,
    subtests: Subtests,
) -> None:
    user_a = await login(username="vojta123", email="vojta123@example.com")
    user_b = await login(username="vojta321", email="vojta321@example.com")
    user_c = await login(username="vojta312", email="vojta312@example.com")
    post_a = await create_post(user_a)
    post_b = await create_post(user_b)
    post_c = await create_post(user_c)

    post_c_like_a = await user_a.client.put(f"/v1/posts/{post_c.id}/like")
    assert post_c_like_a.status_code == 200
    post_c_like_b = await user_b.client.put(f"/v1/posts/{post_c.id}/like")
    assert post_c_like_b.status_code == 200

    like_a = await user_b.client.put(f"/v1/posts/{post_a.id}/like")
    assert like_a.status_code == 200
    assert await get_like_count(post_a.id, session) == 1

    like_b = await user_a.client.put(f"/v1/posts/{post_b.id}/like")
    assert like_b.status_code == 200
    assert await get_like_count(post_b.id, session) == 1

    block = await user_a.client.put(f"/v1/users/{user_b.username}/block")
    assert block.status_code == 204

    like_count_a = await get_like_count(post_a.id, session)
    like_count_b = await get_like_count(post_b.id, session)
    assert like_count_a == 0
    assert like_count_b == 0

    post_a_after = await user_c.client.get(f"/v1/posts/{post_a.id}")
    assert post_a_after.status_code == 200
    assert post_a_after.json()["like_count"] == like_count_a

    post_b_after = await user_c.client.get(f"/v1/posts/{post_b.id}")
    assert post_b_after.status_code == 200
    assert post_b_after.json()["like_count"] == like_count_b

    with subtests.test(msg="Likes on post_c by user_a and user_b remain unchanged"):
        like_count_c = await get_like_count(post_c.id, session)
        assert like_count_c == 2
        get_post_c_a = await user_a.client.get(f"/v1/posts/{post_c.id}")
        assert get_post_c_a.status_code == 200
        assert get_post_c_a.json()["is_liked"] is True

        get_post_c_b = await user_b.client.get(f"/v1/posts/{post_c.id}")
        assert get_post_c_b.status_code == 200
        assert get_post_c_b.json()["is_liked"] is True

        assert (
            get_post_c_a.json()["like_count"]
            == like_count_c
            == get_post_c_b.json()["like_count"]
        )


async def test_users_block_blocked_by_target(
    login: LoginUser, session: AsyncSession
) -> None:
    user_a = await login(username="vojta123", email="vojta123@example.com")
    user_b = await login(username="vojta321", email="vojta321@example.com")

    user_a_blocks = await user_a.client.put(f"/v1/users/{user_b.username}/block")
    assert user_a_blocks.status_code == 204

    user_b_blocks = await user_b.client.put(f"/v1/users/{user_a.username}/block")
    assert user_b_blocks.status_code == 204

    block_rows = await get_block_rows(session)
    assert len(block_rows) == 2
    assert (user_a.id, user_b.id) in block_rows
    assert (user_b.id, user_a.id) in block_rows


async def test_users_unblock_only_removes_callers_row(
    login: LoginUser, session: AsyncSession
) -> None:
    user_a = await login(username="vojta123", email="vojta123@example.com")
    user_b = await login(username="vojta321", email="vojta321@example.com")

    user_a_blocks = await user_a.client.put(f"/v1/users/{user_b.username}/block")
    assert user_a_blocks.status_code == 204

    user_b_blocks = await user_b.client.put(f"/v1/users/{user_a.username}/block")
    assert user_b_blocks.status_code == 204

    user_a_unblocks = await user_a.client.delete(f"/v1/users/{user_b.username}/block")
    assert user_a_unblocks.status_code == 204

    block_rows = await get_block_rows(session)

    assert len(block_rows) == 1
    assert block_rows[0] == (user_b.id, user_a.id)


async def test_users_unblock_twice_someone_never_blocked(
    login: LoginUser, subtests: Subtests
) -> None:
    user_a = await login(username="vojta123", email="vojta123@example.com")
    user_b = await login(username="vojta321", email="vojta321@example.com")

    user_a_blocks = await user_a.client.put(f"/v1/users/{user_b.username}/block")
    assert user_a_blocks.status_code == 204

    first_unblock = await user_a.client.delete(f"/v1/users/{user_b.username}/block")
    assert first_unblock.status_code == 204

    second_unblock = await user_a.client.delete(f"/v1/users/{user_b.username}/block")
    assert second_unblock.status_code == 204

    with subtests.test(msg="Unblock someone never blocked"):
        user_c = await login(username="neverblocked", email="neverblocked@example.com")
        never_blocked = await user_a.client.delete(f"/v1/users/{user_c.username}/block")
        assert never_blocked.status_code == 204


async def test_users_unblock_unknown_username(login: LoginUser) -> None:
    user = await login(username="vojta123", email="vojta@example.com")

    response = await user.client.delete("/v1/users/abcde/block")
    assert response.status_code == 404
    assert response.json()["detail"] == "User not found"


async def test_users_unblock_not_logged_in(create_client: ClientFactory) -> None:
    client = create_client()

    response = await client.delete("/v1/users/example_username/block")
    assert response.status_code == 401


async def test_users_block_inactive_target_same_404_as_unknown(
    login: LoginUser, session: AsyncSession
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    target = await login(username="vojta321", email="vojta321@example.com")
    await session.execute(
        update(User).where(User.id == target.id).values(is_active=False)
    )

    inactive = await user.client.put(f"/v1/users/{target.username}/block")
    unknown = await user.client.put("/v1/users/abcde/block")
    assert inactive.status_code == unknown.status_code == 404
    assert inactive.json() == unknown.json()
    assert await get_block_rows(session) == []


async def test_users_unblock_inactive_target_same_404_as_unknown(
    login: LoginUser, session: AsyncSession
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    target = await login(username="vojta321", email="vojta321@example.com")
    block = await user.client.put(f"/v1/users/{target.username}/block")
    assert block.status_code == 204
    await session.execute(
        update(User).where(User.id == target.id).values(is_active=False)
    )

    inactive = await user.client.delete(f"/v1/users/{target.username}/block")
    unknown = await user.client.delete("/v1/users/abcde/block")
    assert inactive.status_code == unknown.status_code == 404
    assert inactive.json() == unknown.json()
    assert len(await get_block_rows(session)) == 1


async def test_users_unblock_makes_profile_and_posts_visible_again(
    login: LoginUser, create_post: PostFactory
) -> None:
    user_a = await login(username="vojta123", email="vojta123@example.com")
    user_b = await login(username="vojta321", email="vojta321@example.com")
    post_b = await create_post(user_b)

    block = await user_a.client.put(f"/v1/users/{user_b.username}/block")
    assert block.status_code == 204
    hidden = await user_a.client.get(f"/v1/users/{user_b.username}")
    assert hidden.status_code == 404

    unblock = await user_a.client.delete(f"/v1/users/{user_b.username}/block")
    assert unblock.status_code == 204

    profile = await user_a.client.get(f"/v1/users/{user_b.username}")
    assert profile.status_code == 200
    posts = await user_a.client.get(f"/v1/users/{user_b.username}/posts")
    assert posts.status_code == 200
    assert [p["id"] for p in posts.json()["posts"]] == [str(post_b.id)]
    single = await user_a.client.get(f"/v1/posts/{post_b.id}")
    assert single.status_code == 200
