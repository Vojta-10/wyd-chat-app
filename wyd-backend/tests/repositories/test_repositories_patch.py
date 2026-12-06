from pytest import raises
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import DisallowedUpdateField
from app.models.user_profile import UserProfile
from app.repositories.user_profile import patch_user_profile
from tests.helpers import LoginUser


async def test_direct_repo_patch_profile(
    login: LoginUser, session: AsyncSession
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    user2 = await login(username="vojta321", email="vojta321@example.com")

    before_user_profile = await session.scalar(
        select(UserProfile).where(UserProfile.user_id == user.id)
    )
    assert before_user_profile is not None
    assert before_user_profile.bio == ""
    with raises(DisallowedUpdateField):
        await patch_user_profile(
            session, before_user_profile, {"bio": "pwned", "user_id": user2.id}
        )

    after_user_bio = await session.scalar(
        select(UserProfile.bio).where(UserProfile.user_id == user.id)
    )
    assert after_user_bio == ""
