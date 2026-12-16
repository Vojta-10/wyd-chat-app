from limits.aio.strategies import MovingWindowRateLimiter
from pytest import LogCaptureFixture, MonkeyPatch, mark
from starlette.types import Message, Receive, Scope, Send

from app.core.config import get_settings
from app.core.constants import (
    GLOBAL_IP_LIMIT,
    IP_HEADER_NAME,
    LOGIN_EMAIL_IP_LIMITS,
    LOGIN_EMAIL_LIMIT,
    LOGIN_IP_LIMIT,
)
from app.middleware.baseline_rate_limit import BaselineRateLimitMiddleware
from tests.helpers import TEST_PASSWORD, ClientFactory, fill

EMAIL = "victim@example.com"
IP = "203.0.113.7"
OTHER_IP = "198.51.100.9"
# Matches no route, so no dependency runs: only the middleware can answer with
# anything other than 404.
UNKNOWN_PATH = "/non-existing-path"


async def free_slots(rate_limiter: MovingWindowRateLimiter, key: str) -> int:
    return (await rate_limiter.get_window_stats(GLOBAL_IP_LIMIT, key)).remaining


# Replaces get_settings where the middleware looks it up. override_settings can't:
# it fills dependency_overrides, which only Depends() reads.
def set_middleware_to_prod(monkeypatch: MonkeyPatch) -> None:
    prod = get_settings().model_copy(update={"ENVIRONMENT": "prod"})
    monkeypatch.setattr("app.middleware.baseline_rate_limit.get_settings", lambda: prod)


async def test_middleware_unknown_path_gets_rate_limited(
    create_client: ClientFactory,
) -> None:
    client = create_client()

    for _ in range(GLOBAL_IP_LIMIT.amount):
        response = await client.get("/non-existing-path")
        assert response.status_code == 404

    non_existing_path = await client.get("/non-existing-path")
    assert non_existing_path.status_code == 429
    assert non_existing_path.json() == {"detail": "Too many requests. Try again later."}
    assert non_existing_path.headers.get("Retry-After") == str(
        GLOBAL_IP_LIMIT.get_expiry()
    )


# B1: routes and the docs are capped too, and so is a path that only starts like
# /health. Red if the exclusion becomes a prefix match.
@mark.parametrize("path", ["/", "/docs", "/v1/posts/", "/healthz", "/health/x"])
async def test_middleware_over_the_limit_429_on_every_path(
    create_client: ClientFactory, rate_limiter: MovingWindowRateLimiter, path: str
) -> None:
    await fill(rate_limiter, GLOBAL_IP_LIMIT, IP)

    response = await create_client(client_host=IP).get(path)

    assert response.status_code == 429


# Nobody can tell from the response which limit refused: the baseline's 429 is
# the same as the one from an endpoint's own limit.
async def test_middleware_429_is_identical_to_an_endpoint_limits_429(
    create_client: ClientFactory, rate_limiter: MovingWindowRateLimiter
) -> None:
    payload = {"email": EMAIL, "password": TEST_PASSWORD}
    await fill(rate_limiter, LOGIN_IP_LIMIT, IP)
    await fill(rate_limiter, GLOBAL_IP_LIMIT, OTHER_IP)

    endpoint = await create_client(client_host=IP).post("/v1/auth/login", json=payload)
    baseline = await create_client(client_host=OTHER_IP).post(
        "/v1/auth/login", json=payload
    )

    assert endpoint.status_code == baseline.status_code == 429
    assert baseline.content == endpoint.content
    assert baseline.headers == endpoint.headers


# B2: Railway's healthcheck sends no X-Real-IP. Red if /health isn't excluded, or
# if it is excluded only after the IP check or the hit.
async def test_middleware_health_is_never_limited_or_counted(
    create_client: ClientFactory,
    rate_limiter: MovingWindowRateLimiter,
    monkeypatch: MonkeyPatch,
) -> None:
    client = create_client(client_host=IP)

    assert (await client.get("/health")).status_code == 200
    assert await free_slots(rate_limiter, IP) == GLOBAL_IP_LIMIT.amount

    await fill(rate_limiter, GLOBAL_IP_LIMIT, IP)
    assert (await client.get("/health")).status_code == 200

    set_middleware_to_prod(monkeypatch)
    assert (await client.get("/health")).status_code == 200


# B3: CORS is the outer layer, so it answers preflights before the baseline counts
# them, and it adds its headers to the baseline's 429 (without them the browser
# hides the response from our frontend). Red if the two are added the other way.
async def test_middleware_cors_stays_outside_the_baseline(
    create_client: ClientFactory, rate_limiter: MovingWindowRateLimiter
) -> None:
    origins = get_settings().CORS_ORIGINS
    assert origins, "CORS_ORIGINS is empty, so this test can't prove anything"
    origin = str(origins[0])
    client = create_client(client_host=IP)
    preflight_headers = {"Origin": origin, "Access-Control-Request-Method": "POST"}

    preflight = await client.options("/v1/posts/", headers=preflight_headers)
    assert preflight.status_code == 200
    assert await free_slots(rate_limiter, IP) == GLOBAL_IP_LIMIT.amount

    await fill(rate_limiter, GLOBAL_IP_LIMIT, IP)
    preflight = await client.options("/v1/posts/", headers=preflight_headers)
    limited = await client.get("/v1/posts/", headers={"Origin": origin})

    assert preflight.status_code == 200
    assert limited.status_code == 429
    assert limited.headers["access-control-allow-origin"] == origin


