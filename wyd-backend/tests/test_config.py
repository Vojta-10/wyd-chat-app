from typing import Any

from pydantic import ValidationError
from pytest import mark, raises

from app.core.config import Settings


def _settings(environment: str, origins: list[str]) -> Settings:
    # _env_file=None keeps the real .env out.
    values: dict[str, Any] = {
        "DATABASE_URL_POOLING": "postgresql+asyncpg://u:p@localhost:5433/db",
        "DATABASE_URL_NO_POOLING": "postgresql+asyncpg://u:p@localhost:5433/db",
        "ENVIRONMENT": environment,
        "CORS_ORIGINS": origins,
        "JWT_SECRET": "x" * 43,
        "JWT_ACCESS_TOKEN_LIFETIME": 10,
        "REFRESH_TOKEN_GRACE_WINDOW": 10,
    }
    return Settings(_env_file=None, **values)


@mark.parametrize("environment", ["dev", "prod"])
@mark.parametrize(
    "origin",
    [
        "*",
        "null",
        "https://*.example.com",
        "https://app.example.com/",
        "https://app.example.com/path",
        "https://app.example.com?x=1",
        "https://app.example.com#top",
        "https://user:pw@app.example.com",
        "app.example.com",
        "ftp://app.example.com",
        " https://app.example.com",
        "",
        "https://App.Example.com",
        "https://app.example.com:443",
        "https://bücher.example",
    ],
    ids=[
        "wildcard",
        "null",
        "wildcard-subdomain",
        "trailing-slash",
        "path",
        "query",
        "fragment",
        "userinfo",
        "no-scheme",
        "ftp-scheme",
        "whitespace",
        "empty-string",
        "uppercase-host",
        "default-port",
        "unicode-host",
    ],
)
def test_cors_origins_rejects_non_exact_origin(environment: str, origin: str) -> None:
    with raises(ValidationError) as exc:
        _settings(environment, ["https://ok.example.com", origin])

    assert "origin" in str(exc.value).lower()


def test_cors_origins_rejects_http_in_prod() -> None:
    with raises(ValidationError) as exc:
        _settings("prod", ["http://localhost:5173"])

    assert "origin" in str(exc.value).lower()


@mark.parametrize(
    "environment, origin",
    [
        ("dev", "http://localhost:5173"),
        ("dev", "http://127.0.0.1:5173"),
        ("dev", "http://[::1]:5173"),
        ("dev", "https://app.example.com"),
        ("dev", "https://app.example.com:8443"),
        ("prod", "https://app.example.com"),
        ("prod", "https://app.example.com:8443"),
    ],
    ids=[
        "dev-http-localhost",
        "dev-http-ip",
        "dev-http-ipv6",
        "dev-https",
        "dev-https-port",
        "prod-https",
        "prod-https-port",
    ],
)
def test_cors_origins_accepts_exact_origin(environment: str, origin: str) -> None:
    settings = _settings(environment, [origin])

    assert settings.CORS_ORIGINS == [origin]


@mark.parametrize("environment", ["dev", "prod"])
def test_cors_origins_accepts_empty_list(environment: str) -> None:
    settings = _settings(environment, [])

    assert settings.CORS_ORIGINS == []
