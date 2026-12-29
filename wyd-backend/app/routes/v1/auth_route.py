from typing import Annotated

from fastapi import APIRouter, Cookie, Request, Response, status

from app.core.constants import (
    ACCESS_COOKIE_NAME,
    ACCESS_COOKIE_OPTIONS,
    REFRESH_COOKIE_NAME,
    REFRESH_COOKIE_OPTIONS,
    SESSION_ABSOLUTE_LIFETIME,
)
from app.dependencies import (
    GetCurrentUserDep,
    GetIpDep,
    GetSettingsDep,
    LoginRatelimitDep,
    RefreshRatelimitDep,
    RegisterRatelimitDep,
    SessionDep,
)
from app.models.user import User
from app.schemas.user import UserCreate, UserLogin, UserPublic, UserSummary
from app.services.auth import (
    login_account,
    logout_all_devices_revoke_sessions,
    refresh_token_service,
    register_account,
    revoke_session,
)

auth_router = APIRouter(tags=["auth"])


@auth_router.post(
    "/register",
    status_code=status.HTTP_201_CREATED,
    response_model=UserSummary,
)
async def register(
    request: Request, session: SessionDep, payload: UserCreate, _: RegisterRatelimitDep
) -> User:
    client = request.app.state.client
    return await register_account(client, session, payload)


@auth_router.post("/login", status_code=status.HTTP_200_OK, response_model=UserPublic)
async def login(
    request: Request,
    response: Response,
    session: SessionDep,
    payload: UserLogin,
    settings: GetSettingsDep,
    ip: GetIpDep,
    _: LoginRatelimitDep,
    refresh_token: Annotated[str | None, Cookie(alias=REFRESH_COOKIE_NAME)] = None,
) -> User:
    user_agent = request.headers.get("User-Agent")
    user, access_token, refresh_token = await login_account(
        session,
        request.app.state.rate_limiter,
        payload,
        settings.JWT_ACCESS_TOKEN_LIFETIME,
        settings.JWT_SECRET,
        ip,
        user_agent,
        refresh_token,
    )
    response.set_cookie(
        key=ACCESS_COOKIE_NAME,
        value=access_token,
        max_age=settings.JWT_ACCESS_TOKEN_LIFETIME * 60,  # minutes to seconds
        **ACCESS_COOKIE_OPTIONS,
    )
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=refresh_token,
        max_age=(round(SESSION_ABSOLUTE_LIFETIME.total_seconds())),
        **REFRESH_COOKIE_OPTIONS,
    )
    return user


@auth_router.post("/refresh", status_code=status.HTTP_204_NO_CONTENT)
async def refresh(
    request: Request,
    response: Response,
    session: SessionDep,
    settings: GetSettingsDep,
    _: RefreshRatelimitDep,
    refresh_token: Annotated[str | None, Cookie(alias=REFRESH_COOKIE_NAME)] = None,
) -> None:
    tokens = await refresh_token_service(
        request.app.state.rate_limiter, session, refresh_token, settings
    )
    expiry, refresh_tok, access_tok, now = tokens
    response.set_cookie(
        key=ACCESS_COOKIE_NAME,
        value=access_tok,
        max_age=settings.JWT_ACCESS_TOKEN_LIFETIME * 60,
        **ACCESS_COOKIE_OPTIONS,
    )
    second_max_age = round((expiry - now).total_seconds())
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=refresh_tok,
        max_age=second_max_age,
        **REFRESH_COOKIE_OPTIONS,
    )


@auth_router.post("/logout", status_code=status.HTTP_200_OK)
async def logout(
    response: Response,
    session: SessionDep,
    settings: GetSettingsDep,
    refresh_token: Annotated[str | None, Cookie(alias=REFRESH_COOKIE_NAME)] = None,
    access_token: Annotated[str | None, Cookie(alias=ACCESS_COOKIE_NAME)] = None,
) -> dict[str, str]:
    response.delete_cookie(key=ACCESS_COOKIE_NAME, **ACCESS_COOKIE_OPTIONS)
    response.delete_cookie(key=REFRESH_COOKIE_NAME, **REFRESH_COOKIE_OPTIONS)
    await revoke_session(session, refresh_token, access_token, settings)
    return {"detail": "Successfully logged out"}


@auth_router.post("/logout/all", status_code=status.HTTP_200_OK)
async def logout_all_devices(
    response: Response,
    session: SessionDep,
    user: GetCurrentUserDep,
) -> dict[str, str]:
    await logout_all_devices_revoke_sessions(session, user)
    response.delete_cookie(key=ACCESS_COOKIE_NAME, **ACCESS_COOKIE_OPTIONS)
    response.delete_cookie(key=REFRESH_COOKIE_NAME, **REFRESH_COOKIE_OPTIONS)
    return {"detail": "Successfully logged out on all devices"}
