from pytest import raises
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import DisallowedUpdateField
from app.models.post import Post
from app.models.user_profile import UserProfile
from app.repositories.post import patch_post
from app.repositories.user_profile import patch_user_profile
from tests.helpers import LoginUser, PostFactory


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


async def test_direct_repo_patch_post_disallowed_key_raises_and_changes_nothing(
    login: LoginUser, session: AsyncSession, create_post: PostFactory
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    user2 = await login(username="vojta321", email="vojta321@example.com")
    created_post = await create_post(user)

    db_post = await session.scalar(select(Post).where(Post.id == created_post.id))
    assert db_post is not None
    assert db_post.description == "Example post 0"

    # the allowed key comes first, so a set-as-you-go loop would already have
    # changed description before the disallowed key raises
    with raises(DisallowedUpdateField):
        await patch_post(
            session, db_post, {"description": "pwned", "user_id": user2.id}
        )

    after_description = await session.scalar(
        select(Post.description).where(Post.id == created_post.id)
    )
    assert after_description == "Example post 0"
