import base64
from hashlib import sha256

from httpx import Response
from limits.aio.strategies import MovingWindowRateLimiter

from app.core.constants import API_CSP, DOCS_SCRIPT_SHA256, PUBLIC_READ_IP_LIMIT
from tests.helpers import ClientFactory, fill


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
