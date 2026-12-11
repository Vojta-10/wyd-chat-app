from app.core.config import get_settings
from app.core.constants import CSRF_HEADER_NAME
from tests.helpers import ClientFactory

ATTACKER_ORIGIN = "https://evil.example.com"


def _preflight_headers(origin: str) -> dict[str, str]:
    return {
        "Origin": origin,
        "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": CSRF_HEADER_NAME.lower(),
    }


# Our own frontend must be able to send the header: its preflight has to pass.
async def test_csrf_preflight_from_allowed_origin_allows_the_header(
    create_client: ClientFactory,
) -> None:
    origins = get_settings().CORS_ORIGINS
    assert origins, "the test needs at least one allowed origin in CORS_ORIGINS"
    client = create_client(csrf_header=False)

    response = await client.options(
        "/v1/posts/", headers=_preflight_headers(origins[0])
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == origins[0]
    allowed = response.headers["access-control-allow-headers"].lower().split(", ")
    assert CSRF_HEADER_NAME.lower() in allowed


# The attack the header relies on: a sibling origin's preflight fails, so the
# browser never sends the real request.
async def test_csrf_preflight_from_other_origin_is_rejected(
    create_client: ClientFactory,
) -> None:
    assert ATTACKER_ORIGIN not in get_settings().CORS_ORIGINS
    client = create_client(csrf_header=False)

    response = await client.options(
        "/v1/posts/", headers=_preflight_headers(ATTACKER_ORIGIN)
    )

    assert response.status_code == 400
    assert "access-control-allow-origin" not in response.headers


# /docs only gets the Authorize button if OpenAPI declares the header as a
# security scheme, and every operation has to require it.
async def test_csrf_header_is_declared_in_openapi(
    create_client: ClientFactory,
) -> None:
    client = create_client()

    response = await client.get("/openapi.json")

    assert response.status_code == 200
    schema = response.json()
    schemes = schema["components"]["securitySchemes"]
    csrf_schemes = [
        name
        for name, scheme in schemes.items()
        if scheme["type"] == "apiKey"
        and scheme["in"] == "header"
        and scheme["name"] == CSRF_HEADER_NAME
    ]
    assert len(csrf_schemes) == 1
    scheme_name = csrf_schemes[0]
    assert "csrf" in schemes[scheme_name]["description"].lower()

    operations = [
        operation
        for path_item in schema["paths"].values()
        for operation in path_item.values()
    ]
    assert operations
    for operation in operations:
        assert {scheme_name: []} in operation.get("security", [])
