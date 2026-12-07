from collections.abc import Callable, Coroutine, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol
from uuid import UUID, uuid4

from httpx import AsyncClient
from jwt import encode
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.constants import ACCESS_TOKEN_AUDIENCE, ISSUER
from app.core.security import JWT_ENCODING_ALGORITHM
from app.models.post_like import PostLike
from app.models.user_block import UserBlock
from app.schemas.post import PostPublic

TEST_PASSWORD = "secret123123"

type ClientFactory = Callable[[], AsyncClient]
type PostFactory = Callable[[UserResponse], Coroutine[Any, Any, PostPublic]]
type SessionFactory = async_sessionmaker[AsyncSession]
type PostType = tuple[PostPublic, UserResponse]


@dataclass
class UserResponse:
    username: str
    id: UUID
    client: AsyncClient


class LoginUser(Protocol):
    async def __call__(
        self, *, username: str, password: str = TEST_PASSWORD, email: str
    ) -> UserResponse: ...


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


def create_access_token_test_tool(
    *,
    user_id: str,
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
    }
    for attr in claims_to_delete:
        jwt_body.pop(attr)
    # jwt_secret=None means "use the real secret", so an unsigned token can't be
    # requested through it. PyJWT requires key=None for alg "none".
    key = None if jwt_encoding_algorithm == "none" else jwt_secret
    jwt_token = encode(
        payload=jwt_body,
        key=key,
        algorithm=jwt_encoding_algorithm,
    )
    return jwt_token
