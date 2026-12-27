import gzip
from collections.abc import Callable

from httpx import ConnectError, Request, Response, TimeoutException
from pydantic import SecretStr
from pytest import mark, raises

from app.clients.hibp import hibp_lookup
from app.core.constants import (
    HIBP_RANGE_URL,
    HIBP_TIMEOUT_SECONDS,
    HIBP_USER_AGENT,
)
from app.core.exceptions import (
    ClientConnectionError,
    CompromisedPassword,
    RequestTimeout,
)
from tests.helpers import (
    HIBP_HASH_RETURN,
    PWD,
    PWD_HASH,
    HIBPClientFactory,
    hibp_response,
)

PWD_SUFFIX = PWD_HASH.hexdigest()[5:]


async def test_hibp_breach_found(hibp_client: HIBPClientFactory) -> None:

    def handler(request: Request) -> Response:
        return Response(status_code=200, text=(hibp_response[5:]))

    client = hibp_client(handler=handler)
    with raises(CompromisedPassword):
        await hibp_lookup(client, SecretStr(PWD))


async def test_hibp_privacy(hibp_client: HIBPClientFactory) -> None:
    req: Request

    def handler(request: Request) -> Response:
        nonlocal req
        req = request
        return Response(status_code=200, text=(HIBP_HASH_RETURN))

    client = hibp_client(handler=handler)
    await hibp_lookup(client, SecretStr(PWD))
    assert req.url == f"{HIBP_RANGE_URL}{PWD_HASH.hexdigest()[:5]}"
    assert req.method == "GET"
    for value in req.headers.values():
        assert PWD.upper() not in value.upper()
        assert PWD_HASH.hexdigest().upper() not in value.upper()
        assert PWD_HASH.hexdigest()[5:].upper() not in value.upper()
    assert req.headers.get("User-Agent") == HIBP_USER_AGENT
    assert req.headers.get("Add-Padding") == "false"  # Fail on purpose
    assert req.url.query == b""
    assert req.content == b""


async def test_hibp_raises_timeout(hibp_client: HIBPClientFactory) -> None:

    def handler(request: Request) -> Response:
        raise TimeoutException(message="Timeout")

    client = hibp_client(handler=handler)
    with raises(RequestTimeout):
        await hibp_lookup(client, SecretStr(PWD))


async def test_hibp_raises_connection_error(hibp_client: HIBPClientFactory) -> None:

    def handler(request: Request) -> Response:
        raise ConnectError(message="Connect error")

    client = hibp_client(handler=handler)
    with raises(ClientConnectionError):
        await hibp_lookup(client, SecretStr(PWD))


def respond_with(text: str, status_code: int = 200) -> Callable[[Request], Response]:
    def handler(request: Request) -> Response:
        return Response(status_code=status_code, text=text)

    return handler


# HIBP sends uppercase suffixes; its docs don't promise the case.
@mark.parametrize(
    "suffix", [PWD_SUFFIX.upper(), PWD_SUFFIX.lower()], ids=["upper", "lower"]
)
async def test_hibp_breach_found_in_any_case(
    hibp_client: HIBPClientFactory, suffix: str
) -> None:
    client = hibp_client(handler=respond_with(f"{HIBP_HASH_RETURN}\n{suffix}:3"))
    with raises(CompromisedPassword):
        await hibp_lookup(client, SecretStr(PWD))


async def test_hibp_padded_match_is_not_breached(
    hibp_client: HIBPClientFactory,
) -> None:
    client = hibp_client(handler=respond_with(f"{HIBP_HASH_RETURN}\n{PWD_SUFFIX}:0"))
    await hibp_lookup(client, SecretStr(PWD))


async def test_hibp_not_found_is_not_breached(hibp_client: HIBPClientFactory) -> None:
    client = hibp_client(handler=respond_with(f"{HIBP_HASH_RETURN}\r\n"))
    await hibp_lookup(client, SecretStr(PWD))


async def test_hibp_request_uses_the_timeout(hibp_client: HIBPClientFactory) -> None:
    timeouts: dict[str, float] = {}

    def handler(request: Request) -> Response:
        timeouts.update(request.extensions["timeout"])
        return Response(status_code=200, text=HIBP_HASH_RETURN)

    client = hibp_client(handler=handler)
    await hibp_lookup(client, SecretStr(PWD))
    assert timeouts == dict.fromkeys(
        ["connect", "read", "write", "pool"], HIBP_TIMEOUT_SECONDS
    )


# The body would say "found" if the status were ignored.
@mark.parametrize("status_code", [301, 404, 429, 500, 503])
async def test_hibp_non_2xx_raises_connection_error(
    hibp_client: HIBPClientFactory, status_code: int
) -> None:
    client = hibp_client(handler=respond_with(hibp_response[5:], status_code))
    with raises(ClientConnectionError):
        await hibp_lookup(client, SecretStr(PWD))


@mark.parametrize(
    "text",
    [
        "",
        f"{HIBP_HASH_RETURN[:35]}:0",
        "<html><head><title>Just a moment...</title></head></html>",
        "foo:bar",
        f"{HIBP_HASH_RETURN}:junk",
        f"{HIBP_HASH_RETURN[:35]}A:5",
        f"{HIBP_HASH_RETURN[:35]}:five",
        f"{HIBP_HASH_RETURN}\n\n{HIBP_HASH_RETURN}",
    ],
    ids=[
        "empty",
        "only-padding",
        "html",
        "no-hex-no-count",
        "two-colons",
        "36-char-suffix",
        "non-digit-count",
        "blank-line",
    ],
)
async def test_hibp_unparseable_body_raises_connection_error(
    hibp_client: HIBPClientFactory, text: str
) -> None:
    client = hibp_client(handler=respond_with(text))
    with raises(ClientConnectionError):
        await hibp_lookup(client, SecretStr(PWD))


# httpx unpacks gzip itself: a corrupt body raises DecodingError, not a TransportError.
async def test_hibp_corrupt_gzip_body_raises_connection_error(
    hibp_client: HIBPClientFactory,
) -> None:
    def handler(request: Request) -> Response:
        return Response(
            status_code=200,
            headers={"Content-Encoding": "gzip"},
            content=b"not gzip at all",
        )

    client = hibp_client(handler=handler)
    with raises(ClientConnectionError):
        await hibp_lookup(client, SecretStr(PWD))


async def test_hibp_valid_gzip_body_is_read(hibp_client: HIBPClientFactory) -> None:
    def handler(request: Request) -> Response:
        return Response(
            status_code=200,
            headers={"Content-Encoding": "gzip"},
            content=gzip.compress(hibp_response[5:].encode()),
        )

    client = hibp_client(handler=handler)
    with raises(CompromisedPassword):
        await hibp_lookup(client, SecretStr(PWD))
