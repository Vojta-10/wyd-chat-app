from uuid import UUID

from fastapi import APIRouter, status

from app.dependencies import (
    GetCurrentSessionIdDep,
    GetCurrentUserDep,
    SessionDep,
)
from app.schemas.session import SessionPublic
from app.services.sessions import (
    get_users_sessions_service,
    revoke_session_by_session_id,
)

sessions_router = APIRouter(tags=["sessions"])


@sessions_router.get(
    "/", status_code=status.HTTP_200_OK, response_model=list[SessionPublic]
)
async def get_users_sessions(
    session: SessionDep, user: GetCurrentUserDep, session_id: GetCurrentSessionIdDep
) -> list[SessionPublic]:
    return await get_users_sessions_service(session, user, session_id)


@sessions_router.delete(
    "/{session_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def revoke_users_session(
    session: SessionDep,
    user: GetCurrentUserDep,
    session_id: UUID,
) -> None:
    await revoke_session_by_session_id(session, user, session_id)
