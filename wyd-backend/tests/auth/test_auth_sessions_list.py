from datetime import UTC, datetime, timedelta

from pytest import mark
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import SESSION_IDLE_TIMEOUT
from app.models.session import TokenSession
from tests.helpers import ClientFactory, LoginUser, create_token_session


async def test_auth_sessions_list_only_show_live_sessions_correct_current_setting(
    login: LoginUser, session: AsyncSession
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    await login(username="vojta321", email="vojta321@example.com")
    first_session_id = (
        await session.scalars(
            select(TokenSession.family_id).where(TokenSession.user_id == user.id)
        )
    ).one()
    now = datetime.now(UTC)
    second_live_session = await create_token_session(
        session, user.id, last_used_at=(now + timedelta(days=1))
    )
    await create_token_session(session, user.id, revoked_at=(now - timedelta(days=5)))
    await create_token_session(
        session, user.id, absolute_expiry=(now - timedelta(days=5))
    )
    await create_token_session(
        session,
        user.id,
        slide_timeout_deadline=(now - timedelta(days=5)),
    )
    expected_sessions = [second_live_session, str(first_session_id)]

    response = await user.client.get("/v1/sessions/")
    assert response.status_code == 200
    assert [sess["session_id"] for sess in response.json()] == expected_sessions

    for res in response.json():
        if res["session_id"] == str(first_session_id):
            assert res["current"] is True
        else:
            assert res["current"] is False


async def test_auth_sessions_list_not_logged_in(create_client: ClientFactory) -> None:
    client = create_client()

    response = await client.get("/v1/sessions/")
    assert response.status_code == 401


CHROME_ON_MAC = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


# One row per branch of SessionPublic.device: browser + OS, browser only,
# OS only, neither, and no stored user agent at all.
@mark.parametrize(
    "user_agent, expected",
    [
        (CHROME_ON_MAC, "Chrome on Mac OS X"),
        ("curl/8.7.1", "curl"),
        ("Mozilla/5.0 (Windows NT 10.0; Win64; x64)", "Windows"),
        ("not a user agent", "Unknown device"),
        (None, "Unknown device"),
    ],
    ids=["browser-and-os", "browser-only", "os-only", "unparseable", "missing"],
)
async def test_auth_sessions_list_device_formatting(
    login: LoginUser,
    session: AsyncSession,
    user_agent: str | None,
    expected: str,
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    session_id = await create_token_session(session, user.id, user_agent=user_agent)

    response = await user.client.get("/v1/sessions/")
    assert response.status_code == 200

    devices = {s["session_id"]: s["device"] for s in response.json()}
    assert devices[session_id] == expected
    # the raw user agent is excluded from the response
    assert all("user_agent" not in s for s in response.json())


async def test_auth_sessions_list_refresh_moves_last_used_at(
    login: LoginUser, session: AsyncSession
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    backdated = datetime.now(UTC) - timedelta(days=1)
    await session.execute(
        update(TokenSession)
        .where(TokenSession.user_id == user.id)
        .values(last_used_at=backdated)
    )
    before_refresh = datetime.now(UTC)

    refresh = await user.client.post("/v1/auth/refresh")
    assert refresh.status_code == 204

    last_used_at, deadline = (
        await session.execute(
            select(
                TokenSession.last_used_at, TokenSession.slide_timeout_deadline
            ).where(TokenSession.user_id == user.id)
        )
    ).one()
    assert last_used_at >= before_refresh
    # both columns come from the same `now` in one UPDATE
    assert last_used_at == deadline - SESSION_IDLE_TIMEOUT
