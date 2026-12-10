from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Row, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.refresh_token import RefreshToken
from app.models.session import TokenSession


async def get_session_from_refresh_token(
    session: AsyncSession, hashed_refresh_token: str
) -> Row[datetime | None, TokenSession] | None:
    token_session = (
        await session.execute(
            select(RefreshToken.replaced_at, TokenSession).where(
                RefreshToken.token_hash == hashed_refresh_token,
                RefreshToken.session_id == TokenSession.family_id,
            )
        )
    ).one_or_none()
    return token_session


async def revoke_refresh_token_session_commits(
    session: AsyncSession, session_id: UUID, now: datetime
) -> None:
    await session.execute(
        update(TokenSession)
        .where(TokenSession.family_id == session_id, TokenSession.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    await session.commit()


async def update_replaced_at_refresh_token(
    session: AsyncSession, token_hash: str, now: datetime
) -> Row[*tuple[Any, ...]] | None:
    token_update = (
        await session.execute(
            update(RefreshToken)
            .where(
                RefreshToken.token_hash == token_hash,
                RefreshToken.replaced_at.is_(None),
            )
            .values(replaced_at=now)
            .returning(RefreshToken)
        )
    ).one_or_none()

    return token_update


async def insert_new_refresh_token(
    session: AsyncSession, session_id: UUID, token_hash: str
) -> None:
    new_refresh_token = RefreshToken(session_id=session_id, token_hash=token_hash)
    session.add(new_refresh_token)
    await session.flush()


async def update_slide_timeout_deadline(
    session: AsyncSession, session_id: UUID, new_deadline: datetime, now: datetime
) -> None:
    await session.execute(
        update(TokenSession)
        .where(TokenSession.family_id == session_id)
        .values(slide_timeout_deadline=new_deadline, last_used_at=now)
    )
