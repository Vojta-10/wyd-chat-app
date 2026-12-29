from datetime import UTC, datetime, timedelta
from uuid import UUID

from httpx import AsyncClient
from limits.aio.strategies import MovingWindowRateLimiter
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.hibp import hibp_lookup
from app.core.config import Settings
from app.core.constants import (
    DUMMY_HASH_PASSWORD,
    LOGIN_EMAIL_IP_LIMITS,
    REFRESH_SESSION_LIMIT,
    SESSION_ABSOLUTE_LIFETIME,
    SESSION_IDLE_TIMEOUT,
    USER_AGENT_MAX_LENGTH,
)
from app.core.exceptions import (
    InactiveAccount,
    InvalidCredentials,
    InvalidToken,
)
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_access_token,
    hash_password,
    hash_refresh_token,
    needs_rehash,
    verify_password,
)
from app.models.user import User
from app.repositories.refresh_token import (
    get_session_from_refresh_token,
    insert_new_refresh_token,
    revoke_refresh_token_session_commits,
    update_replaced_at_refresh_token,
    update_slide_timeout_deadline,
)
from app.repositories.token_session import (
    check_token_session_active,
    create_new_token_session,
    revoke_token_session,
    revoke_users_every_session,
)
from app.repositories.user import (
    create_user,
    get_user_by_email,
    get_user_by_id,
    update_user_hash,
)
from app.schemas.user import UserCreate, UserLogin
from app.utils.rate_limit_helpers import rate_limit_hit_raise_if_too_many
from app.utils.rate_limit_keys import email_ip_identifiers


async def register_account(
    client: AsyncClient, session: AsyncSession, payload: UserCreate
) -> User:
    await hibp_lookup(client, payload.password)
    hashed_password: str = await hash_password(payload.password.get_secret_value())
    return await create_user(
        session,
        SecretStr(hashed_password),
        username=payload.username,
        email=payload.email,
    )


async def login_account(
    session: AsyncSession,
    rate_limiter: MovingWindowRateLimiter,
    payload: UserLogin,
    jwt_token_lifetime: int,
    jwt_secret: SecretStr,
    ip: str | None,
    user_agent: str | None,
    refresh_token: str | None,
) -> tuple[User, str, str]:
    user = await get_user_by_email(session, payload.email)
    if user is None:
        await hash_password(DUMMY_HASH_PASSWORD)
        raise InvalidCredentials()

    if not await verify_password(
        user.hashed_password, payload.password.get_secret_value()
    ):
        raise InvalidCredentials()

    if not user.is_active:
        raise InactiveAccount()

    if needs_rehash(user.hashed_password):
        new_hash: str = await hash_password(payload.password.get_secret_value())
        await update_user_hash(session, user, new_hash)

    now = datetime.now(UTC)
    if refresh_token is not None:
        previous_session = await get_session_from_refresh_token(
            session, hash_refresh_token(refresh_token)
        )
        if previous_session is not None:
            _, token_session = previous_session
            await revoke_token_session(session, token_session.family_id, user.id, now)
    truncated_user_agent = user_agent
    if truncated_user_agent is not None:
        truncated_user_agent = truncated_user_agent[:USER_AGENT_MAX_LENGTH]
    session_id = await create_new_token_session(
        session,
        user.id,
        ip,
        truncated_user_agent,
        now + SESSION_IDLE_TIMEOUT,
        now + SESSION_ABSOLUTE_LIFETIME,
    )

    for limit in LOGIN_EMAIL_IP_LIMITS:
        await rate_limiter.clear(limit, *email_ip_identifiers(payload.email, ip))

    raw_refresh_token = create_refresh_token()
    hashed_token = hash_refresh_token(raw_refresh_token)
    await insert_new_refresh_token(session, session_id, hashed_token)
    access_token = create_access_token(
        str(user.id), jwt_token_lifetime, jwt_secret, session_id
    )

    return user, access_token, raw_refresh_token


