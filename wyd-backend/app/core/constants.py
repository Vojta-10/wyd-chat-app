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

# Session lifetimes (design: wyd-backend/CLAUDE.md, Tokens and sessions).
# Idle timeout slides: every /refresh moves the deadline to now + this.
SESSION_IDLE_TIMEOUT: Final = timedelta(days=7)
# Absolute cap, fixed at login: a thief who keeps rotating still gets cut off.
SESSION_ABSOLUTE_LIFETIME: Final = timedelta(days=30)
# Shared by the sessions.user_agent column and the truncation at login.
USER_AGENT_MAX_LENGTH: Final = 300

# Rate limits (design: wyd-backend/CLAUDE.md, Rate limiting; numbers: the
# feat/rate-limits spec). Each limit has its own namespace, so two limits with
# the same numbers and identifiers can never share a counter.
# Login, strict: all three windows at once, which makes the backoff.
LOGIN_EMAIL_IP_LIMITS: Final = (
    RateLimitItemPerMinute(5, namespace="login-email-ip"),
    RateLimitItemPerHour(10, namespace="login-email-ip"),
    RateLimitItemPerDay(20, namespace="login-email-ip"),
)
# Login, account: one email guessed from many IPs.
LOGIN_EMAIL_LIMIT: Final = RateLimitItemPerHour(50, namespace="login-email")
# Login, source: one IP spraying many emails. Loose because of shared IPs (CGNAT).
LOGIN_IP_LIMIT: Final = RateLimitItemPerMinute(30, namespace="login-ip")
REGISTER_IP_LIMIT: Final = RateLimitItemPerHour(5, namespace="register-ip")
# Keyed per session: every successful rotation inserts a refresh_tokens row.
REFRESH_SESSION_LIMIT: Final = RateLimitItemPerMinute(10, namespace="refresh-session")
# Refresh, source: one IP trying many tokens. Loose because one device refreshes
# ~4x/h and a NAT (eduroam, CGNAT) puts many devices behind one IP. Raise it if
# real traffic gets near it.
REFRESH_IP_LIMIT: Final = RateLimitItemPerMinute(60, namespace="refresh-ip")
# Global baseline, every path except /health. Loose: it only stops floods, and
# it also caps paths that match no route, which no dependency ever sees.
GLOBAL_IP_LIMIT: Final = RateLimitItemPerMinute(600, namespace="global-ip")
# Create post, account: both windows at once, against one account flooding the feed.
CREATE_POST_USER_LIMITS: Final = (
    RateLimitItemPerMinute(5, namespace="create-post-user"),
    RateLimitItemPerDay(50, namespace="create-post-user"),
)
# Create post, source: one IP rotating through many accounts.
CREATE_POST_IP_LIMIT: Final = RateLimitItemPerHour(60, namespace="create-post-ip")
# Like + unlike share one counter, because the abuse is toggling. Block + unblock
# have their own, so likes can never use up the budget for blocking someone.
LIKE_USER_LIMITS: Final = (
    RateLimitItemPerMinute(30, namespace="like-user"),
    RateLimitItemPerHour(300, namespace="like-user"),
)
BLOCK_USER_LIMITS: Final = (
    RateLimitItemPerMinute(10, namespace="block-user"),
    RateLimitItemPerHour(100, namespace="block-user"),
)
# Stops one account from cycling through names to keep others from taking them.
USERNAME_CHANGE_USER_LIMIT: Final = RateLimitItemPerDay(
    1, namespace="username-change-user"
)
# One body for every limit: naming the limit or the account would leak.
RATE_LIMITED_MESSAGE: Final = "Too many requests. Try again later."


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
