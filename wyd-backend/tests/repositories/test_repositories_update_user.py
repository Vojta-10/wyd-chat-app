from pytest import raises
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import DisallowedUpdateField
from app.models.user import User
from app.repositories.user import update_user
from tests.helpers import LoginUser


async def test_direct_repo_update_user_disallowed_key_raises_and_changes_nothing(
    login: LoginUser, session: AsyncSession
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    db_user = await session.scalar(select(User).where(User.id == user.id))
    assert db_user is not None

    # The allowed key comes first, to prove nothing is set before the raise.
    with raises(DisallowedUpdateField):
        await update_user(session, db_user, {"username": "pwned", "is_active": False})

    row = (
        await session.execute(
            select(User.username, User.is_active).where(User.id == user.id)
        )
    ).one()
    assert row == ("vojta123", True)
