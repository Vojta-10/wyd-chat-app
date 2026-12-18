import base64
from hashlib import sha256
from typing import Any

from httpx import ASGITransport, AsyncClient, Response
from limits.aio.strategies import MovingWindowRateLimiter
from pytest import MonkeyPatch, mark
from starlette.responses import PlainTextResponse

from app.core.config import get_settings
from app.core.constants import (
    API_CSP,
    BODY_LIMIT,
    DOCS_CSP,
    DOCS_SCRIPT_SHA256,
    HSTS,
    PUBLIC_READ_IP_LIMIT,
)
from app.middleware.security_headers import SecurityHeadersMiddleware
from tests.helpers import JSON_HEADERS, ClientFactory, fill


def assert_headers(
    response: Response, CSP: str = API_CSP, HSTS: str | None = None
) -> None:
    assert response.headers.get("Referrer-Policy") == "no-referrer"
    assert response.headers.get("Cache-Control") == "no-store"
    assert response.headers.get("Content-Security-Policy") == CSP
    assert response.headers.get("X-Content-Type-Options") == "nosniff"
    assert response.headers.get("Strict-Transport-Security") == HSTS


async def test_security_headers_on_a_200(create_client: ClientFactory) -> None:
    client = create_client()

    response = await client.get("/v1/posts/")
    assert response.status_code == 200
    assert_headers(response, API_CSP, None)


async def test_security_headers_on_a_404(create_client: ClientFactory) -> None:
    client = create_client()

    response = await client.get("/random-url")
    assert response.status_code == 404
    assert_headers(response, API_CSP, None)


async def test_security_headers_on_a_429(
    create_client: ClientFactory, rate_limiter: MovingWindowRateLimiter
) -> None:
    client = create_client(client_host="120.30.30.30")

    await fill(rate_limiter, PUBLIC_READ_IP_LIMIT, "120.30.30.30")
    response = await client.get("/v1/posts/")
    assert response.status_code == 429
    assert_headers(response, API_CSP, None)


async def test_security_headers_docs_hash_test(
    create_client: ClientFactory,
) -> None:
    client = create_client()

    response = await client.get("/docs")
    assert response.status_code == 200
    sep2 = response.text.partition("<script>")
    full_string = sep2[2].split("</script>")[0]
    hashed = base64.b64encode(sha256(full_string.encode()).digest()).decode()
    assert hashed == DOCS_SCRIPT_SHA256
    assert_headers(response, DOCS_CSP)


# Every refusal comes from a different layer; each must still get the headers.
@mark.parametrize(
    "csrf_header, method, path, request_kwargs, status",
    [
        (True, "GET", "/v1/users/me", {}, 401),
        (False, "POST", "/v1/auth/register", {"json": {}}, 403),
        (True, "POST", "/v1/auth/register", {"json": {}}, 422),
        (
            True,
            "POST",
            "/v1/auth/register",
            {"content": b" " * (BODY_LIMIT + 1), "headers": JSON_HEADERS},
            413,
        ),
        (True, "GET", "/v1/posts/", {"headers": {"Host": "evil.example"}}, 400),
        (True, "GET", "/redoc", {}, 404),
    ],
    ids=["401", "403-csrf", "422", "413", "400-bad-host", "404-redoc"],
)
async def test_security_headers_on_every_refusal(
    create_client: ClientFactory,
    csrf_header: bool,
    method: str,
    path: str,
    request_kwargs: dict[str, Any],
    status: int,
) -> None:
    client = create_client(csrf_header=csrf_header)

    response = await client.request(method, path, **request_kwargs)

    assert response.status_code == status
    assert_headers(response)


# CORS answers a preflight itself, so only an outer middleware can reach it.
async def test_security_headers_on_a_cors_preflight(
    create_client: ClientFactory,
) -> None:
    origins = get_settings().CORS_ORIGINS
    assert origins, "CORS_ORIGINS is empty, so this test can't prove anything"
    origin = str(origins[0])

    response = await create_client().options(
        "/v1/auth/register",
        headers={"Origin": origin, "Access-Control-Request-Method": "POST"},
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == origin
    assert_headers(response)


@mark.parametrize("path", ["/docsevil", "/docs/x", "/docs/", "/DOCS"])
async def test_docs_look_alikes_get_the_api_csp(
    create_client: ClientFactory, path: str
) -> None:
    response = await create_client().get(path)

    assert_headers(response)


async def test_hsts_sent_in_prod(
    create_client: ClientFactory, monkeypatch: MonkeyPatch
) -> None:
    prod = get_settings().model_copy(update={"ENVIRONMENT": "prod"})
    monkeypatch.setattr("app.middleware.security_headers.get_settings", lambda: prod)

    response = await create_client().get("/v1/posts/")

    assert response.status_code == 200
    assert_headers(response, API_CSP, HSTS)


# No route sets Cache-Control yet, so a bare response stands in for one.
async def test_route_cache_control_is_kept() -> None:
    route = PlainTextResponse("ok", headers={"Cache-Control": "max-age=60"})
    transport = ASGITransport(app=SecurityHeadersMiddleware(route))

    async with AsyncClient(transport=transport, base_url="https://test") as client:
        response = await client.get("/")

    assert response.headers.get_list("cache-control") == ["max-age=60"]
    assert response.headers["x-content-type-options"] == "nosniff"
