import logging
import time
from collections.abc import AsyncGenerator
from typing import Annotated
from uuid import UUID

from fastapi import Cookie, Depends, Request
from fastapi.exceptions import HTTPException
from fastapi.security import APIKeyHeader
from limits import RateLimitItem
from limits.aio.strategies import MovingWindowRateLimiter
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.constants import (
    ACCESS_COOKIE_NAME,
    CSRF_HEADER_NAME,
    IP_HEADER_NAME,
    LOGIN_EMAIL_IP_LIMITS,
    LOGIN_EMAIL_LIMIT,
    LOGIN_IP_LIMIT,
    REFRESH_IP_LIMIT,
    REGISTER_IP_LIMIT,
)
from app.core.exceptions import (
    GenericServerError,
    InactiveAccount,
    InvalidToken,
    TooManyRequests,
)
from app.models.user import User
from app.schemas.user import UserLogin
from app.services.auth import get_user_session_id_from_access_token
from app.utils.rate_limit_helpers import rate_limit_hit_raise_if_too_many
from app.utils.rate_limit_keys import email_identifier, ip_identifier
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


async def login_rate_limit(request: Request, payload: UserLogin, ip: GetIpDep) -> None:
    rate_limiter: MovingWindowRateLimiter = request.app.state.rate_limiter
    identifier_key_ip = ip_identifier(ip)
    identifier_key_email = email_identifier(payload.email)
    exceeded = False
    max_timeout: float = 0

    async def login_ratelimit_helper(item: RateLimitItem, *identifiers: str) -> None:
        nonlocal max_timeout
        nonlocal exceeded
        if not await rate_limiter.test(item, *identifiers):
            exceeded = True
            timeout = (
                await rate_limiter.get_window_stats(item, *identifiers)
            ).reset_time - time.time()

            max_timeout = max(max_timeout, timeout)

    for limit in LOGIN_EMAIL_IP_LIMITS:
        await login_ratelimit_helper(limit, identifier_key_email, identifier_key_ip)

    await login_ratelimit_helper(LOGIN_IP_LIMIT, identifier_key_ip)

    await login_ratelimit_helper(LOGIN_EMAIL_LIMIT, identifier_key_email)

    if exceeded:
        raise TooManyRequests(max_timeout)

    for limit in LOGIN_EMAIL_IP_LIMITS:
        if not await rate_limiter.hit(limit, identifier_key_email, identifier_key_ip):
            timeout = (
                await rate_limiter.get_window_stats(
                    limit, identifier_key_email, identifier_key_ip
                )
            ).reset_time - time.time()
            raise TooManyRequests(timeout)

    if not await rate_limiter.hit(LOGIN_IP_LIMIT, identifier_key_ip):
        timeout = (
            await rate_limiter.get_window_stats(LOGIN_IP_LIMIT, identifier_key_ip)
        ).reset_time - time.time()
        raise TooManyRequests(timeout)

    if not await rate_limiter.hit(LOGIN_EMAIL_LIMIT, identifier_key_email):
        timeout = (
            await rate_limiter.get_window_stats(LOGIN_EMAIL_LIMIT, identifier_key_email)
        ).reset_time - time.time()
        raise TooManyRequests(timeout)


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


type GetCurrentUserDep = Annotated[User, Depends(get_current_user)]
type GetCurrentSessionIdDep = Annotated[UUID, Depends(get_current_session_id)]
type GetCurrentUserOptionalDep = Annotated[
    User | None, Depends(get_current_user_optional)
]
type GetIpDep = Annotated[str | None, Depends(get_valid_client_ip)]
type LoginRatelimitDep = Annotated[None, Depends(login_rate_limit)]
type RefreshRatelimitDep = Annotated[None, Depends(refresh_rate_limit)]
type RegisterRatelimitDep = Annotated[None, Depends(register_rate_limit)]
