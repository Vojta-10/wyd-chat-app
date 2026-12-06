from uuid import UUID

from asyncpg import ForeignKeyViolationError  # type: ignore[import-untyped]
from pytest import MonkeyPatch, raises
from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import UserProfileInsertError
from app.models.user import User
from app.repositories.user_profile import insert_profile_if_missing
from tests.helpers import LoginUser


async def test_direct_repo_insert_profile_if_missing_returns_existing_row_when_profile_exists(  # noqa: E501
    login: LoginUser, session: AsyncSession
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")

    profile = await insert_profile_if_missing(session, user.id, "Changedvojta123")
    assert profile.display_name == user.username


async def test_direct_repo_insert_profile_if_missing_reraises_fk_violation_when_user_deleted(  # noqa: E501
    login: LoginUser, session: AsyncSession
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    await session.execute(delete(User).where(User.id == user.id))

    with raises(IntegrityError) as excinfo:
        await insert_profile_if_missing(session, user.id, user.username)

    assert isinstance(excinfo.value.driver_exception, ForeignKeyViolationError)
    assert (
        excinfo.value.driver_exception.constraint_name
        == "fk_user_profiles_user_id_users"
    )


async def test_direct_repo_insert_profile_if_missing_raises_when_row_vanishes(
    login: LoginUser, session: AsyncSession, monkeypatch: MonkeyPatch
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")

    async def no_profile(session: AsyncSession, user_id: UUID) -> None:
        return None

    monkeypatch.setattr(
        "app.repositories.user_profile.get_users_profile_by_user_id", no_profile
    )

    with raises(UserProfileInsertError):
        await insert_profile_if_missing(session, user.id, user.username)
