from typing import Any

from limits.aio.strategies import MovingWindowRateLimiter
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import USERNAME_CHANGE_USER_LIMIT
from app.core.exceptions import BlockSelfError, UserNotFound
from app.models.user import User
from app.repositories.user import (
    block_user,
    delete_likes_both_directions,
    get_user_by_username,
    get_user_by_username_no_profile_join,
    unblock_user,
    update_user,
    user_block_check_both_direction,
)
from app.utils.rate_limit_helpers import rate_limit_hit_raise_if_too_many


async def update_user_fields(
    session: AsyncSession,
    rate_limiter: MovingWindowRateLimiter,
    user: User,
    payload: dict[str, Any],
) -> User:
    if not payload:
        return user
    username_changes = "username" in payload and payload["username"] != user.username
    await update_user(session, user, payload)
    # After the UPDATE, so a taken name doesn't cost the day's slot (a hit can't be
    # undone). Over the limit, the raise rolls the UPDATE back.
    if username_changes:
        await rate_limit_hit_raise_if_too_many(
            rate_limiter, USERNAME_CHANGE_USER_LIMIT, str(user.id)
        )
    return user


async def get_public_profile(
    session: AsyncSession, username: str, user: User | None = None
) -> User:
    target_user = await get_user_by_username(session, username)
    if (
        target_user is None
        or not target_user.is_active
        or (
            user is not None
            and await user_block_check_both_direction(session, user, target_user.id)
        )
    ):
        raise UserNotFound()
    return target_user


async def block_user_service(
    session: AsyncSession, user: User, target_username: str
) -> None:
    if user.username.lower() == target_username.lower():
        raise BlockSelfError()
    target_user = await get_user_by_username_no_profile_join(session, target_username)
    if target_user is None or not target_user.is_active:
        raise UserNotFound()
    await block_user(session, user.id, target_user.id)
    await delete_likes_both_directions(session, user.id, target_user.id)


async def delete_block_service(
    session: AsyncSession, user: User, target_username: str
) -> None:
    target_user = await get_user_by_username_no_profile_join(session, target_username)
    if target_user is None or not target_user.is_active:
        raise UserNotFound()
    await unblock_user(session, user.id, target_user.id)
