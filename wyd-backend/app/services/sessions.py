from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import SessionNotFoundError
from app.models.user import User
from app.repositories.token_session import (
    get_all_users_active_sessions,
    revoke_token_session,
)
from app.schemas.session import SessionPublic


async def get_users_sessions_service(
    session: AsyncSession, user: User, session_id: UUID
) -> list[SessionPublic]:
    now = datetime.now(UTC)
    sessions_list = await get_all_users_active_sessions(session, user.id, now)
    formatted_sessions_list: list[SessionPublic] = []

    for token_session in sessions_list:
        formatted_response = SessionPublic.model_validate(
            {
                "session_id": token_session.family_id,
                "ip": token_session.ip,
                "user_agent": token_session.user_agent,
                "last_used": token_session.last_used_at,
                "current": session_id == token_session.family_id,
            }
        )
        formatted_sessions_list.append(formatted_response)
    return formatted_sessions_list


async def revoke_session_by_session_id(
    session: AsyncSession, user: User, session_id: UUID
) -> None:
    now = datetime.now(UTC)
    token_session = await revoke_token_session(session, session_id, user.id, now)
    if token_session is None:
        raise SessionNotFoundError()
