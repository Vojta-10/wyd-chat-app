import json
from collections.abc import AsyncIterator
from typing import Any

from limits.aio.strategies import MovingWindowRateLimiter
from pytest import mark

from app.core.config import get_settings
from app.core.constants import BODY_LIMIT, GLOBAL_IP_LIMIT
from tests.helpers import JSON_HEADERS, TEST_PASSWORD, ClientFactory

IP = "203.0.113.7"
BAD_HOST = {"Host": "evil.example"}
UNKNOWN_PATH = "/non-existing-path"
REGISTER = {
    "username": "bodylimit",
    "email": "bodylimit@example.com",
    "password": TEST_PASSWORD,
}


# Trailing spaces keep it valid JSON, so only the size can refuse it.
def register_body(size: int) -> bytes:
    body = json.dumps(REGISTER)
    return (body + " " * (size - len(body))).encode()


async def chunks(body: bytes) -> AsyncIterator[bytes]:
    for start in range(0, len(body), 4096):
        yield body[start : start + 4096]


async def register_normal_size(create_client: ClientFactory) -> int:
    response = await create_client().post("/v1/auth/register", json=REGISTER)
    return response.status_code


@mark.parametrize("path", ["/v1/posts/", UNKNOWN_PATH, "/health"])
async def test_trusted_host_bad_host_400(
    create_client: ClientFactory, path: str
) -> None:
    response = await create_client().get(path, headers=BAD_HOST)

    assert response.status_code == 400


async def test_body_limit_honest_length_413_and_no_handler_ran(
    create_client: ClientFactory,
) -> None:
    response = await create_client().post(
        "/v1/auth/register",
        content=register_body(BODY_LIMIT + 1),
        headers=JSON_HEADERS,
    )

    assert response.status_code == 413
    assert await register_normal_size(create_client) == 201


# Content-Length says 10, more than the limit arrives.
async def test_body_limit_false_length_413_and_no_handler_ran(
    create_client: ClientFactory,
) -> None:
    response = await create_client().post(
        "/v1/auth/register",
        content=register_body(BODY_LIMIT + 1),
        headers={**JSON_HEADERS, "Content-Length": "10"},
    )

    assert response.status_code == 413
    assert await register_normal_size(create_client) == 201


# A streamed body is sent chunked, without Content-Length.
async def test_body_limit_missing_length_413_and_no_handler_ran(
    create_client: ClientFactory,
) -> None:
    response = await create_client().post(
        "/v1/auth/register",
        content=chunks(register_body(BODY_LIMIT + 1)),
        headers=JSON_HEADERS,
    )

    assert "content-length" not in response.request.headers
    assert response.status_code == 413
    assert await register_normal_size(create_client) == 201


async def test_body_limit_exactly_at_the_limit_passes(
    create_client: ClientFactory,
) -> None:
    response = await create_client().post(
        "/v1/auth/register",
        content=register_body(BODY_LIMIT),
        headers=JSON_HEADERS,
    )

    assert response.status_code == 201


# The baseline runs first, so a refused request still uses a slot.
@mark.parametrize(
    "request_kwargs, refused_status",
    [
        ({"headers": BAD_HOST}, 400),
        ({"content": register_body(BODY_LIMIT + 1), "headers": JSON_HEADERS}, 413),
    ],
    ids=["bad-host", "body-too-large"],
)
async def test_refused_request_counts_against_the_baseline(
    create_client: ClientFactory,
    rate_limiter: MovingWindowRateLimiter,
    request_kwargs: dict[str, Any],
    refused_status: int,
) -> None:
    for _ in range(GLOBAL_IP_LIMIT.amount - 1):
        assert await rate_limiter.hit(GLOBAL_IP_LIMIT, IP)
    client = create_client(client_host=IP)

    refused = await client.post("/v1/auth/register", **request_kwargs)
    next_request = await client.get(UNKNOWN_PATH)

    assert refused.status_code == refused_status
    assert next_request.status_code == 429


# Inside CORS, so a browser frontend can read the status.
@mark.parametrize(
    "request_kwargs, refused_status",
    [
        ({"headers": BAD_HOST}, 400),
        ({"content": register_body(BODY_LIMIT + 1), "headers": JSON_HEADERS}, 413),
    ],
    ids=["bad-host", "body-too-large"],
)
async def test_refused_request_keeps_cors_headers(
    create_client: ClientFactory,
    request_kwargs: dict[str, Any],
    refused_status: int,
) -> None:
    origins = get_settings().CORS_ORIGINS
    assert origins, "CORS_ORIGINS is empty, so this test can't prove anything"
    origin = str(origins[0])
    headers = {**request_kwargs["headers"], "Origin": origin}

    response = await create_client().post(
        "/v1/auth/register", **{**request_kwargs, "headers": headers}
    )

    assert response.status_code == refused_status
    assert response.headers["access-control-allow-origin"] == origin
