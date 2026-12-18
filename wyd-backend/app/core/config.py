import re
from functools import lru_cache
from pathlib import Path
from typing import Final, Literal, Self

from pydantic import (
    AnyHttpUrl,
    Field,
    SecretStr,
    TypeAdapter,
    ValidationError,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict

origin_adapter = TypeAdapter(AnyHttpUrl)

HTTP_SCHEMES: Final = frozenset({"http", "https"})
HTTPS_ONLY: Final = frozenset({"https"})
DEFAULT_PORTS: Final = {"http": 80, "https": 443}


class Settings(BaseSettings):
    DATABASE_URL_POOLING: SecretStr
    DATABASE_URL_NO_POOLING: SecretStr
    ENVIRONMENT: Literal["dev", "prod"]
    CORS_ORIGINS: list[str]
    ALLOWED_HOSTS: list[str]
    JWT_SECRET: SecretStr = Field(min_length=43)
    JWT_ACCESS_TOKEN_LIFETIME: int = Field(ge=5, le=15)
    TLS: bool = True
    REFRESH_TOKEN_GRACE_WINDOW: int = Field(ge=3, le=30)
    model_config = SettingsConfigDict(
        env_file=f"{Path(__file__).parents[2]}/.env", extra="ignore"
    )

    @model_validator(mode="after")
    def correct_allowed_hosts(self) -> Self:
        if not self.ALLOWED_HOSTS:
            raise ValueError("Allowed hosts must not be an empty list")
        for host in self.ALLOWED_HOSTS:
            if not re.fullmatch(r"[a-z0-9.-]+", host):
                raise ValueError(f"Invalid host value: {host!r}")
        return self

    @model_validator(mode="after")
    def correct_cors_origins(self) -> Self:
        # An empty list is allowed: Starlette then lets no browser origin through.
        allowed_schemes = HTTP_SCHEMES if self.ENVIRONMENT == "dev" else HTTPS_ONLY
        for origin in self.CORS_ORIGINS:
            # Starlette compares literal strings: a subdomain wildcard matches nothing.
            if "*" in origin:
                raise ValueError(f"Origin must not contain a wildcard: {origin!r}")

            try:
                parsed = origin_adapter.validate_python(origin)
            except ValidationError as exc:
                raise ValueError(f"Invalid origin URL: {origin!r}") from exc

            if parsed.scheme not in allowed_schemes:
                raise ValueError(
                    f"Origin scheme not allowed in {self.ENVIRONMENT}: {origin!r}"
                )

            # Must equal the Origin header a browser sends: Starlette compares strings.
            if origin != _canonical_origin(parsed):
                raise ValueError(
                    "Origin must be exactly scheme://host[:port] as a browser "
                    f"sends it: {origin!r}"
                )

        return self


def _canonical_origin(url: AnyHttpUrl) -> str:
    origin = f"{url.scheme}://{url.host}"
    if url.port is not None and url.port != DEFAULT_PORTS[url.scheme]:
        origin += f":{url.port}"
    return origin


@lru_cache
def get_settings() -> Settings:
    return Settings()