# B4: fail closed. A fallback to the proxy's own IP would put every user behind
# one counter. Red if the middleware isn't in prod mode or ignores the error.
@mark.parametrize("path", [UNKNOWN_PATH, "/docs"])
@mark.parametrize(
    "headers",
    [{}, {IP_HEADER_NAME: "garbage"}, {IP_HEADER_NAME: "203.0.113.0/24"}],
    ids=["missing", "garbage", "cidr"],
)
async def test_middleware_prod_without_a_valid_x_real_ip_500(
    create_client: ClientFactory,
    monkeypatch: MonkeyPatch,
    caplog: LogCaptureFixture,
    headers: dict[str, str],
    path: str,
) -> None:
    set_middleware_to_prod(monkeypatch)

    response = await create_client(client_host=IP).get(path, headers=headers)

    assert response.status_code == 500
    assert response.json() == {"detail": "Something went wrong"}
    errors = [record for record in caplog.records if record.levelname == "ERROR"]
    assert len(errors) == 1
    assert errors[0].name == "app.middleware.baseline_rate_limit"
    assert IP_HEADER_NAME in errors[0].message


# In prod every request comes from Railway's proxy, so the counter has to follow
# the header, not the connection.
async def test_middleware_prod_counts_x_real_ip_not_the_proxy(
    create_client: ClientFactory,
    rate_limiter: MovingWindowRateLimiter,
    monkeypatch: MonkeyPatch,
) -> None:
    set_middleware_to_prod(monkeypatch)
    await fill(rate_limiter, GLOBAL_IP_LIMIT, IP)
    proxy = create_client(client_host="100.64.0.2")

    limited = await proxy.get(UNKNOWN_PATH, headers={IP_HEADER_NAME: IP})
    other = await proxy.get(UNKNOWN_PATH, headers={IP_HEADER_NAME: OTHER_IP})

    assert limited.status_code == 429
    assert other.status_code == 404


# B5. Red if the key is a constant.
async def test_middleware_other_ip_still_passes(
    create_client: ClientFactory, rate_limiter: MovingWindowRateLimiter
) -> None:
    await fill(rate_limiter, GLOBAL_IP_LIMIT, IP)

    limited = await create_client(client_host=IP).get(UNKNOWN_PATH)
    other = await create_client(client_host=OTHER_IP).get(UNKNOWN_PATH)

    assert limited.status_code == 429
    assert other.status_code == 404


# B6: in dev X-Real-IP is ignored, and a client without a usable IP is counted on
# the shared "unknown-ip" key instead of failing.
@mark.parametrize(
    ("client_host", "key"),
    [(IP, IP), ("not-an-ip", "unknown-ip")],
    ids=["valid", "no-usable-ip"],
)
async def test_middleware_dev_counts_the_connection_ip(
    create_client: ClientFactory,
    rate_limiter: MovingWindowRateLimiter,
    client_host: str,
    key: str,
) -> None:
    response = await create_client(client_host=client_host).get(
        UNKNOWN_PATH, headers={IP_HEADER_NAME: OTHER_IP}
    )

    assert response.status_code == 404
    assert await free_slots(rate_limiter, key) == GLOBAL_IP_LIMIT.amount - 1
    assert await free_slots(rate_limiter, OTHER_IP) == GLOBAL_IP_LIMIT.amount


# One home connection owns a whole /64. Red if the raw address is the key.
async def test_middleware_ipv6_addresses_in_one_64_share_a_counter(
    create_client: ClientFactory, rate_limiter: MovingWindowRateLimiter
) -> None:
    await fill(rate_limiter, GLOBAL_IP_LIMIT, "2001:db8:1:1::")

    same_64 = await create_client(client_host="2001:db8:1:1::abcd").get(UNKNOWN_PATH)
    other_64 = await create_client(client_host="2001:db8:1:2::abcd").get(UNKNOWN_PATH)

    assert same_64.status_code == 429
    assert other_64.status_code == 404


# B7: a flood that the baseline refuses can't also use up a victim's login limits.
async def test_middleware_refused_request_takes_no_endpoint_slot(
    create_client: ClientFactory, rate_limiter: MovingWindowRateLimiter
) -> None:
    await fill(rate_limiter, GLOBAL_IP_LIMIT, IP)

    response = await create_client(client_host=IP).post(
        "/v1/auth/login", json={"email": EMAIL, "password": TEST_PASSWORD}
    )

    assert response.status_code == 429
    for limit, identifiers in [
        *((limit, (EMAIL, IP)) for limit in LOGIN_EMAIL_IP_LIMITS),
        (LOGIN_IP_LIMIT, (IP,)),
        (LOGIN_EMAIL_LIMIT, (EMAIL,)),
    ]:
        stats = await rate_limiter.get_window_stats(limit, *identifiers)
        assert stats.remaining == limit.amount


# The lifespan call creates the engine and the limiter, so swallowing it would
# stop the app from starting. The other tests never run the lifespan.
@mark.parametrize("scope_type", ["lifespan", "websocket"])
async def test_middleware_passes_other_scopes_through(scope_type: str) -> None:
    seen: list[Scope] = []

    async def inner(scope: Scope, receive: Receive, send: Send) -> None:
        seen.append(scope)

    async def receive() -> Message:
        raise AssertionError("the middleware must not read from this connection")

    async def send(message: Message) -> None:
        raise AssertionError("the middleware must not answer this connection")

    scope: Scope = {"type": scope_type}
    await BaselineRateLimitMiddleware(inner)(scope, receive, send)

    assert seen == [scope]
