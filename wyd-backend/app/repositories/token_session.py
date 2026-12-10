from datetime import datetime
from uuid import UUID

from sqlalchemy import Row, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.session import TokenSession


async def create_new_token_session(
    session: AsyncSession,
    user_id: UUID,
    ip: str | None,
    user_agent: str | None,
    slide_timeout_deadline: datetime,
    absolute_expiry: datetime,
) -> UUID:
    new_session = TokenSession(
        user_id=user_id,
        ip=ip,
        user_agent=user_agent,
        slide_timeout_deadline=slide_timeout_deadline,
        absolute_expiry=absolute_expiry,
    )
    session.add(new_session)
    await session.flush()
    return new_session.family_id


async def check_token_session_active(
    session: AsyncSession, session_id: UUID, now: datetime
) -> Row[TokenSession] | None:
    row = (
        await session.execute(
            select(TokenSession).where(
                TokenSession.family_id == session_id,
                TokenSession.revoked_at.is_(None),
                TokenSession.absolute_expiry > now,
                TokenSession.slide_timeout_deadline > now,
            )
        )
    ).one_or_none()

    return row


async def revoke_users_every_session(
    session: AsyncSession, user_id: UUID, now: datetime
) -> None:
    await session.execute(
        update(TokenSession)
        .where(TokenSession.user_id == user_id, TokenSession.revoked_at.is_(None))
        .values(revoked_at=now)
    )
