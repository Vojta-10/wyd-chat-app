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
    """A bug in our code, so deliberately no handler: it surfaces as a 500."""

    def __init__(self, field: str) -> None:
        # Never the value: it may be personal data.
        super().__init__(f"Field not allowed in user update: {field!r}")
        self.field = field


class UserProfileInsertError(Exception):
    """The profile self-heal failed too. Deliberately no handler: a 500."""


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


class RequestTimeout(Exception):
    pass


async def request_timeout_error_handler(
    request: Request, exc: Exception
) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_504_GATEWAY_TIMEOUT,
        content={"detail": "Request timed out. Try again."},
    )


class CompromisedPassword(Exception):
    pass


async def compromised_password_error_handler(
    request: Request, exc: Exception
) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_400_BAD_REQUEST,
        content={
            "detail": "Given password was found on a list of compromised passwords."
        },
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


class ClientConnectionError(Exception):
    pass


async def client_connection_error_handler(
    request: Request, exc: Exception
) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        content={"detail": "Something went wrong. Try again."},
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
