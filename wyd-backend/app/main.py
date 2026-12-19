from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from httpx import AsyncClient
from limits.aio.storage import MemoryStorage
from limits.aio.strategies import MovingWindowRateLimiter
from sqlalchemy import select
from starlette.middleware.body_limit import RequestBodyLimitMiddleware

from app.core.config import get_settings
from app.core.constants import BODY_LIMIT, CSRF_HEADER_NAME
from app.core.exceptions import (
    BlockSelfError,
    ClientConnectionError,
    CompromisedPassword,
    EmailAlreadyRegistered,
    GenericServerError,
    InactiveAccount,
    InvalidCredentials,
    InvalidToken,
    PostForbiddenToAccess,
    PostNotFound,
    RequestTimeout,
    SessionNotFoundError,
    TooManyRequests,
    UsernameTaken,
    UserNotFound,
    block_self_error_handler,
    client_connection_error_handler,
    compromised_password_error_handler,
    email_already_registered_handler,
    generic_server_error_handler,
    inactive_account_handler,
    invalid_credentials_handler,
    invalid_token_handler,
    post_forbidden_to_access_handler,
    post_not_found_handler,
    request_timeout_error_handler,
    session_not_found_error_handler,
    too_many_requests_error_handler,
    user_not_found_handler,
    username_taken_handler,
    validation_exception_handler,
)
from app.db.engine import initialize
from app.dependencies import SessionDep, csrf_custom_header_validation
from app.middleware.baseline_rate_limit import BaselineRateLimitMiddleware
from app.middleware.security_headers import SecurityHeadersMiddleware
from app.routes.v1.auth_route import auth_router
from app.routes.v1.posts_route import posts_router
from app.routes.v1.sessions_route import sessions_router
from app.routes.v1.users_route import users_router


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    engine, session_factory = await initialize()
    app.state.rate_limiter = MovingWindowRateLimiter(MemoryStorage())
    app.state.session_factory = session_factory
    app.state.client = AsyncClient()
    yield
    await engine.dispose()
    await app.state.client.aclose()


app = FastAPI(
    lifespan=lifespan,
    dependencies=[Depends(csrf_custom_header_validation)],
    redoc_url=None,
)
app.add_middleware(RequestBodyLimitMiddleware, max_body_size=BODY_LIMIT)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=get_settings().ALLOWED_HOSTS)
app.add_middleware(BaselineRateLimitMiddleware)


app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().CORS_ORIGINS,
    allow_methods=["GET", "POST"],
    # Without it, our own frontend's preflight for the CSRF header would fail.
    allow_headers=[CSRF_HEADER_NAME],
)

app.add_middleware(SecurityHeadersMiddleware)

app.add_exception_handler(InvalidCredentials, invalid_credentials_handler)
app.add_exception_handler(EmailAlreadyRegistered, email_already_registered_handler)
app.add_exception_handler(UsernameTaken, username_taken_handler)
app.add_exception_handler(InactiveAccount, inactive_account_handler)
app.add_exception_handler(InvalidToken, invalid_token_handler)
app.add_exception_handler(UserNotFound, user_not_found_handler)
app.add_exception_handler(PostNotFound, post_not_found_handler)
app.add_exception_handler(PostForbiddenToAccess, post_forbidden_to_access_handler)
app.add_exception_handler(BlockSelfError, block_self_error_handler)
app.add_exception_handler(SessionNotFoundError, session_not_found_error_handler)
app.add_exception_handler(RequestValidationError, validation_exception_handler)
app.add_exception_handler(GenericServerError, generic_server_error_handler)
app.add_exception_handler(TooManyRequests, too_many_requests_error_handler)
app.add_exception_handler(RequestTimeout, request_timeout_error_handler)
app.add_exception_handler(CompromisedPassword, compromised_password_error_handler)
app.add_exception_handler(ClientConnectionError, client_connection_error_handler)


@app.get("/")
async def root() -> dict[str, str]:
    return {"message": "Hello World!"}


@app.get("/health")
async def db_health(session: SessionDep) -> dict[str, str]:
    await session.execute(select(1))
    return {"message": "DB connection OK"}


app.include_router(auth_router, prefix="/v1/auth")
app.include_router(users_router, prefix="/v1/users")
app.include_router(posts_router, prefix="/v1/posts")
app.include_router(sessions_router, prefix="/v1/sessions")
