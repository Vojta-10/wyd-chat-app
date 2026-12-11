from fastapi.openapi.utils import get_openapi
from pytest import mark

from app.core.config import get_settings
from app.core.constants import CSRF_HEADER_NAME
from app.main import app
from tests.helpers import CSRF_HEADERS, ClientFactory, LoginUser

ATTACKER_ORIGIN = "https://evil.example.com"

openapi_schema = get_openapi(
    title=app.title,
    version=app.version,
    routes=app.routes,
)

non_get_route_list = [
    (method.upper(), path)
    for path, methods in openapi_schema.get("paths", {}).items()
    for method in methods
    if method.lower() != "get"
]


def _preflight_headers(origin: str) -> dict[str, str]:
    return {
        "Origin": origin,
        "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": CSRF_HEADER_NAME.lower(),
    }


def test_csrf_non_get_api_routes_non_empty() -> None:
    assert len(non_get_route_list) != 0


async def test_csrf_no_state_changed(login: LoginUser) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")
    user.client.headers.pop(CSRF_HEADER_NAME)
    response = await user.client.post("/v1/auth/logout/all")
    assert response.status_code == 403

    session_live = await user.client.get("/v1/users/me", headers=CSRF_HEADERS)
    assert session_live.status_code == 200

    user.client.headers[CSRF_HEADER_NAME] = "1"
    response = await user.client.post("/v1/auth/logout/all")
    assert response.status_code == 200

    session_dead = await user.client.get("/v1/users/me", headers=CSRF_HEADERS)
    assert session_dead.status_code == 401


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


@mark.parametrize("method, route", non_get_route_list)
async def test_csrf_each_unsafe_route_403_without_csrf_header(
    create_client: ClientFactory, route: str, method: str
) -> None:
    client = create_client(csrf_header=False)

    response = await client.request(method=method, url=route)
    assert response.status_code == 403
    assert response.json()["detail"] == f"{CSRF_HEADER_NAME} not present"


# An empty value counts as missing. Only APIKeyHeader's `if not api_key`
# guarantees that: a plain `Header()` would hand the check `""`, not `None`.
async def test_csrf_empty_header_value_403(create_client: ClientFactory) -> None:
    client = create_client(csrf_header=False)

    response = await client.post("/v1/auth/logout", headers={CSRF_HEADER_NAME: ""})
    assert response.status_code == 403
    assert response.json()["detail"] == f"{CSRF_HEADER_NAME} not present"


async def test_csrf_get_request_no_header_200(create_client: ClientFactory) -> None:
    client = create_client(csrf_header=False)

    response = await client.get("/v1/posts/")
    assert response.status_code == 200
