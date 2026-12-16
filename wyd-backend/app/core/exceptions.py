from math import ceil

from fastapi import Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.core.constants import RATE_LIMITED_MESSAGE


class InvalidCredentials(Exception):
    pass


async def invalid_credentials_handler(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_401_UNAUTHORIZED,
        content={"detail": "Invalid credentials"},
    )


class EmailAlreadyRegistered(Exception):
    pass


async def email_already_registered_handler(
    request: Request, exc: Exception
) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content={"detail": "Email already registered"},
    )


class UsernameTaken(Exception):
    pass


async def username_taken_handler(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content={"detail": "Username already in use"},
    )


class InactiveAccount(Exception):
    pass


async def inactive_account_handler(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_403_FORBIDDEN, content={"detail": "Account is inactive"}
    )


class InvalidToken(Exception):
    pass


async def invalid_token_handler(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_401_UNAUTHORIZED,
        content={"detail": "Invalid token"},
    )


class DisallowedUpdateField(Exception):
    """A field outside the repository's update allowlist reached the DB layer.

    This is a bug in our code (the schema should have rejected it), not a client
    error, so it intentionally has NO exception handler and surfaces as a 500.
    """

    def __init__(self, field: str) -> None:
        # Only the field *name* goes into the message, never the value (may be PII).
        super().__init__(f"Field not allowed in user update: {field!r}")
        self.field = field


class UserProfileInsertError(Exception):
    """A user's profile row is still missing after the self-heal insert and re-read.

    The AFTER INSERT trigger on `users` should guarantee every user has a profile,
    and self-heal covers the rare case where it doesn't. Reaching this means even
    that failed, so it's an invariant violation on our side, not a client error.
    It intentionally has NO exception handler and surfaces as a 500.
    """


class UserNotFound(Exception):
    pass


async def user_not_found_handler(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_404_NOT_FOUND, content={"detail": "User not found"}
    )


class PostNotFound(Exception):
    pass


async def post_not_found_handler(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_404_NOT_FOUND, content={"detail": "Post not found"}
    )


class PostForbiddenToAccess(Exception):
    pass


async def post_forbidden_to_access_handler(
    request: Request, exc: Exception
) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_403_FORBIDDEN, content={"detail": "Post not accessible"}
    )


class BlockSelfError(Exception):
    pass


async def block_self_error_handler(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_400_BAD_REQUEST,
        content={"detail": "Can not block yourself"},
    )


class SessionNotFoundError(Exception):
    pass


async def session_not_found_error_handler(
    request: Request, exc: Exception
) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_404_NOT_FOUND,
        content={"detail": "Session not found"},
    )


class GenericServerError(Exception):
    pass


async def generic_server_error_handler(
    request: Request, exc: Exception
) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={"detail": "Something went wrong"},
    )


async def validation_exception_handler(
    request: Request, exc: Exception
) -> JSONResponse:
    if not isinstance(exc, RequestValidationError):
        raise exc
    message: dict[str, list[dict[str, str]]] = {"detail": []}
    for error in exc.errors():
        message["detail"].append(
            {
                "loc": error["loc"],
                "type": error["type"],
                "msg": error["msg"],
            }
        )
    return JSONResponse(
        message,
        status_code=422,
    )


class TooManyRequests(Exception):
    def __init__(self, retry_after: float):
        self.retry_after = 1 if retry_after <= 0 else ceil(retry_after)
        super().__init__(retry_after)


async def too_many_requests_error_handler(
    request: Request, exc: Exception
) -> JSONResponse:
    if not isinstance(exc, TooManyRequests):
        raise exc

    return JSONResponse(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        content={
            "detail": RATE_LIMITED_MESSAGE,
        },
        headers={"Retry-After": str(exc.retry_after)},
    )
