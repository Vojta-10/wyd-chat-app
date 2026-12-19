from datetime import timedelta
from typing import Final, Literal, TypedDict

from limits import RateLimitItemPerDay, RateLimitItemPerHour, RateLimitItemPerMinute

ISSUER = "wyd api"
ACCESS_TOKEN_AUDIENCE = "access_token"  # noqa: S105
ACCESS_COOKIE_NAME = "__Host-bearer-token"
REFRESH_COOKIE_NAME = "__Secure-refresh-bearer-token"
CSRF_HEADER_NAME = "X-CSRF-Token"
IP_HEADER_NAME = "X-Real-IP"
AllowedThemes = Literal["light", "dark", "system"]
AllowedPostsVisibility = Literal["everybody", "logged-in", "nobody"]
DUMMY_HASH_PASSWORD = "dummy-password-hash"  # noqa: S105

SESSION_IDLE_TIMEOUT: Final = timedelta(days=7)
SESSION_ABSOLUTE_LIFETIME: Final = timedelta(days=30)
USER_AGENT_MAX_LENGTH: Final = 300

# Why each limit has its key and numbers: docs/design.md, Rate limits.
LOGIN_EMAIL_IP_LIMITS: Final = (
    RateLimitItemPerMinute(5, namespace="login-email-ip"),
    RateLimitItemPerHour(10, namespace="login-email-ip"),
    RateLimitItemPerDay(20, namespace="login-email-ip"),
)
LOGIN_EMAIL_LIMIT: Final = RateLimitItemPerHour(50, namespace="login-email")
LOGIN_IP_LIMIT: Final = RateLimitItemPerMinute(30, namespace="login-ip")

REGISTER_IP_LIMIT: Final = RateLimitItemPerHour(5, namespace="register-ip")
REFRESH_SESSION_LIMIT: Final = RateLimitItemPerMinute(10, namespace="refresh-session")
REFRESH_IP_LIMIT: Final = RateLimitItemPerMinute(60, namespace="refresh-ip")

GLOBAL_IP_LIMIT: Final = RateLimitItemPerMinute(600, namespace="global-ip")

CREATE_POST_USER_LIMITS: Final = (
    RateLimitItemPerMinute(5, namespace="create-post-user"),
    RateLimitItemPerDay(50, namespace="create-post-user"),
)
CREATE_POST_IP_LIMIT: Final = RateLimitItemPerHour(60, namespace="create-post-ip")

LIKE_USER_LIMITS: Final = (
    RateLimitItemPerMinute(30, namespace="like-user"),
    RateLimitItemPerHour(300, namespace="like-user"),
)
BLOCK_USER_LIMITS: Final = (
    RateLimitItemPerMinute(10, namespace="block-user"),
    RateLimitItemPerHour(100, namespace="block-user"),
)
USERNAME_CHANGE_USER_LIMIT: Final = RateLimitItemPerDay(
    1, namespace="username-change-user"
)

PUBLIC_READ_USER_LIMIT: Final = RateLimitItemPerMinute(60, namespace="public-read-user")
PUBLIC_READ_IP_LIMIT: Final = RateLimitItemPerMinute(100, namespace="public-read-ip")

# The same for every limit, so a 429 never reveals which one was hit.
RATE_LIMITED_MESSAGE: Final = "Too many requests. Try again later."

BODY_LIMIT: Final = 16 * 1024

# Swagger's inline startup script on /docs, base64 SHA-256. A test fails if it changes.
DOCS_SCRIPT_SHA256: Final = "QOOQu4W1oxGqd2nbXbxiA1Di6OHQOLQD+o+G9oWL8YY="
SWAGGER_CDN: Final = "https://cdn.jsdelivr.net/npm/swagger-ui-dist@5"

API_CSP: Final = "default-src 'none'; frame-ancestors 'none'"
DOCS_CSP: Final = (
    "default-src 'none'; "
    f"script-src {SWAGGER_CDN}/swagger-ui-bundle.js 'sha256-{DOCS_SCRIPT_SHA256}'; "
    f"style-src {SWAGGER_CDN}/swagger-ui.css; "
    "img-src 'self' data: https://fastapi.tiangolo.com/img/favicon.png; "
    f"connect-src 'self' {SWAGGER_CDN}/swagger-ui.css.map; "
    "frame-ancestors 'none'"
)
HSTS: Final = "max-age=63072000; includeSubDomains"


class CookieOptions(TypedDict):
    secure: bool
    httponly: bool
    samesite: Literal["lax", "strict", "none"]
    path: str


# The __Host- prefix requires Secure, Path=/ and no Domain.
ACCESS_COOKIE_OPTIONS: Final[CookieOptions] = {
    "secure": True,
    "httponly": True,
    "samesite": "strict",
    "path": "/",
}
REFRESH_COOKIE_OPTIONS: Final[CookieOptions] = {
    "secure": True,
    "httponly": True,
    "samesite": "strict",
    "path": "/v1/auth",
}

# Pwned Passwords range API: only the first 5 hex chars of the SHA-1 are sent.
HIBP_RANGE_URL: Final = "https://api.pwnedpasswords.com/range/"
HIBP_TIMEOUT_SECONDS: Final = 3.0
HIBP_USER_AGENT: Final = "wyd-chat-app"
