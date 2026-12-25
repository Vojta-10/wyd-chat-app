import os
from collections.abc import AsyncGenerator, Callable, Generator
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import dotenv
import pytest
from alembic.command import upgrade
from alembic.config import Config
from httpx import ASGITransport, AsyncClient, MockTransport, Request, Response
from limits.aio.storage import MemoryStorage
from limits.aio.strategies import MovingWindowRateLimiter
from sqlalchemy import delete
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings, get_settings
from app.core.constants import CREATE_POST_USER_LIMITS
from app.models.user import User
from app.schemas.post import PostPublic
from tests.helpers import (
    CSRF_HEADERS,
    TEST_PASSWORD,
    ClientFactory,
    HIBPClientFactory,
    LoginUser,
    PostFactory,
    SessionFactory,
    UserResponse,
    default_handler,
)


def _is_test_database(url: str) -> bool:
    parsed = make_url(url)
    return parsed.host in ("localhost", "127.0.0.1") and parsed.database == "db_testing"


def pytest_configure(config: pytest.Config) -> None:
    # CI sets the variable; locally it comes from .env.
    db_url = os.environ.get("TEST_DATABASE_URL") or dotenv.get_key(
        f"{Path(__file__).parents[1]}/.env", "TEST_DATABASE_URL"
    )
    if db_url is None:
        pytest.exit("Database url is none")
    if not _is_test_database(db_url):
        pytest.exit("Database url doesn't match expected database url")
    os.environ["DATABASE_URL_POOLING"] = db_url
    os.environ["DATABASE_URL_NO_POOLING"] = db_url
    os.environ["TLS"] = "false"
    # The test client sends Host: 127.0.0.1; independent of the local .env.
    os.environ["ALLOWED_HOSTS"] = '["localhost", "127.0.0.1"]'
    # get_settings may already be cached from imports, before the env vars above.
    get_settings.cache_clear()
    settings = get_settings()
    for name, url in (
        ("DATABASE_URL_POOLING", settings.DATABASE_URL_POOLING),
        ("DATABASE_URL_NO_POOLING", settings.DATABASE_URL_NO_POOLING),
    ):
        if not _is_test_database(url.get_secret_value()):
            pytest.exit(f"Effective {name} is not the local test database")
    alembic_cfg = Config(f"{Path(__file__).parents[1]}/alembic.ini")
    upgrade(alembic_cfg, "heads")


@pytest.fixture()
async def session_factory() -> AsyncGenerator[SessionFactory]:
    from app.main import app

    engine = create_async_engine(
        get_settings().DATABASE_URL_POOLING.get_secret_value(),
    )
    connection = await engine.connect()

    transaction = await connection.begin()

    session_factory = async_sessionmaker(
        bind=connection,
        expire_on_commit=False,
        join_transaction_mode="create_savepoint",
    )

    app.state.session_factory = session_factory

    try:
        yield session_factory
    finally:
        await transaction.rollback()
        await connection.aclose()
        await engine.dispose()
        delattr(app.state, "session_factory")


@pytest.fixture(name="concurrent_session_factory")
async def concurrent_session_factory(
    session_factory: SessionFactory,
) -> AsyncGenerator[SessionFactory]:
    from app.main import app

    engine = create_async_engine(
        get_settings().DATABASE_URL_POOLING.get_secret_value(),
    )

    conc_session_factory = async_sessionmaker(
        bind=engine,
        expire_on_commit=False,
    )

    app.state.session_factory = conc_session_factory

    try:
        yield conc_session_factory
    finally:
        await engine.dispose()
        app.state.session_factory = session_factory


@pytest.fixture(name="concurrency_email")
async def email_and_db_cleanup_after_concurrent_test(
    concurrent_session_factory: SessionFactory,
) -> AsyncGenerator[str]:
    test_email = f"{uuid4()!s}@example.com"

    try:
        yield test_email
    finally:
        async with concurrent_session_factory.begin() as session:
            await session.execute(delete(User).where(User.email == test_email))


