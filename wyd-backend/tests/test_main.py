from pytest import MonkeyPatch, raises
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from tests.helpers import ClientFactory


async def test_root(create_client: ClientFactory) -> None:
    client = create_client()

    response = await client.get("/")
    assert response.status_code == 200
    assert response.json() == {"message": "Hello World!"}


async def test_health_db_ok(create_client: ClientFactory) -> None:
    client = create_client()

    response = await client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"message": "DB connection OK"}


async def test_health_db_down_propagates_as_500(
    create_client: ClientFactory, session: AsyncSession, monkeypatch: MonkeyPatch
) -> None:
    client = create_client()

    async def raise_db_error(*args: object, **kwargs: object) -> None:
        raise DBAPIError("SELECT 1", {}, Exception("Database failed"))

    monkeypatch.setattr(AsyncSession, "execute", raise_db_error)

    with raises(DBAPIError):
        await client.get("/health")
