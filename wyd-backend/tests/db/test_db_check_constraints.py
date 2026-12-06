from typing import Any

from asyncpg import CheckViolationError  # type: ignore[import-untyped]
from pytest import mark, raises
from sqlalchemy import insert, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.post import Post
from app.models.user_block import UserBlock
from app.models.user_profile import UserProfile
from tests.helpers import LoginUser, PostFactory

# These bypass Pydantic on purpose: they prove the DB itself enforces each
# rule, so a schema regression can't let bad data reach the table.


@mark.parametrize(
    "column, value, constraint_name",
    [
        ("theme", "blue", "ck_user_profiles_allowed_theme"),
        ("accent_color", "#abcdef", "ck_user_profiles_accent_color_hex_format"),
        ("accent_color", "red", "ck_user_profiles_accent_color_hex_format"),
        ("visibility", "friends", "ck_user_profiles_allowed_visibility"),
    ],
)
async def test_db_check_user_profiles(
    login: LoginUser,
    session: AsyncSession,
    column: str,
    value: Any,
    constraint_name: str,
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")

    with raises(IntegrityError) as excinfo:
        await session.execute(
            update(UserProfile)
            .where(UserProfile.user_id == user.id)
            .values({column: value})
        )

    assert isinstance(excinfo.value.driver_exception, CheckViolationError)
    assert excinfo.value.driver_exception.constraint_name == constraint_name


async def test_db_check_posts_description_not_empty(
    login: LoginUser, session: AsyncSession, create_post: PostFactory
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    created_post = await create_post(user)

    with raises(IntegrityError) as excinfo:
        await session.execute(
            update(Post).where(Post.id == created_post.id).values(description="")
        )

    assert isinstance(excinfo.value.driver_exception, CheckViolationError)
    assert (
        excinfo.value.driver_exception.constraint_name
        == "ck_posts_description_length_check"
    )


async def test_db_check_user_blocks_no_self_block(
    login: LoginUser, session: AsyncSession
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")

    with raises(IntegrityError) as excinfo:
        await session.execute(
            insert(UserBlock).values(blocker_id=user.id, blocked_id=user.id)
        )

    assert isinstance(excinfo.value.driver_exception, CheckViolationError)
    assert (
        excinfo.value.driver_exception.constraint_name
        == "ck_user_blocks_self_block_guard"
    )
