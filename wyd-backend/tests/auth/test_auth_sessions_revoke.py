from datetime import UTC, datetime, timedelta
from uuid import uuid7

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import ACCESS_COOKIE_NAME
from app.models.session import TokenSession
from tests.helpers import (
    ClientFactory,
    LoginUser,
    create_access_token_test_tool,
    create_token_session,
)


async def test_auth_sessions_revoke_other_own_session(
    login: LoginUser, create_client: ClientFactory, session: AsyncSession
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    current_session_id = (
        await session.scalars(
            select(TokenSession.family_id).where(TokenSession.user_id == user.id)
        )
    ).one()
    # a second device of the same user, with its own access token
    other_session_id = await create_token_session(session, user.id)
    other_device = create_client()
    other_device.cookies.set(
        ACCESS_COOKIE_NAME,
        create_access_token_test_tool(user_id=str(user.id), sid=other_session_id),
    )
    assert (await other_device.get("/v1/users/me")).status_code == 200

    response = await user.client.delete(f"/v1/sessions/{other_session_id}")
    assert response.status_code == 204

    revoked_at = (
        await session.execute(
            select(TokenSession.revoked_at).where(
                TokenSession.family_id == other_session_id
            )
        )
    ).scalar_one()
    assert revoked_at is not None

    sessions = await user.client.get("/v1/sessions/")
    assert [s["session_id"] for s in sessions.json()] == [str(current_session_id)]

    # the revoked device is out, the device that revoked it is not
    assert (await other_device.get("/v1/users/me")).status_code == 401
    assert (await user.client.get("/v1/users/me")).status_code == 200


async def test_auth_sessions_revoke_current_session_logs_out(
    login: LoginUser, session: AsyncSession
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    current_session_id = (
        await session.scalars(
            select(TokenSession.family_id).where(TokenSession.user_id == user.id)
        )
    ).one()

    response = await user.client.delete(f"/v1/sessions/{current_session_id}")
    assert response.status_code == 204

    assert (await user.client.get("/v1/users/me")).status_code == 401


async def test_auth_sessions_revoke_already_revoked_404_keeps_revoked_at(
    login: LoginUser, session: AsyncSession
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    first_revoked_at = datetime.now(UTC) - timedelta(days=1)
    revoked_session_id = await create_token_session(
        session, user.id, revoked_at=first_revoked_at
    )

    response = await user.client.delete(f"/v1/sessions/{revoked_session_id}")
    assert response.status_code == 404
    assert response.json() == {"detail": "Session not found"}

    # the original revoke time is evidence and must not be overwritten
    revoked_at = (
        await session.execute(
            select(TokenSession.revoked_at).where(
                TokenSession.family_id == revoked_session_id
            )
        )
    ).scalar_one()
    assert revoked_at == first_revoked_at


async def test_auth_sessions_revoke_not_logged_in(
    create_client: ClientFactory,
) -> None:
    client = create_client()

    response = await client.delete(f"/v1/sessions/{uuid7()}")
    assert response.status_code == 401


async def test_auth_sessions_revoke_user_b_cant_revoke_user_a_session(
    login: LoginUser, session: AsyncSession
) -> None:
    user_a = await login(username="vojta123", email="vojta123@example.com")
    user_a_session = (
        await session.scalars(
            select(TokenSession.family_id).where(TokenSession.user_id == user_a.id)
        )
    ).one()
    user_b = await login(username="vojta321", email="vojta321@example.com")

    response = await user_b.client.delete(f"/v1/sessions/{user_a_session}")
    assert response.status_code == 404
    assert response.json()["detail"] == "Session not found"

    still_alive = await user_a.client.get("/v1/users/me")
    assert still_alive.status_code == 200

    random_uuid = await user_b.client.delete(f"/v1/sessions/{uuid7()}")
    assert random_uuid.status_code == 404
    assert random_uuid.json() == response.json()


async def test_auth_sessions_revoke_invalid_session_id_422(login: LoginUser) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")

    response = await user.client.delete("/v1/sessions/not-a-uuid")
    assert response.status_code == 422
