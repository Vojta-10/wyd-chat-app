from datetime import timedelta
from typing import Final, Literal, TypedDict

ISSUER = "wyd api"
ACCESS_TOKEN_AUDIENCE = "access_token"  # noqa: S105
ACCESS_COOKIE_NAME = "__Host-bearer-token"
AllowedThemes = Literal["light", "dark", "system"]
AllowedPostsVisibility = Literal["everybody", "logged-in", "nobody"]
DUMMY_HASH_PASSWORD = "dummy-password-hash"  # noqa: S105

# Session lifetimes (design: wyd-backend/CLAUDE.md, Tokens and sessions).
# Idle timeout slides: every /refresh moves the deadline to now + this.
SESSION_IDLE_TIMEOUT: Final = timedelta(days=7)
# Absolute cap, fixed at login: a thief who keeps rotating still gets cut off.
SESSION_ABSOLUTE_LIFETIME: Final = timedelta(days=30)


class CookieOptions(TypedDict):
    secure: bool
    httponly: bool
    samesite: Literal["lax", "strict", "none"]
    path: str


# Shared by set_cookie and delete_cookie so the two can't drift apart.
# __Host- prefix requires: Secure, Path=/, and no Domain.
AUTH_COOKIE_OPTIONS: Final[CookieOptions] = {
    "secure": True,
    "httponly": True,
    "samesite": "strict",
    "path": "/",
}
