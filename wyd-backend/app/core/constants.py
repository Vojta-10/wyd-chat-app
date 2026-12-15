from datetime import timedelta
from typing import Final, Literal, TypedDict

ISSUER = "wyd api"
ACCESS_TOKEN_AUDIENCE = "access_token"  # noqa: S105
ACCESS_COOKIE_NAME = "__Host-bearer-token"
REFRESH_COOKIE_NAME = "__Secure-refresh-bearer-token"
CSRF_HEADER_NAME = "X-CSRF-Token"
IP_HEADER_NAME = "X-Real-IP"
AllowedThemes = Literal["light", "dark", "system"]
AllowedPostsVisibility = Literal["everybody", "logged-in", "nobody"]
DUMMY_HASH_PASSWORD = "dummy-password-hash"  # noqa: S105

# Session lifetimes (design: wyd-backend/CLAUDE.md, Tokens and sessions).
# Idle timeout slides: every /refresh moves the deadline to now + this.
SESSION_IDLE_TIMEOUT: Final = timedelta(days=7)
# Absolute cap, fixed at login: a thief who keeps rotating still gets cut off.
SESSION_ABSOLUTE_LIFETIME: Final = timedelta(days=30)
# Shared by the sessions.user_agent column and the truncation at login.
USER_AGENT_MAX_LENGTH: Final = 300


class CookieOptions(TypedDict):
    secure: bool
    httponly: bool
    samesite: Literal["lax", "strict", "none"]
    path: str


# Shared by set_cookie and delete_cookie so the two can't drift apart.
# __Host- prefix requires: Secure, Path=/, and no Domain.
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
