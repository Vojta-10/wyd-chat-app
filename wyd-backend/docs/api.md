# API reference

The live, always-current reference is Swagger UI at [`/docs`](https://wyd-chat.up.railway.app/docs). This page adds the rules Swagger doesn't explain.

## Conventions

- **Auth.** "cookie" means the access-token cookie. "optional" means the endpoint works logged out, and a valid cookie personalizes the answer (`is_liked`, blocks, posts visibility). The access token lives 5–15 minutes; when it expires, `POST /v1/auth/refresh` gets a new one from the refresh cookie.
- **CSRF header.** Every `POST`, `PUT`, `PATCH` and `DELETE` must send an `X-CSRF-Token` header with any non-empty value, or it gets `403` before any handler or login check runs. `GET` doesn't need it. The value is never checked: the protection is that a browser can't send a custom header cross-origin without a CORS preflight, which only allowlisted origins pass. The name follows the common convention, so frontend tooling recognizes it; a signed token in the same header is planned behind the reverse proxy ([design](design.md#csrf-and-cors)).
- **Rate limits.** Every endpoint except `/health` counts against a global per-IP limit. Register, login, refresh, creating posts, likes, blocks, username changes and the public reads (feed, post, profile, a user's posts) also have their own ([limits](design.md#rate-limits)). Over a limit they return `429` with `{"detail": "Too many requests. Try again later."}` and a `Retry-After` header in seconds.
- **Client IP.** In production every path except `/health` needs Railway's `X-Real-IP` header, which Railway's edge always sets. Without it the request gets a generic `500` (fail closed).
- **Errors** are JSON `{"detail": ...}`. Validation errors (`422`) list `loc`, `msg` and `type`, and never echo the submitted value. Two refusals come from Starlette before the app runs and may be plain text: a request body over 16 KB gets `413`, and an unknown `Host` header gets `400`.
- **Security headers** on every response except an unhandled-error `500`: `Content-Security-Policy`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, `Cache-Control: no-store`, and `Strict-Transport-Security` in production ([design](design.md#security-headers-trusted-hosts-and-body-size)). `/redoc` is turned off; Swagger is at `/docs`.

## Endpoints

| Endpoint | Auth | What it does |
|---|---|---|
| `POST /v1/auth/register` | – | Create an account: email (stored in lowercase), username (5–64 of `A-Z a-z 0-9 _ -`, some names reserved) and password (12–128 characters). Returns a summary: id, username, join date. `409` if the email or username is taken. `400` if the password appears in a known data breach (checked with HIBP, [design](design.md#breached-passwords-hibp)); `503` (HIBP unreachable or gave an unusable answer) or `504` (HIBP timed out) if that check can't run, and then no account is created: try again later |
| `POST /v1/auth/login` | – | Check email + password, start a new session and set both cookies (access + refresh). Also revokes this browser's previous session, if its refresh cookie belongs to you. Returns your public profile. `401` for a wrong email or password (the same answer for both), `403` for a deactivated account |
| `POST /v1/auth/refresh` | refresh cookie | Rotate the refresh token and issue a new access token (both cookies reset), `204`. `401` if the token is missing, unknown, expired, revoked, or was already rotated (inside the grace window: just `401`; after it: reuse, so the whole session is revoked). `403` for a deactivated account |
| `POST /v1/auth/logout` | – | Revoke this browser's session (found through its refresh cookie, or else a valid access cookie) and delete both cookies. Always succeeds |
| `POST /v1/auth/logout/all` | cookie | Revoke every session of your account (all devices) and delete both cookies |
| `GET /v1/sessions/` | cookie | Your live sessions, most recently used first: `session_id`, `ip` (where the session logged in; `null` if that wasn't a valid IP address), `last_used`, `device` (e.g. "Chrome on Mac OS X"), and `current` for the one making the request |
| `DELETE /v1/sessions/{session_id}` | cookie | Revoke one of your sessions (`204`), including the current one. `404` if it doesn't exist, isn't yours or is already revoked |
| `GET /v1/users/me` | cookie | Your own account (including email) with your full profile (including theme) |
| `PATCH /v1/users/me` | cookie | Change your username. One successful change per day, then `429`; a failed attempt (`409` taken, `422` invalid) doesn't count |
| `PATCH /v1/users/me/profile` | cookie | Change display name, bio, pronouns, accent color, theme or posts visibility. Send only the fields you want to change |
| `GET /v1/users/{username}` | optional | Public account (id, username, join date) with its public profile (no theme). Case-insensitive lookup. `404` if either of you has blocked the other |
| `GET /v1/users/{username}/posts` | optional | One user's posts, newest first, paginated like the feed |
| `PUT /v1/users/{username}/block` | cookie | Block a user (idempotent). `400` for yourself, `404` if there's no active user with that name |
| `DELETE /v1/users/{username}/block` | cookie | Remove *your* block on a user (idempotent) |
| `GET /v1/posts/` | optional | The feed: everyone's visible posts, newest first. `page_size` 1–100 (default 20), `cursor` = the previous page's `next_cursor` |
| `GET /v1/posts/{post_id}` | optional | One post, same shape as a feed item |
| `POST /v1/posts/` | cookie | Create a post (`description`, 1–256 characters) |
| `PATCH /v1/posts/{post_id}` | cookie | Edit your own post's description |
| `DELETE /v1/posts/{post_id}` | cookie | Delete your own post (its likes go with it) |
| `PUT /v1/posts/{post_id}/like` | cookie | Like a post (idempotent). Returns the post with the new `like_count` |
| `DELETE /v1/posts/{post_id}/like` | cookie | Remove your like (idempotent) |
| `GET /health` | – | Runs `SELECT 1` against Postgres |
| `GET /` | – | `{"message": "Hello World!"}` (placeholder) |
| `GET /docs` | – | Interactive API docs (intentionally public until the frontend exists) |

## Try it

The 2-minute walkthrough is in the [backend README](../README.md#try-it-2-minutes).

## Profile fields

| Field | Rules | Visible to |
|---|---|---|
| `display_name` | 1–64 characters after trimming, no control or format characters and no Unicode line/paragraph separators (U+2028/U+2029). Starts as your username. Can't be `null` | everyone |
| `bio` | Up to 128 characters, line breaks allowed (`\r\n`, U+2028 and U+2029 are stored as `\n`). `null` clears it | everyone |
| `pronouns` | Up to 16 characters, same character rules as `display_name`. `null` clears it | everyone |
| `accent_color` | Hex color `#RRGGBB`, stored uppercase. `null` means the app default | everyone |
| `theme` | `light`, `dark` or `system` (default). `null` resets it to `system` | only you |
| `visibility` | Who can see your posts: `everybody` (default), `logged-in` or `nobody`. Can't be `null` | only you |
