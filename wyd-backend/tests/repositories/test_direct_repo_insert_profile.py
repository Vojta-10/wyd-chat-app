from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.user_profile import insert_profile_if_missing
from tests.helpers import LoginUser


async def test_direct_repo_insert_profile_if_missing_returns_existing_row_when_profile_exists(  # noqa: E501
    login: LoginUser, session: AsyncSession
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")

    profile = await insert_profile_if_missing(session, user.id, "Changedvojta123")
    assert profile.display_name == user.username
