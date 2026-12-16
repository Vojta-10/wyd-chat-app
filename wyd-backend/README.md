# wyd-backend

FastAPI backend for **WYD**, a live chat and social app (accounts, posts and likes, 1:1 and group chats, image sharing).

This is a learning and portfolio project, built milestone by milestone with a strong focus on security. Every milestone ends deployed and tagged.

**Live:** https://wyd-chat.up.railway.app · [Swagger UI (`/docs`)](https://wyd-chat.up.railway.app/docs)

> The database (Neon) scales to zero when idle, so the first request after a quiet period can take about a second longer.

## Status: H1, hardening (in progress) · latest release M2, social ✅ (`v0.2.0`)

Released: posts, likes, a paginated feed, blocking and a posts visibility setting (`v0.2.0`), on top of M1's accounts (`v0.1.0`) and M0's walking skeleton (`v0.0.1`). Deployed on Railway.

Done on `main` since `v0.2.0` (H1): ruff, strict mypy and pre-commit with gitleaks; a pytest suite against a local Postgres; server-side sessions with a short-lived access token, rotating refresh tokens with reuse detection, logout and "log out on all devices", and a sessions list where you can revoke a single device; fixes from the first full security audit; CSRF protection (a required header on every state-changing request) and a startup check of the CORS allowlist; rate limits on register, login and refresh, with the client IP taken from Railway's `X-Real-IP`. Next in H1: rate limits on posts, likes and public reads, security headers, the breached-password check, then CI.

"cookie" means the access token cookie. "Optional" auth means the endpoint works logged out, and a valid cookie personalizes the answer (`is_liked`, blocks, posts visibility). The access token lives 5–15 minutes; when it expires, `POST /v1/auth/refresh` gets a new one.

**Every `POST`, `PUT`, `PATCH` and `DELETE` must send an `X-CSRF-Token` header** (any non-empty value), or it gets `403` before any handler or login check runs (see *CSRF and CORS* below). `GET` doesn't need it.

**Register, login and refresh are rate-limited** (see *Rate limits* below). Over a limit they return `429` with `{"detail": "Too many requests. Try again later."}` and a `Retry-After` header in seconds. In production they also need Railway's `X-Real-IP` header, which Railway's edge always sets; without it the request gets a generic `500`.

