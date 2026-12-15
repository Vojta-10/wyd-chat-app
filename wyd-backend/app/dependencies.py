import logging
from collections.abc import AsyncGenerator
from typing import Annotated
from uuid import UUID

from fastapi import Cookie, Depends, Request
from fastapi.exceptions import HTTPException
from fastapi.security import APIKeyHeader
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.constants import ACCESS_COOKIE_NAME, CSRF_HEADER_NAME, IP_HEADER_NAME
from app.core.exceptions import GenericServerError, InactiveAccount, InvalidToken
from app.models.user import User
from app.services.auth import get_user_session_id_from_access_token
from app.utils.validations import parse_ip_address

header_schema = APIKeyHeader(
    name=CSRF_HEADER_NAME,
    description="A custom request header, for csrf protection. Forces a preflight on every unsafe route.",  # noqa: E501
    auto_error=False,
)


dependencies_logger = logging.getLogger(__name__)

SAFE_METHODS = ["GET", "HEAD", "OPTIONS", "TRACE"]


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


async def get_valid_client_ip(request: Request, settings: GetSettingsDep) -> str | None:
    if settings.ENVIRONMENT == "prod":
        ip = request.headers.get(IP_HEADER_NAME)
        if not ip or parse_ip_address(ip) is None:
            dependencies_logger.error(
                msg=f"{IP_HEADER_NAME} in prod came invalid, missing IP"
            )
            raise GenericServerError()
        return parse_ip_address(ip)
    else:
        if request.client is None:
            return None
        else:
            ip = request.client.host
        return parse_ip_address(ip)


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


async def csrf_custom_header_validation(
    request: Request, csrf_header: Annotated[str | None, Depends(header_schema)] = None
) -> None:
    if request.method not in SAFE_METHODS and csrf_header is None:
        raise HTTPException(status_code=403, detail=f"{CSRF_HEADER_NAME} not present")


type GetCurrentUserDep = Annotated[User, Depends(get_current_user)]
type GetCurrentSessionIdDep = Annotated[UUID, Depends(get_current_session_id)]
type GetCurrentUserOptionalDep = Annotated[
    User | None, Depends(get_current_user_optional)
]
type GetIpDep = Annotated[str | None, Depends(get_valid_client_ip)]
