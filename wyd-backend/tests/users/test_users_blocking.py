from pytest import Subtests
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user_block import UserBlock
from tests.helpers import ClientFactory, LoginUser, PostFactory, get_like_count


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

    block = (
        await session.execute(select(UserBlock.blocker_id, UserBlock.blocked_id))
    ).all()
    assert len(block) == 1
    blocker_id, blocked_id = block[0]
    assert blocker_id == user_a.id
    assert blocked_id == user_b.id

    with subtests.test(msg="Idempotency test"):
        second_block = await user_a.client.put(f"/v1/users/{user_b.username}/block")
        assert second_block.status_code == 204

        block = (
            await session.execute(select(UserBlock.blocker_id, UserBlock.blocked_id))
        ).all()
        assert len(block) == 1
        blocker_id, blocked_id = block[0]
        assert blocker_id == user_a.id
        assert blocked_id == user_b.id


async def test_users_block_self_block(login: LoginUser) -> None:
    user = await login(username="VojTA123", email="vojta@example.com")

    response = await user.client.put(f"/v1/users/{user.username.upper()}/block")
    assert response.status_code == 400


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
