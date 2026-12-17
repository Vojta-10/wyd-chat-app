import logging
from collections.abc import AsyncGenerator
from typing import Annotated
from uuid import UUID

from fastapi import Cookie, Depends, Request
from fastapi.exceptions import HTTPException
from fastapi.security import APIKeyHeader
from limits.aio.strategies import MovingWindowRateLimiter
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.constants import (
    ACCESS_COOKIE_NAME,
    BLOCK_USER_LIMITS,
    CREATE_POST_IP_LIMIT,
    CREATE_POST_USER_LIMITS,
    CSRF_HEADER_NAME,
    LIKE_USER_LIMITS,
    LOGIN_EMAIL_IP_LIMITS,
    LOGIN_EMAIL_LIMIT,
    LOGIN_IP_LIMIT,
    PUBLIC_READ_IP_LIMIT,
    PUBLIC_READ_USER_LIMIT,
    REFRESH_IP_LIMIT,
    REGISTER_IP_LIMIT,
)
from app.core.exceptions import (
    InactiveAccount,
    InvalidToken,
)
from app.models.user import User
from app.schemas.user import UserLogin
from app.services.auth import get_user_session_id_from_access_token
from app.utils.ip_rule import get_valid_client_ip
from app.utils.rate_limit_helpers import (
    rate_limit_hit_raise_if_too_many,
    rate_limit_test_raise_hit,
)
from app.utils.rate_limit_keys import (
    email_identifier,
    email_ip_identifiers,
    ip_identifier,
)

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


async def get_valid_client_ip_dep(
    request: Request, settings: GetSettingsDep
) -> str | None:
    return get_valid_client_ip(request, settings, dependencies_logger)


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


async def login_rate_limit(request: Request, payload: UserLogin, ip: GetIpDep) -> None:
    rate_limiter: MovingWindowRateLimiter = request.app.state.rate_limiter
    await rate_limit_test_raise_hit(
        rate_limiter,
        (LOGIN_EMAIL_IP_LIMITS, email_ip_identifiers(payload.email, ip)),
        (LOGIN_IP_LIMIT, (ip_identifier(ip),)),
        (LOGIN_EMAIL_LIMIT, (email_identifier(payload.email),)),
    )


async def register_rate_limit(request: Request, ip: GetIpDep) -> None:
    rate_limiter: MovingWindowRateLimiter = request.app.state.rate_limiter
    identifier_key_ip = ip_identifier(ip)
    await rate_limit_hit_raise_if_too_many(
        rate_limiter, REGISTER_IP_LIMIT, identifier_key_ip
    )


async def refresh_rate_limit(request: Request, ip: GetIpDep) -> None:
    rate_limiter: MovingWindowRateLimiter = request.app.state.rate_limiter
    identifier_key_ip = ip_identifier(ip)
    await rate_limit_hit_raise_if_too_many(
        rate_limiter, REFRESH_IP_LIMIT, identifier_key_ip
    )


async def create_post_rate_limits(
    request: Request, user: GetCurrentUserDep, ip: GetIpDep
) -> None:
    rate_limiter: MovingWindowRateLimiter = request.app.state.rate_limiter
    await rate_limit_test_raise_hit(
        rate_limiter,
        (
            CREATE_POST_USER_LIMITS,
            (
                str(
                    user.id,
                ),
            ),
        ),
        (CREATE_POST_IP_LIMIT, (ip_identifier(ip),)),
    )


async def like_rate_limits(request: Request, user: GetCurrentUserDep) -> None:
    rate_limiter: MovingWindowRateLimiter = request.app.state.rate_limiter
    await rate_limit_test_raise_hit(rate_limiter, (LIKE_USER_LIMITS, (str(user.id),)))


async def block_rate_limits(request: Request, user: GetCurrentUserDep) -> None:
    rate_limiter: MovingWindowRateLimiter = request.app.state.rate_limiter
    await rate_limit_test_raise_hit(rate_limiter, (BLOCK_USER_LIMITS, (str(user.id),)))


async def read_rate_limit(
    request: Request, user: GetCurrentUserOptionalDep, ip: GetIpDep
) -> None:
    rate_limiter: MovingWindowRateLimiter = request.app.state.rate_limiter
    if user is None:
        await rate_limit_hit_raise_if_too_many(
            rate_limiter, PUBLIC_READ_IP_LIMIT, ip_identifier(ip)
        )
    else:
        await rate_limit_hit_raise_if_too_many(
            rate_limiter, PUBLIC_READ_USER_LIMIT, str(user.id)
        )


type GetCurrentUserDep = Annotated[User, Depends(get_current_user)]
type GetCurrentSessionIdDep = Annotated[UUID, Depends(get_current_session_id)]
type GetCurrentUserOptionalDep = Annotated[
    User | None, Depends(get_current_user_optional)
]
type GetIpDep = Annotated[str | None, Depends(get_valid_client_ip_dep)]
type LoginRatelimitDep = Annotated[None, Depends(login_rate_limit)]
type RefreshRatelimitDep = Annotated[None, Depends(refresh_rate_limit)]
type RegisterRatelimitDep = Annotated[None, Depends(register_rate_limit)]
type CreatePostRatelimitDep = Annotated[None, Depends(create_post_rate_limits)]
type LikeRatelimitDep = Annotated[None, Depends(like_rate_limits)]
type BlockRatelimitDep = Annotated[None, Depends(block_rate_limits)]
type ReadRatelimitDep = Annotated[None, Depends(read_rate_limit)]