async def get_user_session_id_from_access_token(
    session: AsyncSession, settings: Settings, token: str | None
) -> tuple[User, UUID]:
    if token is None:
        raise InvalidToken()
    user_id, session_id = decode_access_token(
        token=token, jwt_secret=settings.JWT_SECRET
    )
    user = await get_user_by_id(session, user_id)
    if user is None:
        raise InvalidToken()

    if not user.is_active:
        raise InactiveAccount()
    now = datetime.now(UTC)
    token_session = await check_token_session_active(session, session_id, user.id, now)
    if token_session is None:
        raise InvalidToken()

    return user, token_session.family_id


async def refresh_token_service(
    rate_limiter: MovingWindowRateLimiter,
    session: AsyncSession,
    refresh_token: str | None,
    settings: Settings,
) -> tuple[datetime, str, str, datetime]:
    if refresh_token is None:
        raise InvalidToken()
    hashed_token = hash_refresh_token(refresh_token)
    row = await get_session_from_refresh_token(session, hashed_token)
    if row is None:
        raise InvalidToken()
    replaced_at, token_session = row

    session_identifier = str(token_session.family_id)
    await rate_limit_hit_raise_if_too_many(
        rate_limiter, REFRESH_SESSION_LIMIT, session_identifier
    )

    user_id = token_session.user_id
    user = await get_user_by_id(session, user_id)
    if user is None or not user.is_active:
        raise InactiveAccount()
    now = datetime.now(UTC)
    if (
        token_session.revoked_at is not None
        or token_session.absolute_expiry < now
        or token_session.slide_timeout_deadline < now
    ):
        raise InvalidToken()
    refresh_token_grace_window = settings.REFRESH_TOKEN_GRACE_WINDOW
    if replaced_at is not None and replaced_at >= now - timedelta(
        seconds=refresh_token_grace_window
    ):
        raise InvalidToken()
    if replaced_at is not None and replaced_at < now - timedelta(
        seconds=refresh_token_grace_window
    ):
        await revoke_refresh_token_session_commits(
            session, token_session.family_id, now
        )
        raise InvalidToken()
    rows = await update_replaced_at_refresh_token(session, hashed_token, now)
    if rows is None:
        raise InvalidToken()
    new_refresh_token = create_refresh_token()
    await insert_new_refresh_token(
        session, token_session.family_id, hash_refresh_token(new_refresh_token)
    )
    await update_slide_timeout_deadline(
        session, token_session.family_id, now + SESSION_IDLE_TIMEOUT, now
    )
    new_access_token = create_access_token(
        user_id=str(token_session.user_id),
        jwt_access_token_lifetime=settings.JWT_ACCESS_TOKEN_LIFETIME,
        jwt_secret=settings.JWT_SECRET,
        session_id=token_session.family_id,
    )
    return (token_session.absolute_expiry, new_refresh_token, new_access_token, now)


async def revoke_session(
    session: AsyncSession,
    refresh_token: str | None,
    access_token: str | None,
    settings: Settings,
) -> None:
    if refresh_token is None and access_token is None:
        return

    if refresh_token is not None:
        token_session = await get_session_from_refresh_token(
            session, hash_refresh_token(refresh_token)
        )
    else:
        token_session = None

    if token_session is None:
        if access_token is not None:
            try:
                user_id, session_id = decode_access_token(
                    access_token, settings.JWT_SECRET
                )
                await revoke_token_session(
                    session, session_id, user_id, datetime.now(UTC)
                )
                return
            except InvalidToken:
                return
        else:
            return

    _, sess = token_session

    now = datetime.now(UTC)
    await revoke_refresh_token_session_commits(session, sess.family_id, now)


async def logout_all_devices_revoke_sessions(session: AsyncSession, user: User) -> None:
    now = datetime.now(UTC)
    await revoke_users_every_session(session, user.id, now)
