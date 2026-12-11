from collections.abc import AsyncGenerator
from typing import Annotated
from uuid import UUID

from fastapi import Cookie, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.constants import ACCESS_COOKIE_NAME
from app.core.exceptions import InactiveAccount, InvalidToken
from app.models.user import User
from app.services.auth import get_user_session_id_from_access_token
from app.utils.validations import parse_ip_address


async def get_db_session(request: Request) -> AsyncGenerator[AsyncSession]:
    session = request.app.state.session_factory()
    try:
        yield session
        await session.commit()
    except Exception:
        await session.rollback()
        raise
    finally:
        await session.close()


SessionDep = Annotated[AsyncSession, Depends(get_db_session, scope="function")]

GetSettingsDep = Annotated[Settings, Depends(get_settings)]
type GetAccessToken = Annotated[str | None, Cookie(alias=ACCESS_COOKIE_NAME)]


async def get_valid_client_ip(
    request: Request,
) -> str | None:
    if request.client is None:
        return None
    return parse_ip_address(request.client.host)


async def get_current_user(
    user_info: GetSessionIdUserFromTokenDep,
) -> User:
    user, _ = user_info
    return user


async def get_current_session_id(
    user_info: GetSessionIdUserFromTokenDep,
) -> UUID:
    _, session_id = user_info
    return session_id


async def get_session_id_user_from_token_dep(
    session: SessionDep, settings: GetSettingsDep, token: GetAccessToken = None
) -> tuple[User, UUID]:
    return await get_user_session_id_from_access_token(session, settings, token)


type GetSessionIdUserFromTokenDep = Annotated[
    tuple[User, UUID], Depends(get_session_id_user_from_token_dep)
]


async def get_current_user_optional(
    session: SessionDep,
    settings: GetSettingsDep,
    token: Annotated[str | None, Cookie(alias=ACCESS_COOKIE_NAME)] = None,
) -> User | None:
    if token is None:
        return None
    try:
        user, _ = await get_user_session_id_from_access_token(session, settings, token)
    except InvalidToken, InactiveAccount:
        return None
    return user


type GetCurrentUserDep = Annotated[User, Depends(get_current_user)]
type GetCurrentSessionIdDep = Annotated[UUID, Depends(get_current_session_id)]
type GetCurrentUserOptionalDep = Annotated[
    User | None, Depends(get_current_user_optional)
]
type GetIpDep = Annotated[str | None, Depends(get_valid_client_ip)]