@pytest.fixture(name="session")
async def session_fixture(
    session_factory: SessionFactory,
) -> AsyncGenerator[AsyncSession]:
    session = session_factory()
    try:
        yield session
    finally:
        await session.aclose()


@pytest.fixture(name="login")
async def login_user_fixture(
    create_client: ClientFactory,
) -> LoginUser:
    async def _login_user(
        *,
        username: str,
        password: str = TEST_PASSWORD,
        email: str,
        client_host: str | None = None,
    ) -> UserResponse:

        if client_host is not None:
            client = create_client(client_host=client_host)
        else:
            client = create_client()
        register = await client.post(
            "/v1/auth/register",
            json={"username": username, "password": password, "email": email},
        )
        assert register.status_code == 201
        user = await client.post(
            "/v1/auth/login", json={"password": password, "email": email}
        )
        assert user.status_code == 200
        response = await client.get("/v1/users/me")
        assert response.status_code == 200
        return UserResponse(
            username=response.json()["username"],
            id=UUID(response.json()["id"]),
            client=client,
        )

    return _login_user


@pytest.fixture()
def rate_limiter() -> Generator[MovingWindowRateLimiter]:
    from app.main import app

    limiter = MovingWindowRateLimiter(MemoryStorage())
    app.state.rate_limiter = limiter
    try:
        yield limiter
    finally:
        delattr(app.state, "rate_limiter")


@pytest.fixture(name="create_client")
async def client_factory_fixture(
    session_factory: SessionFactory,  # Needs the app.state to be set.
    rate_limiter: MovingWindowRateLimiter,  # Same: fresh counters per test.
    hibp_client: HIBPClientFactory,
) -> AsyncGenerator[ClientFactory]:
    from app.main import app

    clients: list[AsyncClient] = []

    def _create_client(
        *, client_host: str = "127.0.0.1", csrf_header: bool = True
    ) -> AsyncClient:
        client = AsyncClient(
            transport=ASGITransport(app=app, client=(client_host, 123)),
            base_url="https://127.0.0.1",
            headers=CSRF_HEADERS if csrf_header else None,
        )
        clients.append(client)
        return client

    yield _create_client

    for client in clients:
        await client.aclose()


@pytest.fixture(name="hibp_client")
async def hibp_client_factory_fixture() -> AsyncGenerator[HIBPClientFactory]:
    from app.main import app

    clients: list[AsyncClient] = []

    def mock_transport(
        *, handler: Callable[[Request], Response] = default_handler
    ) -> AsyncClient:
        transport = MockTransport(handler)
        client = AsyncClient(transport=transport)
        clients.append(client)
        app.state.client = client
        return client

    default_client = AsyncClient(transport=MockTransport(default_handler))
    clients.append(default_client)
    app.state.client = default_client
    yield mock_transport

    delattr(app.state, "client")
    for client in clients:
        await client.aclose()


@pytest.fixture(name="create_post")
async def create_post_factory(rate_limiter: MovingWindowRateLimiter) -> PostFactory:
    post_count = 0

    async def _create_post(user: UserResponse) -> PostPublic:
        nonlocal post_count
        created_post = await user.client.post(
            "/v1/posts/", json={"description": f"Example post {post_count}"}
        )
        post_count += 1
        assert created_post.status_code == 201
        # Paging tests need more posts than one user may create in a minute.
        for limit in CREATE_POST_USER_LIMITS:
            await rate_limiter.clear(limit, str(user.id))
        post = created_post.json()
        return PostPublic.model_validate(post)

    return _create_post


@pytest.fixture
def override_settings() -> Generator[Callable[..., Settings]]:
    from app.main import app

    def _override(**updates: Any) -> Settings:
        base = get_settings()
        copied = base.model_copy(update=updates)
        app.dependency_overrides[get_settings] = lambda: copied
        return copied

    yield _override
    app.dependency_overrides.clear()
