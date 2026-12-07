from pytest import MonkeyPatch, raises
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.post import like_post
from tests.helpers import LoginUser, PostFactory


async def test_direct_repo_like_post_reraises_non_fk_integrity_error(
    login: LoginUser,
    create_post: PostFactory,
    session: AsyncSession,
    monkeypatch: MonkeyPatch,
) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    created_post = await create_post(user)

    class FakeCheckViolation(Exception):
        pass

    async def raise_non_fk_error(*args: object, **kwargs: object) -> None:
        # Not an EmulatedDBAPIException, so `driver_exception` returns `orig` as is.
        raise IntegrityError("INSERT ...", {}, FakeCheckViolation())

    monkeypatch.setattr(session, "execute", raise_non_fk_error)

    with raises(IntegrityError) as excinfo:
        await like_post(session, created_post.id, user.id)

    assert isinstance(excinfo.value.driver_exception, FakeCheckViolation)
