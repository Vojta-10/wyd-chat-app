from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request, status

from app.dependencies import (
    BlockRatelimitDep,
    GetCurrentUserDep,
    GetCurrentUserOptionalDep,
    ReadRatelimitDep,
    SessionDep,
)
from app.models.user import User
from app.models.user_profile import UserProfile
from app.schemas.post import PostPaginationOutput
from app.schemas.user import (
    UserPatch,
    UserPublic,
    UserSelf,
    username_constraint,
)
from app.schemas.user_profile import UserProfilePatch, UserProfileSelfBase
from app.services.posts import get_format_feed
from app.services.user_profiles import update_user_profile
from app.services.users import (
    block_user_service,
    delete_block_service,
    get_public_profile,
    update_user_fields,
)

users_router = APIRouter(tags=["users"])


@users_router.get("/me", response_model=UserSelf)
async def get_me(current_user: GetCurrentUserDep) -> User:
    return current_user


@users_router.get(
    "/{username}", status_code=status.HTTP_200_OK, response_model=UserPublic
)
async def get_user_by_username(
    session: SessionDep,
    username: Annotated[str, username_constraint],
    user: GetCurrentUserOptionalDep,
    _: ReadRatelimitDep,
) -> User:
    return await get_public_profile(session, username, user)


@users_router.patch("/me", status_code=status.HTTP_200_OK, response_model=UserSelf)
async def update_me(
    request: Request, session: SessionDep, user: GetCurrentUserDep, payload: UserPatch
) -> User:
    excluded_payload = payload.model_dump(exclude_unset=True)
    return await update_user_fields(
        session, request.app.state.rate_limiter, user, excluded_payload
    )


@users_router.patch(
    "/me/profile", status_code=status.HTTP_200_OK, response_model=UserProfileSelfBase
)
async def update_me_profile(
    session: SessionDep, user: GetCurrentUserDep, payload: UserProfilePatch
) -> UserProfile:
    excluded_payload = payload.model_dump(exclude_unset=True)
    return await update_user_profile(session, user, excluded_payload)


@users_router.get(
    "/{username}/posts",
    status_code=status.HTTP_200_OK,
    response_model=PostPaginationOutput,
)
async def get_users_posts(
    session: SessionDep,
    username: Annotated[str, username_constraint],
    user: GetCurrentUserOptionalDep,
    _: ReadRatelimitDep,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: UUID | None = None,
) -> PostPaginationOutput:
    return await get_format_feed(session, user, page_size, cursor, username)


@users_router.put("/{username}/block", status_code=status.HTTP_204_NO_CONTENT)
async def block_user(
    session: SessionDep,
    user: GetCurrentUserDep,
    username: Annotated[str, username_constraint],
    _: BlockRatelimitDep,
) -> None:
    await block_user_service(session, user, username)


@users_router.delete("/{username}/block", status_code=status.HTTP_204_NO_CONTENT)
async def unblock_user(
    session: SessionDep,
    user: GetCurrentUserDep,
    username: Annotated[str, username_constraint],
    _: BlockRatelimitDep,
) -> None:
    await delete_block_service(session, user, username)
