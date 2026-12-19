from collections.abc import Callable, Coroutine, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from hashlib import sha1
from typing import Any, Protocol
from uuid import UUID, uuid4

from httpx import AsyncClient, Request, Response
from jwt import encode
from limits import RateLimitItem
from limits.aio.strategies import MovingWindowRateLimiter
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.constants import (
    ACCESS_TOKEN_AUDIENCE,
    CSRF_HEADER_NAME,
    ISSUER,
    SESSION_ABSOLUTE_LIFETIME,
    SESSION_IDLE_TIMEOUT,
)
from app.core.security import JWT_ENCODING_ALGORITHM
from app.models.post_like import PostLike
from app.models.session import TokenSession
from app.models.user_block import UserBlock
from app.schemas.post import PostPublic

TEST_PASSWORD = "secret123123"
HIBP_HASH_RETURN = "2d2cca8d25206dc8a50491bd085b416bb80:5"
PWD = "password1233"
PWD_HASH = sha1(PWD.encode(), usedforsecurity=False)
hibp_response = f"{PWD_HASH.hexdigest()}:5"

# httpx's json= can't encode it: send json.dumps(payload) as content instead.
LONE_SURROGATE = "\ud800"
JSON_HEADERS = {"Content-Type": "application/json"}

type PostFactory = Callable[[UserResponse], Coroutine[Any, Any, PostPublic]]
type SessionFactory = async_sessionmaker[AsyncSession]
type PostType = tuple[PostPublic, UserResponse]


def default_handler(request: Request) -> Response:
    return Response(
        status_code=200,
        text=(HIBP_HASH_RETURN),
    )


def recording_handler(requests: list[Request]) -> Callable[[Request], Response]:
    def handler(request: Request) -> Response:
        requests.append(request)
        return default_handler(request)

    return handler


@dataclass
class UserResponse:
    username: str
    id: UUID
    client: AsyncClient


class LoginUser(Protocol):
    async def __call__(
        self,
        *,
        username: str,
        password: str = TEST_PASSWORD,
        email: str,
        client_host: str | None = None,
    ) -> UserResponse: ...


# Any non-empty value passes the CSRF check.
CSRF_HEADERS = {CSRF_HEADER_NAME: "1"}


class ClientFactory(Protocol):
    def __call__(
        self, *, client_host: str = "127.0.0.1", csrf_header: bool = True
    ) -> AsyncClient: ...


class HIBPClientFactory(Protocol):
    def __call__(
        self, *, handler: Callable[[Request], Response] = default_handler
    ) -> AsyncClient: ...


async def get_like_count(post_id: UUID, session: AsyncSession) -> int:
    like_count = await session.scalar(
        select(func.count(PostLike.post_id)).where(PostLike.post_id == post_id)
    )
    assert like_count is not None
    return like_count


async def get_block_rows(session: AsyncSession) -> Sequence[tuple[UUID, UUID]]:
    return (
        await session.execute(select(UserBlock.blocker_id, UserBlock.blocked_id))
    ).all()


async def create_token_session(
    session: AsyncSession, user_id: UUID, **overrides: Any
) -> str:
    """Insert a session directly, so it also works for users that can't log in."""
    now = datetime.now(UTC)
    token_session = TokenSession(
        **{
            "user_id": user_id,
            "slide_timeout_deadline": now + SESSION_IDLE_TIMEOUT,
            "absolute_expiry": now + SESSION_ABSOLUTE_LIFETIME,
            **overrides,
        }
    )
    session.add(token_session)
    await session.flush()
    return str(token_session.family_id)


def create_access_token_test_tool(
    *,
    user_id: str,
    sid: str,
    iss: str = ISSUER,
    aud: str = ACCESS_TOKEN_AUDIENCE,
    iat: datetime | None = None,
    exp: datetime | None = None,
    jti: str | None = None,
    jwt_secret: str | None = None,
    jwt_encoding_algorithm: str = JWT_ENCODING_ALGORITHM,
    claims_to_delete: list[str] | None = None,
) -> str:
    claims_to_delete = [] if claims_to_delete is None else claims_to_delete
    iat = datetime.now(UTC) if iat is None else iat
    exp = (
        datetime.now(UTC) + timedelta(minutes=get_settings().JWT_ACCESS_TOKEN_LIFETIME)
        if exp is None
        else exp
    )
    jti = str(uuid4()) if jti is None else jti
    jwt_secret = (
        get_settings().JWT_SECRET.get_secret_value()
        if jwt_secret is None
        else jwt_secret
    )

    jwt_body = {
        "sub": user_id,
        "iss": iss,
        "aud": aud,
        "iat": iat,
        "exp": exp,
        "jti": jti,
        "sid": sid,
    }
    for attr in claims_to_delete:
        jwt_body.pop(attr)
    # PyJWT requires key=None for alg "none".
    key = None if jwt_encoding_algorithm == "none" else jwt_secret
    jwt_token = encode(
        payload=jwt_body,
        key=key,
        algorithm=jwt_encoding_algorithm,
    )
    return jwt_token


async def fill(
    rate_limiter: MovingWindowRateLimiter, limit: RateLimitItem, *identifiers: str
) -> None:
    for _ in range(limit.amount):
        assert await rate_limiter.hit(limit, *identifiers)
