from collections.abc import Sequence
from datetime import datetime
from typing import Any
from uuid import UUID

from asyncpg import ForeignKeyViolationError  # type: ignore[import-untyped]
from sqlalchemy import (
    Row,
    Select,
    and_,
    delete,
    exists,
    func,
    or_,
    select,
)
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.exc import StaleDataError

from app.core.exceptions import DisallowedUpdateField
from app.models.post import Post
from app.models.post_like import PostLike
from app.models.user import User
from app.models.user_block import UserBlock
from app.models.user_profile import UserProfile

type PostRow = Row[UUID, str, int, datetime, datetime, str, str | None, str, str, bool]
type PostSelect = Select[
    UUID, str, int, datetime, datetime, str, str | None, str, str, bool
]

type PostsFeed = Sequence[
    Row[UUID, str, int, datetime, datetime, str, str | None, str, str, bool]
]
POST_UPDATEABLE_COLUMN_SET: frozenset[str] = frozenset(["description"])


def get_sql_stmt_post_info(
    user_id: UUID | None,
) -> PostSelect:
    exists_subq1 = (
        select(UserBlock.blocker_id)
        .where(Post.user_id == UserBlock.blocker_id, UserBlock.blocked_id == user_id)
        .exists()
    )
    exists_subq2 = (
        select(UserBlock.blocked_id)
        .where(Post.user_id == UserBlock.blocked_id, UserBlock.blocker_id == user_id)
        .exists()
    )
    stmt = (
        select(
            Post.id,
            Post.description,
            Post.like_count,
            Post.created_at,
            Post.updated_at,
            User.username,
            UserProfile.accent_color,
            func.coalesce(UserProfile.pronouns, "").label("pronouns"),
            func.coalesce(UserProfile.display_name, User.username).label(
                "display_name"
            ),
            exists()
            .where(and_(PostLike.post_id == Post.id, PostLike.user_id == user_id))
            .label("is_liked"),
        )
        .join(Post.user)
        .outerjoin(User.user_profile)
        .where(User.is_active)
        .where(~exists_subq1, ~exists_subq2)
    )

    visibility = func.coalesce(UserProfile.visibility, "everybody")

    if user_id is None:
        stmt = stmt.where(visibility == "everybody")
    else:
        stmt = stmt.where(
            or_(
                visibility != "nobody",
                UserProfile.user_id == user_id,
            )
        )
    return stmt


async def get_feed(
    session: AsyncSession,
    user_id: UUID | None,
    cursor: UUID | None,
    page_size: int = 20,
    target_user_id: UUID | None = None,
) -> PostsFeed:
    stmt = get_sql_stmt_post_info(user_id)
    if target_user_id is not None:
        stmt = stmt.where(Post.user_id == target_user_id)
    if cursor is not None:
        stmt = stmt.where(Post.id < cursor)
    stmt = stmt.order_by(Post.id.desc()).limit(page_size + 1)
    result = await session.execute(stmt)
    return result.all()


async def get_post_by_id(session: AsyncSession, post_id: UUID) -> Post | None:
    post = await session.scalar(
        select(Post).where(Post.id == post_id, User.is_active).join(Post.user)
    )
    return post


async def get_post_by_id_full_user_info(
    session: AsyncSession, post_id: UUID, user_id: UUID | None = None
) -> PostRow | None:
    stmt = get_sql_stmt_post_info(user_id).where(Post.id == post_id)
    result = await session.execute(stmt)
    return result.first()


async def create_post(session: AsyncSession, user_id: UUID, description: str) -> Post:
    new_post = Post(user_id=user_id, description=description)
    session.add(new_post)
    await session.flush()
    return new_post


async def delete_post(session: AsyncSession, post: Post) -> None:
    await session.delete(post)
    await session.flush()


async def patch_post(
    session: AsyncSession, post: Post, payload: dict[str, Any]
) -> Post | None:
    for key in payload:
        if key not in POST_UPDATEABLE_COLUMN_SET:
            raise DisallowedUpdateField(field=key)
    for key, value in payload.items():
        setattr(post, key, value)
    try:
        await session.flush()
    except StaleDataError:
        return None
    return post


async def like_post(session: AsyncSession, post_id: UUID, user_id: UUID) -> None:
    stmt = (
        insert(PostLike)
        .values(post_id=post_id, user_id=user_id)
        .on_conflict_do_nothing(index_elements=[PostLike.post_id, PostLike.user_id])
    )
    try:
        async with session.begin_nested():
            await session.execute(stmt)
    except IntegrityError as e:
        if not isinstance(e.driver_exception, ForeignKeyViolationError):
            raise

        if e.driver_exception.constraint_name != "fk_post_likes_post_id_posts":
            raise


async def unlike_post(session: AsyncSession, post_id: UUID, user_id: UUID) -> None:
    stmt = delete(PostLike).where(
        PostLike.user_id == user_id, PostLike.post_id == post_id
    )
    await session.execute(stmt)


async def can_user_a_view_user_b_post(
    session: AsyncSession, a_id: UUID, b_id: UUID
) -> User | None:
    # outer join + COALESCE: same rule as get_sql_stmt_post_info, so an author
    # without a profile row counts as "everybody" here too
    visibility = func.coalesce(UserProfile.visibility, "everybody")
    stmt = (
        select(User)
        .outerjoin(User.user_profile)
        .where(User.id == b_id, User.is_active)
        .where(or_(visibility != "nobody", User.id == a_id))
    )
    return (await session.execute(stmt)).scalar_one_or_none()
