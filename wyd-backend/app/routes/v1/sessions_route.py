from fastapi import APIRouter, status

from app.dependencies import (
    GetCurrentSessionIdDep,
    GetCurrentUserDep,
    SessionDep,
)
from app.schemas.session import SessionPublic
from app.services.sessions import get_users_sessions_service

sessions_router = APIRouter(tags=["auth"])


@sessions_router.get(
    "/", status_code=status.HTTP_200_OK, response_model=list[SessionPublic]
)
async def get_users_sessions(
    session: SessionDep, user: GetCurrentUserDep, session_id: GetCurrentSessionIdDep
) -> list[SessionPublic]:
    return await get_users_sessions_service(session, user, session_id)
