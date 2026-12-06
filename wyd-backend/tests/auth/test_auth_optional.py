from uuid import UUID

from pytest import MonkeyPatch, raises
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from tests.helpers import LoginUser


async def test_auth_optional_db_error_during_lookup_propagates_as_500(
    login: LoginUser, monkeypatch: MonkeyPatch
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")

    async def raise_db_error(session: AsyncSession, user_id: UUID) -> None:
        raise DBAPIError("SELECT 1", {}, Exception("Database failed"))

    monkeypatch.setattr("app.services.auth.get_user_by_id", raise_db_error)

    with raises(DBAPIError):
        await user.client.get("/v1/posts/")