| Endpoint | Auth | What it does |
|---|---|---|
| `POST /v1/auth/register` | – | Create an account (email, username, password). Returns a summary: id, username, join date |
| `POST /v1/auth/login` | – | Check email + password, start a new session and set both cookies (access + refresh). Also revokes this browser's previous session, if its refresh cookie belongs to you. Returns your public profile. `403` for a deactivated account |
| `POST /v1/auth/refresh` | refresh cookie | Rotate the refresh token and issue a new access token (both cookies reset), `204`. `401` if the token is missing, unknown, expired, revoked, or was already rotated (inside the grace window: just `401`; after it: reuse, so the whole session is revoked). `403` for a deactivated account |
| `POST /v1/auth/logout` | – | Revoke this browser's session (from its refresh cookie, if any) and delete both cookies. Always succeeds |
| `POST /v1/auth/logout/all` | cookie | Revoke every session of your account (all devices) and delete both cookies |
| `GET /v1/sessions/` | cookie | Your live sessions, most recently used first: `session_id`, `ip` (where the session logged in; `null` if that wasn't a valid IP address), `last_used`, `device` (e.g. "Chrome on Mac OS X"), and `current` for the one making the request |
| `DELETE /v1/sessions/{session_id}` | cookie | Revoke one of your sessions (`204`), including the current one. `404` if it doesn't exist, isn't yours or is already revoked |
| `GET /v1/users/me` | cookie | Your own account (including email) with your full profile (including theme) |
| `PATCH /v1/users/me` | cookie | Change your username |
| `PATCH /v1/users/me/profile` | cookie | Change display name, bio, pronouns, accent color, theme or posts visibility. Send only the fields you want to change |
| `GET /v1/users/{username}` | optional | Public account (id, username, join date) with its public profile (no theme). Case-insensitive lookup. `404` if either of you has blocked the other |
| `GET /v1/users/{username}/posts` | optional | One user's posts, newest first, paginated like the feed |
| `PUT /v1/users/{username}/block` | cookie | Block a user (idempotent) |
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

**Try it in Swagger UI:** click **Authorize** and enter any value for `X-CSRF-Token` (Swagger then sends the header on every request), then `register` → `login` (the browser stores the cookie) → `POST /v1/posts/` with `{"description": "hello WYD"}` → `PUT /v1/posts/{post_id}/like` → `GET /v1/posts/?page_size=5`, then pass the returned `next_cursor` as `cursor` for the next page.

Profile fields:

| Field | Rules | Visible to |
|---|---|---|
| `display_name` | 1–64 characters after trimming, no control or format characters and no Unicode line/paragraph separators (U+2028/U+2029). Starts as your username. Can't be `null` | everyone |
| `bio` | Up to 128 characters, line breaks allowed (`\r\n`, U+2028 and U+2029 are stored as `\n`). `null` clears it | everyone |
| `pronouns` | Up to 16 characters, same character rules as `display_name`. `null` clears it | everyone |
| `accent_color` | Hex color `#RRGGBB`, stored uppercase. `null` means the app default | everyone |
| `theme` | `light`, `dark` or `system` (default). `null` resets it to `system` | only you |
| `visibility` | Who can see your posts: `everybody` (default), `logged-in` or `nobody`. Can't be `null` | only you |

## Stack

- **Python 3.14**, managed with [uv](https://docs.astral.sh/uv/)
- **FastAPI** (ASGI, served by uvicorn via the FastAPI CLI) + **Pydantic 2**
- **SQLAlchemy 2.1** (async) + **asyncpg**, **Alembic** for migrations
- **PostgreSQL on Neon** (serverless, scales to zero)
- **argon2-cffi** (Argon2id password hashing), **PyJWT** (access tokens), **ua-parser** (device names in the sessions list)
- **pydantic-settings** for 12-factor configuration
- **Railway** for hosting
- Dev: **pytest** (+ pytest-asyncio, httpx) against Postgres in Docker, **ruff**, **mypy** (strict), **pre-commit** with **gitleaks**

## Project structure

Organized by technical layer. Dependencies point one way only: `routes → services → repositories → models`.

```
wyd-backend/
├── app/
│   ├── main.py            # FastAPI app, lifespan, CORS, exception handlers, routers
│   ├── dependencies.py    # get_db_session, get_current_user, current session id, client IP (format-checked), the global CSRF check, typed Annotated deps
│   ├── core/              # config (settings), constants (cookie options, CSRF header name),
│   │                      # exceptions (domain errors + HTTP handlers), security (Argon2, JWT, refresh token hashing)
│   ├── db/                # base (DeclarativeBase + naming convention), engine (lifecycle)
│   ├── models/            # SQLAlchemy ORM models
│   ├── schemas/           # Pydantic request/response models (Create / Login / Patch / Public / Self / Summary)
│   ├── repositories/      # DB queries only
│   ├── services/          # business rules; raise domain exceptions, know nothing about HTTP
│   ├── routes/v1/         # thin HTTP routers: parse → call service → return a schema
│   ├── utils/             # DB error → domain error translation, shared validators
│   └── scripts/           # dev tools (print_ddl: show the DDL the models generate)
├── alembic/               # migrations (async env.py)
├── tests/                 # pytest suite: auth/, users/, posts/, repositories/, db/, plus app-wide tests (CSRF, config, dependencies, main)
├── compose.yaml           # Postgres for the tests
├── example.env            # every setting with dummy values (committed)
├── .env                   # real values (gitignored, never committed)
├── pyproject.toml
└── uv.lock
```

## Running locally

Prerequisites: Python 3.14, uv, and a Neon project with a **`dev` branch** (local development never touches the production branch).

```bash
cd wyd-backend
uv sync                      # install exact versions from uv.lock
cp example.env .env          # then fill in real values (see below)
uv run alembic upgrade head  # create/upgrade the tables on your dev branch
uv run fastapi dev           # dev server with auto-reload on http://127.0.0.1:8000
```

The entrypoint (`app.main:app`) is configured in `pyproject.toml` under `[tool.fastapi]`.

New migration: `uv run alembic revision --autogenerate -m "describe the change"`, then **read the generated file** before applying it.

### Tests

The tests run against a local Postgres in Docker, never against Neon.

```bash
docker compose up -d   # Postgres 18 on 127.0.0.1:5433, database db_testing (password from DB_PASSWORD in .env)
uv run pytest
```

`TEST_DATABASE_URL` in `.env` must point at `db_testing` on localhost; `tests/conftest.py` refuses to start otherwise, so a typo can't wipe a real database. The schema is built with Alembic (the triggers don't exist in `create_all`), and each test runs in a transaction that is rolled back.

Code quality: `pre-commit run --all-files` runs ruff, ruff-format, gitleaks and strict mypy (the same hooks run on every commit).

### Configuration

All settings come from environment variables (or `.env` locally). Missing or invalid values make the app **fail at startup** instead of misbehaving later.

| Variable | Example | Purpose |
|---|---|---|
| `DATABASE_URL_POOLING` | `postgresql+asyncpg://user:pass@ep-xxx-pooler.region.aws.neon.tech/db` | Neon **pooled** connection string, used by the app |
| `DATABASE_URL_NO_POOLING` | `postgresql+asyncpg://user:pass@ep-xxx.region.aws.neon.tech/db` | Neon **direct** connection string, used by Alembic (PgBouncer's transaction mode breaks migrations) |
| `ENVIRONMENT` | `dev` or `prod` | Required, no default. `dev` enables SQL echo logging (statements only, parameters hidden). `prod` takes the client IP from the required `X-Real-IP` header (missing or invalid → `500`); `dev` uses the socket peer and ignores the header |
| `CORS_ORIGINS` | `["http://localhost:5173"]` | JSON list of allowed browser origins (the frontend). Checked at startup, and the app won't boot otherwise: each entry exactly `scheme://host[:port]` as a browser sends it (lowercase host, no default port, no path or trailing slash), no `*`, `http` only when `ENVIRONMENT=dev`. May be empty |
| `JWT_SECRET` | output of `python -c "import secrets; print(secrets.token_urlsafe(32))"` | HS256 signing key, at least 43 characters. Different per environment |
| `JWT_ACCESS_TOKEN_LIFETIME` | `15` | Access token lifetime in **minutes** (5–15). It is also the longest a stolen access token stays usable if the per-request session check were ever skipped |
| `REFRESH_TOKEN_GRACE_WINDOW` | `5` | Seconds (3–30) during which an already-rotated refresh token gets a plain `401` instead of revoking the session, so two tabs refreshing at once don't log the user out |
| `TLS` | `true` | Optional, default `true`. Verified TLS to the database. Only the tests turn it off (local Docker Postgres) |
| `TEST_DATABASE_URL` | `postgresql+asyncpg://tests:<DB_PASSWORD>@localhost:5433/db_testing` | Tests only: the local Docker database |
| `DB_PASSWORD` | any local password | Tests only: read by `compose.yaml` for the test Postgres |

Do not put `?sslmode=...` in the URLs: asyncpg doesn't understand libpq query parameters. TLS is configured in code (see below).

## Design notes

### Database and lifecycle (M0)

- **Engine lifecycle in the lifespan.** The engine and session factory are created when the app starts and disposed when it shuts down (closing pooled connections cleanly). They live on `app.state`, owned by the app instance rather than a module global, and requests reach them through the `get_db_session` dependency.
- **Fail fast.** On startup the app opens a connection and runs `SELECT 1`. A wrong URL or password crashes the boot, so a broken deploy fails its health check and the platform keeps the previous version running.
- **TLS with full verification.** Connections to Neon use `ssl.create_default_context()`, which checks the certificate chain *and* the hostname (equivalent to `sslmode=verify-full`), protecting against man-in-the-middle attacks. Alembic's `env.py` uses the same TLS setup.
- **`pool_pre_ping`.** Neon scales to zero and closes idle connections. Pre-ping tests each pooled connection on checkout (one extra round trip) instead of failing the first request after an idle period with `connection is closed`.
- **No SQL parameters in logs.** The engine uses `hide_parameters=True`, so bound values (emails, password hashes) appear neither in the dev echo log nor in database error messages, which would otherwise end up in the production logs whenever an error isn't handled.
- **Session per request.** `get_db_session` commits on success, rolls back on any exception (and re-raises), and always returns the connection to the pool.
- **CORS allowlist from config.** Only listed frontend origins may read responses in a browser. CORS is a browser-enforced read protection, not server-side access control; CSRF protection is a separate layer (see *CSRF and CORS*).

### Accounts (M1)

- **UUIDv7 primary keys**, generated by Postgres. Unlike auto-increment IDs, they don't reveal how many accounts exist (they do contain a creation timestamp, which is accepted).
- **Case-insensitive uniqueness** for email and username through unique indexes on `lower(email)` and `lower(username)`. Lookups use `lower()` on both sides so they match the index (verified with `EXPLAIN`). The username is stored as typed.
- **Let the database decide.** Register and username changes don't check "is it taken?" first (a race between two requests would pass both checks). They insert/update and translate the unique-index violation into a `409`. Unknown integrity errors are re-raised, never swallowed.
- **Argon2id** with OWASP parameters (`t=4`, `m=9 MiB`, `p=1`). Hashing runs in a thread pool capped at 8 concurrent hashes, so a burst of logins can't exhaust the instance's memory. Hashes made with old parameters are upgraded on the next successful login.
- **Enumeration-safe login.** Unknown email and wrong password return the same `401`, and the unknown-email path still does Argon2 work so response times are similar. A password that can't be encoded as UTF-8 (a lone surrogate such as `\ud800`) is rejected by the schema with the same `422` for every email, before any lookup. It used to crash Argon2 only on the registered-email branch, a `500` vs `401` oracle (found by the security audit, fixed 2026-12-11).
- **JWT access token** (HS256) in a `__Host-` cookie: `Secure`, `HttpOnly`, `SameSite=Strict`, `Path=/`. Decoding pins the algorithm and requires `exp`, `iat`, `iss`, `aud`, `sub`, `jti` and `sid` (`sid` since H1, see Sessions below). `sub` is parsed into a UUID at that boundary, so a malformed token is a `401`, never a `500`. The cookie attributes live in one shared constant, so setting and deleting the cookie can't drift apart.
- **Mass-assignment protection** on `PATCH /users/me`: the schema rejects unknown fields (`extra="forbid"` → `422`), only fields the client actually sent are applied (`exclude_unset`), and the repository enforces its own allowlist of updatable columns. Email and password changes are deliberately not part of this endpoint (they will need re-authentication).
- **Public profiles hide inactive accounts.** A deactivated user gets the same `404` as a username that doesn't exist, on the profile and on block/unblock. The public schema exposes only `id`, `username`, `created_at` and the public profile fields.
- **Validation errors (`422`)** go through our own handler and return `{"detail": [{"loc", "msg", "type"}]}`: FastAPI's default shape without the raw `input` and the `ctx` details. The default echoed each rejected value, which sent a too-short or too-long password back in plain text, and turned any `422` containing a lone surrogate into a `500` (fixed 2026-12-11).
- **Layering.** Services raise domain exceptions (`UsernameTaken`, `InvalidCredentials`, `UserNotFound`, …); handlers in `core/exceptions.py` map them to HTTP responses. ORM models never leave the API: every route has a `response_model`, so fields like `hashed_password` can't leak.

### Profiles (M1)

- **Separate `user_profiles` table, 1:1 with `users`.** `user_id` is both the primary key and a foreign key with `ON DELETE CASCADE`. Account data (credentials, email) and presentation data (bio, theme…) live in different tables, which keeps the `users` table small and makes it clear which data is sensitive.
- **The database creates the profile.** An `AFTER INSERT` trigger on `users` inserts the profile row (display name = username), so every way of creating a user gets a profile, not only the code path through the API. The migration that added the table also backfilled profiles for existing users with `INSERT … WHERE NOT EXISTS`. Note: tests must build their database with Alembic, not `metadata.create_all()`, which doesn't know about the trigger.
- **Self-heal on write, never on read.** If a profile row is ever missing, `PATCH /users/me/profile` recreates it instead of failing with a `500` the user can't fix. The insert runs in a **savepoint**, so if a concurrent request created the row first, only the savepoint rolls back; the unique violation is swallowed and the existing row is re-read. Any other database error is re-raised. `GET` requests never write: a missing profile is returned as `user_profile: null`. Safe methods must not change state (they're also the methods CSRF protection skips).
- **Validation in two layers.** Pydantic validates and normalises the input (trimming, uppercasing the color, `\r\n`, `U+2028` and `U+2029` → `\n`, `null` → the column's default). The database enforces the same rules with `CHECK` constraints on `theme`, `accent_color` and `visibility`, as the last line of defence. The allowed themes are defined once as a `Literal` type, and the database constraint is generated from it.
- **Unicode-safe text.** Display name, bio and pronouns reject every Unicode control and format character (category `C*`) and the Unicode line and paragraph separators (`U+2028`/`U+2029`, categories `Zl`/`Zp`), except a line break in the bio. In the bio, both separators are normalised to `\n` first, like `\r\n`. This blocks invisible characters and **right-to-left overrides** (`U+202E`), which can make a display name look like a different name (impersonation).
- **Mass-assignment protection** works as on `PATCH /users/me`: `extra="forbid"`, `exclude_unset`, and a column allowlist in the repository. The profile has its own endpoint and schema, so a stray `username` in a profile update is a `422`, not a silent change.
- **Eager loading by design.** The `user_profile` relationship is configured with `lazy="raise"`: an accidental lazy load (which would be an implicit, async-unsafe query) fails loudly instead of quietly running extra queries. Every user query loads the profile explicitly with `joinedload` (one query with a `LEFT OUTER JOIN`).
- **Known limitation:** because format characters are rejected, emoji sequences joined with a zero-width joiner (`U+200D`, e.g. 👨‍👩‍👧 or 🏳️‍🌈) are rejected in display names, bios and pronouns. Single emoji like 😀 work. Allowing ZWJ only inside valid emoji sequences would need an emoji-sequence parser, so it's out of scope for now.

### Posts, likes and feed (M2)

- **Keyset (cursor) pagination, not `OFFSET`.** The feed is ordered by post id (UUIDv7, so newest first) and each page asks for `id < cursor`. A new post arriving between two page loads can't shift the pages, so there are no duplicates and no skipped posts, and Postgres doesn't have to read past all the earlier rows. The query fetches `page_size + 1` rows: the extra row only tells whether another page exists. A user's posts use an index on `(user_id, id)` (checked with `EXPLAIN`).
- **One query builder for every post read.** The feed, a user's posts, a single post and the response after a write all use the same select, so a post looks the same everywhere and the block and visibility rules can't be forgotten in one place. Columns are selected explicitly with real joins (no `joinedload` aliases), and the author's display name falls back to the username with `COALESCE`.
- **Idempotent likes.** A like is a row in `post_likes` with the composite primary key `(post_id, user_id)`, inserted with `ON CONFLICT DO NOTHING`: liking twice is harmless and can't fail with a race. Like/unlike use `PUT`/`DELETE`, the idempotent HTTP methods.
- **`like_count` is kept by the database.** `AFTER INSERT` / `AFTER DELETE` triggers on `post_likes` update the counter, so every way of adding or removing a like (including cascades when a user or post is deleted) keeps it right, and a `CHECK (like_count >= 0)` guards it. Reading a viral post's count stays a single column read instead of a `COUNT(*)`.
- **`is_liked`** is a correlated `EXISTS` per post for the current viewer (always `false` when logged out), served by the primary key index.
- **Ownership checks in the service.** Editing or deleting someone else's post is a `403` if you can see it, and a `404` if it's hidden from you (blocked either way, visibility, or an inactive author), so the status code doesn't reveal that the post exists. Post schemas use `extra="forbid"` and the repository has a column allowlist, so `user_id` or `like_count` can't be changed through `PATCH` (mass assignment).
- **Descriptions** follow the same text rules as profiles: trimmed, 1–256 characters, line breaks allowed (`\r\n`, `U+2028` and `U+2029` stored as `\n`), control and format characters rejected.
- **Reserved usernames** (route words like `settings` or `block`, and impersonation names like `admin` or `support`) are rejected case-insensitively on register *and* on username change.

### Blocking and visibility (M2)

- **A block hides both directions.** If either user has blocked the other, they can't see each other's profile, posts or likes, and get the same `404` as for something that doesn't exist. The rule is a `NOT EXISTS` against `user_blocks` inside the SQL query, not a filter in Python after `LIMIT`: filtering afterwards would return short or empty pages and end pagination early.
- **Can't see it → `404`; can see it but can't change it → `403`.** Editing or deleting a post you can't see is a `404` too, so the response doesn't confirm that a hidden post exists.
- **Silent blocks.** Blocking someone who has already blocked you still returns `204`. A `404` or `409` would tell them "this person blocked you". Each block row belongs to its blocker, so unblocking only removes your own block.
- **Blocking removes likes** between the two users in both directions, in one set-based `DELETE` (the counter triggers adjust `like_count`). The block and the delete run in one transaction.
- **Self-blocks** are rejected in the service (`400`) and by a `CHECK (blocker_id <> blocked_id)` constraint in the database.
- **Posts visibility** (`everybody` (default) / `logged-in` / `nobody`) is a profile setting that applies to all of a user's posts. Logged-out viewers only see `everybody`. Authors always see their own posts. The profile itself stays public. Set it with `PATCH /v1/users/me/profile` (`{"visibility": "nobody"}`). Only you see your setting (in `/users/me`). Sending `null` is a `422` rather than a reset to the default: a buggy client must never silently make hidden posts public (fail closed).

### Sessions and refresh tokens (H1)

- **Session = one login on one device.** Login creates a `sessions` row; every access and refresh token from that login belongs to it. The access JWT carries its id as `sid`.
- **Short access token, checked on every request.** The access token lives 5–15 minutes. On every request the server also checks that its session exists, belongs to the token's user, isn't revoked and hasn't expired, so revoking a session locks it out on the next request, without waiting for the token to expire. A deny-list of token ids couldn't do "log out all devices": the server never sees the thief's token id.
- **Refresh token:** an opaque random value in a second cookie, `__Secure-refresh-bearer-token` (`Secure`, `HttpOnly`, `SameSite=Strict`, `Path=/v1/auth`, so the browser sends it only to the auth routes). Only its SHA-256 hash is stored (a fast hash is enough for a 256-bit random value; Argon2 is for low-entropy passwords).
- **Rotation on every refresh.** `POST /v1/auth/refresh` marks the old token replaced and issues a new pair in the same session. Marking it replaced is a conditional `UPDATE … WHERE replaced_at IS NULL`, so two concurrent refreshes with the same token can't both win.
- **Reuse detection.** A replaced token that comes back after the grace window revokes the whole session: the server can't tell whether the user or a thief sent it, so both lose it. The revoke is committed before the `401`, so the error's rollback can't undo it. Inside the grace window (a few seconds, two tabs refreshing at once) it's just a `401` and the tab retries with the new cookie.
- **Two deadlines.** A 30-day absolute lifetime fixed at login, plus a 7-day idle timeout that every refresh pushes forward. Either one ending means logging in again.
- **Revocation:** logout (this session), log out on all devices, revoking one device from the sessions list, reuse detection, and logging in again from the same browser (revokes that browser's previous session, only if it belongs to the same user; this also kills a thief's session that was forked from it). Revoking never overwrites an existing `revoked_at`.
- **Sessions list.** Shows device (parsed from the user agent on the server), the IP the session logged in from (stored once at login, not updated on refresh) and last use, so you can spot a device you don't recognise and revoke only that one. User agent and IP are display-only and never used to allow or block anything: both are client-controlled. A session that isn't yours gets the same `404` as one that doesn't exist (no IDOR).

### CSRF and CORS (H1)

- **One global check.** An app-level dependency rejects every `POST`/`PUT`/`PATCH`/`DELETE` without an `X-CSRF-Token` header (`403`). Global, so a new route can't forget it; listing the *safe* methods (`GET`, `HEAD`, `OPTIONS`, `TRACE`) means an unknown method needs the header too (fail closed).
- **Why a header is enough today.** An HTML form can't set a custom header, and a `fetch` that sets one must pass a CORS preflight first, which only an allowlisted origin passes. So it blocks the attack `SameSite=Strict` can't: a page on a sibling subdomain (`evil.example.com` is *same-site* as `api.example.com`). The header carries no secret; its value doesn't matter.
- **The allowlist is the real defense, so it's checked at startup.** `CORS_ORIGINS` must hold exact origins in the form a browser sends (`scheme://host[:port]`, lowercase host, no default port, no `*` anywhere), `https` only in production. Anything else stops the app from booting instead of silently allowing (or never matching) an origin.
- **Declared in OpenAPI** through `APIKeyHeader`, so Swagger's **Authorize** button can send it. It is not a credential.
- **Order of checks:** a malformed JSON body gets `422` and an unknown path `404` before the CSRF check; neither runs a handler. Logged out *and* without the header gets `403`, not `401`.
- **Tested** by a sweep that takes every state-changing route from the app's OpenAPI schema (so a new route is covered automatically) and expects `403` without the header, plus a test that a rejected "log out on all devices" leaves the sessions alive.
- **Later (reverse proxy, one origin):** a signed token bound to the session and Fetch Metadata (`Sec-Fetch-Site`) as independent layers. Today both would depend on the same CORS setup as the header.

### Rate limits (H1)

- **The client IP comes from one place.** In production it's Railway's `X-Real-IP`, the only client-IP header Railway documents. It's required: a missing or invalid value means Railway's edge changed, so the request fails closed with a generic `500` and an `error` log line, instead of falling back to a value the client could choose. In dev it's the socket peer. The sessions list and every limit use the same dependency.
- **The limits** (moving windows, numbers in `app/core/constants.py`):

  | Endpoint | Key | Limit | Stops |
  |---|---|---|---|
  | login | email + IP | 5/min, 10/h, 20/day | guessing one account's password from one place (backoff, never a lock) |
  | login | email | 50/h | guessing one account from many IPs |
  | login | IP | 30/min | one IP spraying many emails (loose: shared IPs such as eduroam or CGNAT) |
  | register | IP | 5/h | mass sign-ups, probing which emails are taken |
  | refresh | IP | 60/min | one IP trying token after token (loose: one NAT, many devices) |
  | refresh | session | 10/min | one session rotating in a loop (every rotation inserts a row) |

- **Keys.** The email is stripped and lowercased exactly like the login lookup, and it's the same whether or not the account exists, so the limits don't reveal which emails are registered. IPv6 clients are keyed on their `/64` network (one home connection owns all of it); an IPv4-mapped address counts as the IPv4 inside it.
- **Refused attempts cost nothing.** Login first *tests* every limit without counting. If any refuses, the answer is `429` with the longest wait, and no counter changes, so a burst of attempts can't push the hour and day windows full, and one IP can't fill an email's account-wide cap. Only when every limit allows it is the attempt counted (`hit()`), and every `hit()` result is checked again, because another request may have taken the last slot in between. That keeps concurrent requests from all passing on the same count, and an attempt over a limit never costs an Argon2 hash.
- **A successful login clears only the email + IP counter**, so a user's own typos don't follow them. Clearing the account-wide counter would reset a botnet's progress.
- **Refresh** is limited per IP before the token is looked up (garbage tokens cost a slot), and per session right after the lookup, before anything is written. Failed refreshes (revoked, expired, reused) still use their slot.
- **One generic `429` body for every limit.** `Retry-After` is sent: the numbers are in this public repo anyway, and it lets the frontend show "try again in N s".
- **Counters live in process memory**, so the app must run as a single worker until Redis (M7). `/health` is not limited.
- **Tested** with fresh counters per test, a time-travel library for the windows (no `sleep`), a race test that sends concurrent wrong-password logins and pauses inside the limiter to prove only 5 reach Argon2, and regression tests for the two lockouts the feature-end audit found.

## Deployment

- **Railway** (Hobby plan) web service in the **EU West (Amsterdam)** region, auto-deploys from `main`. Moved from Render's free tier in M1 because its cold starts (up to a minute after idling) made the live demo unusable.
- Root directory: `wyd-backend` · Builder: Railpack (dependencies from `uv.lock`, Python version from `.python-version`) · Pre-deploy: `uv run alembic upgrade head` · Start: `uv run fastapi run --forwarded-allow-ips="*"` · Healthcheck: `/health`
- **Build, release, run are separate stages** ([12-factor](https://12factor.net/build-release-run)). The build only installs dependencies and has no side effects. Migrations run in Railway's **pre-deploy command**, which starts only after a successful build. If the migration fails, the deploy stops and the previous version keeps serving. A failed deploy does not roll back the database.
- **Zero-downtime switchover.** Railway sends traffic to the new version only after `/health` returns `200`, and `/health` checks the database. Until then the old version keeps serving, *after* the migration has already run, so every migration must stay compatible with the code that's currently live (expand/contract).
- **Trusting the proxy's forwarded headers.** Railway terminates HTTPS at its edge and forwards the request to the app over plain HTTP, adding `X-Forwarded-Proto: https`, `X-Forwarded-For` and `X-Real-IP`. By default uvicorn only believes these headers from `127.0.0.1`, so the app thought every request was HTTP. Redirects (e.g. the trailing-slash `307`) pointed to `http://…`, and a `307` makes the client resend the same body, so a login sent to `/v1/auth/login/` would have resent the password in plain text. `--forwarded-allow-ips="*"` fixes this. Trusting every sender is only acceptable because the container has no public address: the only way in from the internet is through Railway's edge (Railway doesn't publish its proxy IPs, so they can't be listed explicitly).
  - **Side effect: which client IP the app sees.** With `*`, uvicorn takes the client IP from the *leftmost* `X-Forwarded-For` entry, so the IP is only as trustworthy as Railway's handling of that header, and Railway doesn't document it.
    - *2026-11-14:* a `curl` request with a fake `X-Forwarded-For` header reached the app with the fake IP (client-controlled).
    - *2026-12-12* (a temporary logging probe on production, `wyd-chat.up.railway.app`): Railway's edge **replaced** a client-sent `X-Forwarded-For` with `<real client IP>, <Railway internal hop>`, and **overwrote** a client-sent `X-Real-IP` (even an invalid value) with the real client IP. This held for the header sent twice and over HTTP/1.1 as well as HTTP/2. So the leftmost entry was the real IP that day.
    - The two observations disagree. The likely reason is that Railway changed its edge in between, so the undocumented `X-Forwarded-For` behaviour can't be relied on. Railway's docs list only `X-Real-IP` as the client's IP ([Specs & Limits](https://docs.railway.com/networking/public-networking/specs-and-limits), which also says the behaviour "is subject to change").
    - **Built 2026-12-15:** the client IP comes from `X-Real-IP`, required in production (see *Rate limits*). `--forwarded-allow-ips="*"` stays, because uvicorn still needs `X-Forwarded-Proto` for correct `https` redirects; the client IP no longer depends on it.
- **Port:** Railway injects `PORT` and the FastAPI CLI reads it (`--port` defaults to the `PORT` env var). `PORT=8080` is also set explicitly, so the app and Railway's healthcheck agree on the port.
- **Single replica, single worker**, on purpose: later milestones keep WebSocket connections and rate-limit counters in process memory. Scaling out with Redis is a planned lesson (M7).
- Settings are configured in the Railway dashboard, not with a `railway.toml` file: Railway deprecated config-as-code (it stops being read on 2026-12-01) in favour of a TypeScript-based infrastructure-as-code setup, which is more than this single service needs.
- Environment variables are set in the Railway dashboard only. Production uses Neon's `main` branch with its own role password, separate from the `dev` branch used locally.

## Known security gaps

Being explicit about what is *not* done yet. Each item is scheduled for a milestone.

| Gap | Risk today | Planned |
|---|---|---|
| No password change or reset yet | A user whose password leaked can't change it. They can still end every session (log out on all devices, or revoke single sessions from the sessions list), but whoever knows the password can log in again | M5, together with step-up auth and email: change with the current password (revokes all sessions), reset by email, email verification |
| Refresh reuse inside the grace window isn't detected. A rotated token presented again within `REFRESH_TOKEN_GRACE_WINDOW` seconds gets a `401` but doesn't revoke the session | If an attacker rotates a stolen refresh token and the victim's own refresh lands within those seconds, the victim is logged out and the theft isn't detected. The attacker's session is revoked as soon as the victim logs in again from that browser (login revokes the browser's previous session); until then it stays alive | Accepted: the price of not logging out users who refresh from two tabs at once. Kept short (3–30 s) |
| No cleanup of dead sessions and refresh tokens | `sessions` and `refresh_tokens` grow forever: every refresh adds a row. Deleting replaced tokens too early would also break reuse detection, so a cleanup must only remove rows of sessions that are already dead | Later: a scheduled delete of expired/revoked sessions (cascades to their tokens); time-based partitioning considered for M7 |
| CSRF protection is a single layer: a required custom header, whose strength is the CORS allowlist. No signed token, no Fetch Metadata | A wrong origin in `CORS_ORIGINS` (one that passes the startup format check), or an attacker controlling an allowlisted origin, defeats it. XSS on an allowed origin defeats any CSRF defense | With the reverse proxy (one origin): a signed token bound to the session, plus `Sec-Fetch-Site` |
| Rate limits cover only register, login and refresh | Public profiles, user posts and the feed can be scraped. Posts and likes can be spammed. `/health` hits the database on every call | H1, next branch: per-user limits on posts and likes, per-IP limits on public reads, maybe a global baseline |
| Rate-limit counters live in process memory | A restart or redeploy resets every counter. A second worker would give each process its own counters, so every limit would effectively double | M7: Redis-backed counters, then run more than one worker |
| An email's account-wide login cap (50/h) can be used up from about 5 IPs | Each IP may count at most 10 attempts per hour against one email, so 5 IPs can fill the cap and the real owner gets `429` for up to an hour. Devices that are already logged in keep working (refresh isn't affected) | Accepted: the account-wide cap is what stops guessing from many IPs. Revisit with M5 (password reset, login notifications) |
| Public profiles are readable without logging in | Anyone can check whether a username exists and see its join date and public profile fields (usernames are public by design). Only posts have a visibility setting | H1: per-IP limits on public reads (next rate-limits branch); a profile privacy setting is not scheduled |
| Blocks and visibility only apply to the logged-in account | A blocked user who logs out, or registers a second account, can see `everybody` posts again. `logged-in` means "anyone with an account", and registration is open, so it is not private. Only `nobody` hides posts from everyone | Accepted: inherent to public content. To be explained in the UI (F1) |
| Display names can impersonate | Reserved names only cover usernames, and only exact matches (`wyd_support` is allowed). A display name like "WYD Support" is allowed | F1: always show `@username` next to the display name |
| Like vs. block race | If a block lands between a like's visibility check and its insert, that like survives the block (very narrow window) | Later: make the insert itself conditional (`INSERT … SELECT … WHERE NOT EXISTS`) |
| No security headers (CSP, HSTS, nosniff…), no `TrustedHostMiddleware`, no request body size limit | Low: the API serves only JSON, no HTML pages. Oversized bodies are parsed before field limits reject them | H1 |
| `/docs` is public | Intentional: the live docs are the demo until the frontend exists | F1 |
| One Neon role per branch with full privileges (no separate least-privilege app role vs. migration role) | A SQL injection or leaked app credential could run DDL | later |
| The client IP is only as trustworthy as Railway's edge. Production reads Railway's documented `X-Real-IP` (required; missing or invalid → `500`), and `--forwarded-allow-ips="*"` still trusts forwarded headers from every sender (needed for `X-Forwarded-Proto`) | If Railway's edge stopped overwriting `X-Real-IP`, a client could choose its IP: per-IP limits could be bypassed (a new IP per request) or turned against a victim. Uvicorn's own access log still shows the leftmost `X-Forwarded-For` entry | RP: the Go reverse proxy sets the client-IP header itself, and the app trusts forwarded headers only from the proxy |
| Unhandled errors return plain-text `Internal Server Error` instead of the JSON `{"detail": …}` shape | No leak (no stack traces), but clients must handle two error formats | H1 / M6 |
| No CI yet, and no dependency audit (`pip-audit`) or `bandit` | Tests, strict mypy and gitleaks run locally (pre-commit hooks), but nothing enforces them on a PR, and a known-vulnerable dependency would go unnoticed | H1 step 4: GitHub Actions on every PR + branch protection |
| Register reveals whether an email is already registered (`409`), so emails can be enumerated. Login itself is enumeration-safe | Anyone can check whether an email has an account. Register is limited to 5 attempts per hour per IP, which only slows this down | Fix: a generic register response plus an activation email. Needs email sending (not scheduled yet) |
| No email verification | Someone can register with another person's email before they do (account pre-hijacking) | Together with email sending (not scheduled yet) |
| Unhandled errors (e.g. a corrupt password hash → `500`) are only visible in the platform logs | Nobody is alerted, so a bug can go unnoticed | M6 (error tracking, structured logs) |

## Roadmap

| Milestone | Tag | Demo |
|---|---|---|
| **M0 Walking skeleton** ✅ | v0.0.1 | live `/health` |
| **M1 Accounts** ✅ | v0.1.0 | live Swagger `/docs` |
| **M2 Social: posts, likes, feed, blocking** ✅ | v0.2.0 | live Swagger `/docs` |
| H1 Hardening: tests, CI, refresh rotation, CSRF, rate limits | v0.3.0 | green CI, security write-up |
| F1 Frontend (React + Vite + TS) | v0.4.0 | real UI |
| M3 Realtime DMs over WebSockets | v0.5.0 | two browsers chatting |
| M4 Group chats + image uploads | v1.0.0 | MVP |
| RP Go reverse proxy (own repo): one origin for frontend, API and WebSockets | v1.1.0 | WYD served from one origin |
| M7 Scale: load test, 2 workers, Redis | – | before/after load-test numbers |
