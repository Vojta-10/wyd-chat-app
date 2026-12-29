# wyd-backend

FastAPI backend for WYD. The project-wide rules in `../CLAUDE.md` apply here too: **Claude teaches and reviews, and writes only the repetitive part of an agreed split** (the user writes anything that teaches something new), and the user does all git operations.

## Commands

```bash
uv sync                                            # install deps from uv.lock
uv run fastapi dev                                 # dev server with reload
uv run alembic revision --autogenerate -m "msg"    # create a migration (always review it!)
uv run alembic upgrade head                        # apply migrations
uv run alembic check                               # models and migrations agree?

docker compose up -d                               # local Postgres 18 for tests (127.0.0.1:5433, db_testing)
uv run pytest                                      # tests (TEST_DATABASE_URL in .env must point at db_testing)
uv run ruff check --fix && uv run ruff format      # lint + format
uv run mypy app                                    # type check (strict); CI also checks alembic and tests
pre-commit run --all-files                         # ruff, ruff-format, gitleaks, mypy, actionlint, zizmor (hooks run on commit too)
uv run pip-audit                                   # known-vulnerable dependencies (also in CI)
```

Add dependencies with `uv add <pkg>` / `uv add --dev <pkg>`. Never edit `uv.lock` by hand.

## Stack and versions

Installed packages and their versions: see `pyproject.toml` and `uv.lock` (Python 3.14, FastAPI, Pydantic 2, SQLAlchemy 2.1 async + asyncpg, Alembic, argon2-cffi, pyjwt, ua-parser, email-validator, limits, httpx (runtime since H1, for HIBP); dev: pytest, pytest-asyncio, pytest-cov, time-machine, ruff, mypy, pre-commit, pip-audit, zizmor). The table below lists only **planned** packages, with the latest version on PyPI as of 2026-10-24, so re-check them when adding. Before adding a package, check the current version and changelog. Claude must verify the current docs for these libraries instead of relying on memory.

**Just-in-time tooling:** add a package in the milestone where it's first needed (the "Added in" column), not up front. Each tool should solve a problem the user can already feel.

| Purpose | Package | Version | Added in |
|---|---|---|---|
| Object storage (Cloudflare R2, S3 API) | `aioboto3` | 15.5.0 | M4 |
| Image processing | `pillow` | 13.0.0 | M4 |
| Encryption at rest (TOTP secrets) | `cryptography` | 50.0.2 | M5 |
| 2FA / OAuth | `pyotp` / `authlib` | 2.10.0 / 1.9.1 | M5 |
| Logging / tracing | `structlog` / `opentelemetry-sdk` | 26.1.0 / 1.45.1 | M6 |

Database: **PostgreSQL on Neon.** Redis is intentionally **not** used yet. WebSocket connections and rate-limit counters live in memory, which only works with a **single process**, so deploy with one worker. Introducing Redis is a planned lesson in M7.

**Type hints everywhere:** mypy runs in strict mode (pre-commit hook), so untyped code fails the commit.

## Architecture: organized by technical layer

`app/` is split into `routes/v1/`, `services/`, `repositories/`, `clients/` (outside HTTP APIs, today HIBP), `models/`, `schemas/`, `core/`, `db/`, `middleware/` (the global rate limit, security headers), `utils/` and `scripts/` (see the folders). *Planned:* `app/websockets/` (M3: connection manager, event envelope schemas, WS router, handlers), more middleware (M6: request ID), `core/logging.py` (M6). `.env` holds real secrets and is NEVER committed; `example.env` is the committed template.

**Docs layout (decided 2026-12-16):** `README.md` is the compact front page (pitch, try it, highlights, architecture diagram, quick start, status, top 5 gaps). The depth lives in `docs/`: `api.md` (endpoints, request rules, profile fields), `design.md` (design notes, one section per area), `security.md` (threats → defences → tests, plus the full known-gaps table), `development.md` (setup, tests, configuration, layout) and `deployment.md`. New design notes go into `design.md`, not the README. Docs describe the current state; dated history belongs in commits and specs.

**Layer rules** (Claude points out violations in reviews):
- Dependency direction: `routes → services → repositories → models`. Never the other way round.
- Routes contain no DB queries and no business logic.
- Services know nothing about HTTP (no `Request`, no `HTTPException`). They raise domain exceptions, which handlers in `core/exceptions.py` map to HTTP responses.
- ORM models never leave the API. Responses are always Pydantic schemas (`response_model`), so fields like `hashed_password` can't leak.
- Async all the way: async engine and sessions, and no blocking I/O in request handlers. CPU-heavy work (Argon2 hashing, Pillow) runs in a thread pool (`anyio.to_thread.run_sync`).

## Data model sketch

The user designs the models; Claude reviews them.

- `users`: email (unique, case-insensitive), username (unique, case-insensitive), hashed_password, is_active, timestamps. *Planned:* email_verified (M5), hashed_password nullable for OAuth-only users (M5)
- `sessions` (one row = one login on one device = one refresh-token family; decided 2026-12-07): family_id (UUIDv7 PK, the access JWT's `sid`), user_id, revoked_at, absolute_expiry (login + 30 days), slide_timeout_deadline (moved to now + 7 days on every refresh), user_agent (≤ 300 chars), ip (`INET`; display and audit only), last_used_at (set on every refresh, same `now` as the new deadline), created_at. Index on `(user_id, created_at)`. These facts describe the *session*, so they're stored once here and not repeated on every token row.
- `refresh_tokens` (decided 2026-12-08): session_id (= the family, indexed for the `ON DELETE CASCADE`), token_hash (SHA-256 hex, primary key, `CHECK` 64 lowercase hex chars), replaced_at (NULL while live), created_at. One row per issued token. Only the newest row of a session is live. No per-token `expires_at`: the session's deadlines already bound the live token, and replaced tokens are dead anyway.
- *Planned from here on (except where marked built):*
- `oauth_accounts`: user_id, provider, provider_user_id (unique together)
- `user_totp`: encrypted secret, enabled_at, hashed single-use backup codes
- `user_profiles` *(built)*: display name, bio, pronouns, accent color, theme, posts visibility. *Planned:* avatar, banner, status text, who can DM me
- `user_blocks` *(built)*
- `posts`, `post_likes` *(built)*: composite PK `(post_id, user_id)` makes a like idempotent, plus an index on `user_id`
- `media`: owner, object key, mime, size, width/height, status (`pending` / `ready` / `rejected`)
- `conversations`: type (`direct` | `group`), name, icon, theme/emoji/wallpaper
- `conversation_members`: role (`owner` | `admin` | `member`), nickname, muted_until, last_read_message_id
- `messages`: conversation_id, sender_id, type (`text` | `image`), body, media_id, edited_at, deleted_at (soft delete)
- `audit_log`: security events (login, failed login, token reuse, 2FA changes, password change…)

Conventions: UUIDv7 IDs generated by Postgres (`uuidv7()`), `timestamptz` everywhere (`created_at`/`updated_at`), a constraint naming convention on `MetaData` (so Alembic migrations are stable), **keyset (cursor) pagination** for feeds and message history (no `OFFSET`), and indexes for every foreign key and every common query.

## Neon notes

- Use the **pooled** connection string for the app and the **direct** (non-pooled) one for Alembic migrations.
- asyncpg doesn't understand `?sslmode=require`. TLS is set in code: `connect_args={"ssl": ssl.create_default_context()}` (verify-full: certificate chain + hostname), in `db/engine.py` and `alembic/env.py`. The `TLS` setting (default `true`) turns it off only for the local test database.
- Check Neon's PgBouncer prepared-statement support and configure asyncpg's statement cache if needed.
- Consider a least-privilege **app role** (DML only) that is separate from the **migration role** (DDL).
- Branches: Neon `main` = production (the deployed app), and a `dev` branch for local development (`.env`). Make throwaway branches for risky migrations.

## Security requirements

Security is the core lesson of this project. Claude checks these in **every** review, against the milestone tag in brackets after each heading.

Security comes in layers that follow the milestones:
- **Baseline: always, from the first route.** It needs no setup, just correct code: Argon2id, enumeration-safe auth, Pydantic validation with length limits, response schemas, authorization checks in services, ORM-only queries, secrets only in env vars, CORS allowlist, and secure cookie flags.
- **Hardening: in H1 and later milestones.** Refresh rotation, CSRF, rate limiting, headers, tests, scanners.

`docs/security.md` keeps the full **"Known security gaps"** list (the README shows the top 5). Being honest about what isn't done yet is itself a good portfolio signal. Claude flags a missing later-milestone item only if it's actively dangerous in the current code.

**Passwords [M1; HIBP check in H1, built 2026-12-19]**
- Argon2id with OWASP-recommended parameters; rehash on login when the parameters change.
- Length 12–128, no composition rules, and a breached-password check via the HIBP k-anonymity API.
  - *Built 2026-12-19 (`feat/hibp-check`), register only:* rate limit → schema → HIBP → Argon2 → DB. Only the 5-char SHA-1 prefix leaves the server; `Add-Padding: true`, padded `:0` entries ignored, count ≥ 1 = breached, suffix compared case-insensitively, every line strictly `35 hex:digits` or the answer is unusable. **Fails closed:** timeout (3 s) → `504`, connection error / non-2xx / unusable body → `503`, each with a `warning` log; breached → `400` with an explicit message. `app/clients/hibp.py` decides "breached" and raises domain exceptions only (decided 2026-12-19). One shared `httpx.AsyncClient` from the lifespan on `app.state.client`. Login and existing accounts aren't checked (login warning: ideas backlog); M5's password change and reset must call it too. Details in `docs/design.md`.
- No user enumeration: unknown user and wrong password get the same response and similar timing (hash against a dummy hash). Password fields reject lone surrogates (category `Cs`) in the schema, so input that Argon2 can't encode is rejected before the email lookup, with the same `422` for every email (decided 2026-12-11). Only `Cs`: login must never be stricter than any rule register ever had, and register never filtered other characters.

**Tokens and sessions [M1: access JWT only; H1: everything else, built 2026-12-07 to 2026-12-10]**

The design below was worked out on 2026-12-07 (H1 step 3).
- **Session = family.** Each login on a device creates one `sessions` row. Every refresh token and every access token from that login belongs to it.
- **Access token:** a JWT. Pin the algorithm on decode, and validate `iss`, `aud`, `exp`, `iat`, `sub`, `jti`. It carries the session id as a **`sid` claim** (required on decode), and its lifetime is `JWT_ACCESS_TOKEN_LIFETIME`, 5–15 minutes.
- **Immediate revocation without Redis:** `get_current_user` already queries Postgres on every request, so it also checks that the `sid` session exists, belongs to the token's `sub`, isn't revoked and hasn't expired (one query; the `sub` binding means even a forged token can't pair one user's id with another user's live session). Revoking a session kills every access token carrying that `sid` on its next request, without waiting for `exp`.
  - Logging out by deleting the cookie only makes *that* browser forget its token. Revocation has to be server-side state.
  - A denylist of revoked `jti`s doesn't work: on "log out all devices" the server only knows the `jti` of the device that sent the request, never the thief's.
  - **Not** done: binding an access token to one specific refresh-token row. It gains almost nothing, because the real browser refreshes when that same access token expires, and after a device theft nobody refreshes at all. The kill switches are a session revoke + the `sid` check, and the short lifetime.
  - **Fails closed:** the check runs on the same Postgres as the user lookup, so if Postgres is down the request fails anyway. Fail open vs. closed becomes a real decision only in **M7**, once a check depends on Redis, which can be down while Postgres is up.
- **Refresh token:** opaque random value (`secrets.token_urlsafe`), stored **hashed** (SHA-256). It's **rotated on every `/refresh` call** (in practice whenever the access token has expired), not when the refresh token itself expires. Rotation sets the old row's `replaced_at` and issues a new access + refresh token, both in the **same session**.
  - **Concurrent rotation** (decided 2026-12-09): two requests with the same token at once. Marking the old row replaced is a **conditional** `UPDATE … WHERE replaced_at IS NULL`, and the code checks how many rows it updated. Under READ COMMITTED the second UPDATE waits for the first to commit, then re-checks its WHERE against the new row version and updates 0 rows. The loser is always a grace-window case (the token was replaced milliseconds ago), so it gets a 401 with no clock check. Without the condition, both would win and the session would end up with two live tokens.
  - **Considered, not done (yet):** a partial unique index on `refresh_tokens (session_id) WHERE replaced_at IS NULL`, so the DB itself enforces "one live token per session" and a future code path that forgets the condition fails with an `IntegrityError` instead of quietly creating a second live token. Skipped for now because the conditional UPDATE already covers the only write path. Adding it later needs a new migration (the tables came in revision `21c4c4fe60a6`, which is applied).
- **Reuse detection:** a refresh token that was **already replaced** and comes back to `/refresh` revokes the **whole session** (committed before the `401` is raised, so the rollback can't undo it). It will also be written to the audit log once that exists (M6). The server can't tell whether the thief or the real user sent it, so both lose it. If the thief refreshed first, the family revoke is what takes the thief's newer token away. An **expired** refresh token is simply rejected (401), with no revoke.
  - **Grace window** (decided 2026-12-08): a token replaced only **a few seconds** ago (two tabs refreshing at once) is not treated as reuse. The request is rejected with 401: **no revoke and no new token**. All tabs share one cookie jar, so the first tab's response has already set the new refresh and access cookies, and the second tab only has to retry. This keeps "only the newest row is live" true. Auth0 and Okta issue a new token inside their window instead (Okta defaults to 30 s, max 60 s), because their clients may hold tokens per tab. `replaced_at` makes the window possible.
    - **Residual risk, accepted:** if a thief rotates first and the real user presents the old token inside the window, the user is only rejected, so the theft isn't detected then. If the user then logs in again instead of retrying, that login revokes the thief's session (see "Login revokes this browser's previous session" below). What's left: the theft is never *detected* (no audit entry), and if the user never logs in again from that browser, the thief keeps the session. The short window keeps this unlikely.
    - **Frontend (F1):** a 401 from `/refresh` → retry the original request once with the cookies now in the jar. Only a second failure means "log in again".
    - **Login revokes this browser's previous session** (decided 2026-12-10). This closes the gap above: the user who logs in again instead of retrying still sends the old refresh token, and its whole family (including the thief's newer token) is revoked. Rules: only *this browser's* old session, never all of the user's sessions (or logging in on a phone would log out the laptop). It's identified by the refresh cookie, which reaches `/v1/auth/login` (`Path=/v1/auth`) and outlives the 15-minute access cookie. It's revoked regardless of the token's state (live, replaced or expired), but only if the session belongs to the user who is logging in (a shared browser may hold someone else's cookie). It runs **after** the password check (before it, the identity is only a claim), never overwrites an existing `revoked_at`, and never makes the login fail (a missing, garbage or unknown cookie is ignored).
- **Lifetimes:** a **30-day absolute cap** fixed at login (a sliding-only lifetime would let a thief who keeps rotating stay in forever) **plus a sliding idle timeout of 7 days** (`SESSION_IDLE_TIMEOUT`; every `/refresh` moves `slide_timeout_deadline` to now + 7 days). Either one ending → log in again.
- **Revocation triggers:** logout (this session), "log out all devices" (all of the user's sessions), revoking one device from the **sessions list**, password change (all sessions; **deferred to M5**, see the H1 list), and reuse detection (automatic).
- **Sessions list** (built 2026-12-10): `GET /v1/sessions/` lists the user's live sessions (not revoked, neither deadline passed), newest `last_used_at` first, with `current` marking the one making the request. `DELETE /v1/sessions/{session_id}` revokes one (`204`); a session that doesn't exist, isn't yours or is already revoked is the same `404` (ownership is in the `UPDATE`'s `WHERE`, and an existing `revoked_at` is never overwritten). Revoking your current session is allowed; its cookies aren't cleared, but the `sid` check rejects it on the next request (kept on purpose, decided 2026-12-10: the next request's `401` is enough, and `/logout` is the endpoint for "log me out here"). A session that has expired but was never revoked is revoked too and gets `204` (decided 2026-12-10: it's the user's own session, and marking it revoked is harmless). The device is a server-side string from `ua-parser` ("Chrome on Mac OS X", "curl", "Unknown device"); the raw user agent isn't returned. One line per device lets a user spot one they don't know and revoke only that one. `user_agent` and `ip` are for display and audit only, never for enforcement. Revoking on an IP change would log out every phone that switches from Wi-Fi to mobile data, and today the client controls the IP the server sees anyway (the XFF issue).
- **Cleanup (job in M6/M7; a known gap in `docs/security.md` until then):** a *replaced* row must stay until its session's deadlines (`absolute_expiry` / `slide_timeout_deadline`) have passed; there's no per-token expiry. If it's deleted earlier, a reused stolen token looks "unknown" instead of "reused", the family isn't revoked, and the thief keeps the newer token. Rows of *revoked* or expired sessions can go. For a very large table, look at time-based partitioning in Postgres (M7).

**Cookies, CSRF, CORS [cookies + CORS from M0/M1; CSRF in H1; CORS credentials in F1]**
- Cookies: `Secure`, `HttpOnly`, `SameSite=Lax`/`Strict`, never a `Domain` attribute (host-only; tests assert `domain == ""`).
  - Access cookie: `__Host-` prefix (requires `Secure`, **no** `Domain`, `Path=/`).
  - Refresh cookie (decided 2026-12-07): **`__Secure-`** prefix, `Path=/v1/auth`, so the browser sends it only to the auth routes (`/refresh`, `/login`, `/logout`, `/logout/all`), never to the rest of the API. Routes that don't need it stay outside `/v1/auth` (e.g. the sessions list lives at `/v1/sessions`). It can't be `__Host-`, because that prefix requires `Path=/`. `__Http-` would fit, but not every browser supports it (e.g. Safari), and where a prefix isn't supported it's only a name with no checks. Neither `__Secure-` nor `__Http-` forbids `Domain`, so keeping it host-only is the code's job.
- CSRF *(decided and built 2026-12-11, `feat/csrf`)*: **one global check** that rejects every unsafe method (`POST`/`PUT`/`PATCH`/`DELETE`) without a **required custom header**, with `403`. Why it works: an HTML form can't add a header, and a `fetch` with one must pass a CORS preflight, which only an allowlisted origin passes. So the header's strength *is* the exact CORS allowlist, which is why the allowlist is validated at startup in the same feature. Global instead of per-route so route #16 can't be forgotten (e.g. a body-less `POST` or an M4 `multipart` upload, both reachable by a plain form without a preflight).
  - *How (decided 2026-12-11):* an **app-level dependency** (`FastAPI(dependencies=[...])`), not middleware: it shows up in OpenAPI and raises ordinary FastAPI exceptions. It reads the header through `APIKeyHeader(auto_error=False)`, only so OpenAPI declares it and Swagger's **Authorize** button can send it (the demo keeps working); it is not a credential and any non-empty value passes. Accepted side effects: FastAPI parses the body before dependencies run, so malformed JSON gets `422` before the `403`, and unknown paths get `404`; in both cases no handler runs. Preflights never reach it (`CORSMiddleware` answers them).
  - *Deferred to RP (decided 2026-12-11):* a signed double-submit token bound to `sid`, and Fetch Metadata (`Sec-Fetch-Site`). Until frontend and API share one origin, the token would be served by a CORS-readable endpoint (so a CORS mistake breaks it together with the header), and our own frontend sends `Sec-Fetch-Site: same-site`, the same value as an attacker on a sibling subdomain. Behind the proxy both become independent layers.
  - Out of scope for any CSRF defense: XSS on an allowed origin (it can read everything). That's CSP and escaping (H1 headers step).
- CORS: explicit origin allowlist from `CORS_ORIGINS`, **never** `*`. Today: `allow_methods=["GET", "POST"]`, no credentials (there's no browser frontend yet). Built 2026-12-11 (with CSRF): a `Settings` validator rejects `*` and anything that isn't an exact origin `scheme://host[:port]` at startup; `http` origins only when `ENVIRONMENT=dev`, `https` in prod. Each origin must already be in the exact form a browser sends (lowercase/punycode host, no default port), because Starlette compares strings; `*` is rejected anywhere in an origin. An empty list is allowed (decided 2026-12-11: Starlette then allows no origin, which fails closed). *F1:* `allow_credentials=True`, add `PATCH`/`PUT`/`DELETE`, and `expose_headers=["Retry-After"]` (without it, frontend JavaScript can't read the wait on a `429`).
- **Same-site gotcha (F1):** `SameSite` cookies are only sent if the frontend and API are on the *same site*. `wyd.pages.dev` → `wyd-api.onrender.com` is cross-site, and login silently breaks. Fix it with a custom domain (`app.example.com` + `api.example.com`) or a reverse proxy. This is a key lesson.

**HTTP hardening [H1]**
- Security-headers middleware: CSP, HSTS, `X-Content-Type-Options: nosniff`, Referrer-Policy, `frame-ancestors 'none'`. *Deferred to F1:* Permissions-Policy (nothing on a JSON API uses browser features).
  - *Built 2026-12-18 (`feat/security-headers`):* CSP `default-src 'none'; frame-ancestors 'none'` on the API and a hash-based CSP for Swagger's `/docs`; `nosniff`, `Referrer-Policy: no-referrer`, `Cache-Control: no-store`; HSTS 2 years with `includeSubDomains`, no `preload`, production only; a route's own `Cache-Control` is kept; `/redoc` off. Order, outermost first: headers → CORS → global rate limit → TrustedHost → body limit. Details in `docs/design.md`.
- `TrustedHostMiddleware`, a request body size limit, and correct client IPs behind the platform proxy (uvicorn `--proxy-headers` / `--forwarded-allow-ips`, needed for rate limiting).
  - *Built 2026-12-18:* `ALLOWED_HOSTS` validated at startup (allowlist regex, never empty) (production: the Railway domain + `healthcheck.railway.app`); Starlette's `RequestBodyLimitMiddleware` at 16 KB (FastAPI 0.162 drops Starlette's `max_body_size` app setting, so it's added as a middleware).
  - `parse_ip_address` checks only the *format*, with `ipaddress`: it accepts a single host address and turns everything else into `None`: garbage, a CIDR range (`INET` would accept it and store a network) and an IPv6 zone id (`ipaddress` accepts it, `INET` rejects it).
  - *Measured 2026-12-12* (temporary logging probe on production): Railway's edge overwrites a client-sent `X-Real-IP` and replaces a client-sent `X-Forwarded-For` with `<real IP>, <Railway hop>`, with the header sent twice and over HTTP/1.1 too. On 2026-11-14 a fake `X-Forwarded-For` still got through, so Railway's undocumented `X-Forwarded-For` handling has changed at least once. Details in `docs/deployment.md`.
  - *Decided 2026-12-12, built 2026-12-15:* `get_valid_client_ip` reads `X-Real-IP`, the only client-IP header Railway documents (a contract, not an observation). In production the header is required: missing, or not a single host address → a generic `500` and one `error` log line (fail closed, no silent fallback to a spoofable source). In dev the header is ignored and the IP is `request.client.host`, so a bad IP is stored as `NULL` only in dev. It's the single source of the client IP for every feature (sessions list, rate limits). `--forwarded-allow-ips="*"` stays, because uvicorn still needs `X-Forwarded-Proto` for correct `https` redirects.
- Disable `/docs` in production once the frontend exists (F1). Until then the live docs *are* the demo.
- Errors: never send stack traces or internal details to the client. Use consistent error response shapes (baseline).
  - Built 2026-12-11: our own `RequestValidationError` handler returns `{"detail": [{loc, msg, type}]}` and never the raw `input` (the default echoed passwords and crashed on lone surrogates).

**Input and authorization [baseline, always]**
- Pydantic with `extra="forbid"`, a length limit on every string, and strict types where it makes sense.
- Display text (decided 2026-12-11): single-line fields reject `C*` plus `Zl`/`Zp` (U+2028/U+2029); multi-line fields (bio, post description) normalise `\r\n`, U+2028 and U+2029 to `\n` through one shared helper (`normalize_line_breaks`) and reject the rest.
- Only the ORM or bound parameters. **Never** build SQL with f-strings.
- **AuthZ in services.** Every resource access checks ownership, membership, or role (IDOR prevention). Blocked users can't DM or see each other's content.
- Negative cases like "user B cannot read user A's conversation" need tests, written together with the feature.

**Rate limiting and abuse [H1; per-connection limits in M3]**
- Login, register, refresh and 2FA: limit per IP **and** per account, with progressive backoff.
  - *Design decided 2026-12-12, built 2026-12-15/16 (branch `feat/rate-limits`). Numbers in `core/constants.py`: login email+IP 5/min + 10/h + 20/day, email 50/h, IP 30/min; register IP 5/h; refresh IP 60/min, session 10/min. Moving window, in-memory storage on `app.state`:*
    - **Login gets three limits:** email+IP (strict, escalating backoff made from stacked windows, e.g. per minute + per hour + per day), email alone (loose cap, stops one account being guessed from many IPs), and IP alone (loose cap, stops spraying from one source; loose because of shared IPs such as CGNAT). Distributed spraying from many IPs is left to the HIBP check.
    - **Backoff, never a hard lock:** a lock would let anyone who knows an email lock its owner out, and OWASP's escape route (log in via password reset) doesn't exist until M5.
    - **The key is the email exactly as the login lookup gets it:** the request schema lowercases it once, in Python (since 2026-12-29; `EmailStr` alone lowercases only the domain). Before that, the limiter used Python's `lower()` and the lookup Postgres', which differ for a few letters (`İ`), so one account could get several sets of counters. It's the same whether or not the account exists, so the limits keep login enumeration-safe.
    - **Test every limit, then count, before Argon2**: login first `test()`s every limit without counting. If any refuses: `429` with the longest wait among the refusing limits, and **no counter changes**. Only if all allow it are they `hit()`, and every `hit()` result is checked, raising on the first `False`. Why: counting refused attempts would fill the *other* limits: one IP could lock an email out for an hour from every IP, and a burst of 20 would lock an email+IP pair for 24 h. Why `hit()` is still checked: test-then-hit isn't atomic (there are awaits in between), so a concurrent request can take the last slot; `hit()` checks and takes the slot in one step and stays the authority. A race loser's earlier hits stay used (`limits` has no undo; `cost=-1` is a silent no-op), and its `Retry-After` may be shorter than the longest wait. Both accepted: it needs concurrent requests in a microsecond gap. An attempt over a limit never costs a hash. A successful login clears only the email+IP counter: clearing the account-wide one would reset a botnet's progress. An inactive account with the correct password doesn't clear it.
    - **Keys** (`utils/rate_limit_keys.py`): IPv6 keyed on its `/64` (one home connection owns all of it), an IPv4-mapped address on the IPv4 inside, `None` (dev only) on `unknown-ip`. Each limit has its own namespace.
    - **Where it runs:** a per-route dependency (it needs the validated email and swaps out cleanly in tests); clearing on success happens in the service after Argon2 verifies the password.
    - **Register and refresh** are limited too. `/health` is excluded from limits and from the `X-Real-IP` requirement, because Railway's healthcheck reaches it from inside Railway.
    - **Refresh is keyed per session**, because every successful rotation inserts a `refresh_tokens` row. The session is only known after the token lookup, so the check runs right after it, before anything is written (reuse detection's commit included). Refreshes that fail later (revoked, expired, reused) still use the slot. A `429` here skips reuse detection, so a thief holding the live token could delay it by up to a minute; accepted.
    - **Register** is limited in a dependency, so every attempt uses a slot, including a `409` (which reveals that an email is taken) and a `422`.
    - **Refresh is also keyed per IP** (decided 2026-12-16, built): a loose 60/min that runs before the token lookup, so garbage or missing tokens use a slot too. Loose because one device refreshes about 4 times an hour and a NAT (eduroam, CGNAT) puts many devices behind one IP. Raise it if real traffic gets near it.
    - **The `429` response:** one generic body for every limit, never naming which limit was hit or anything about the account. It does carry `Retry-After`. Hiding the wait wouldn't protect anything, because an attacker can find it by probing and the limits are in the public repo (Kerckhoffs's principle). Showing it helps real users, and the F1 frontend can display "try again in N s".
    - **`X-Real-IP` missing in production:** this can only happen if Railway's edge changed, because every public request passes through it and `/health` is excluded. The client gets a generic `500` that doesn't mention the header. The app logs a distinct `error`-level line, which works as an alarm that Railway's behaviour has changed.
    - **Tests:** a fresh limiter on `app.state` per test (`rate_limiter` fixture); `time-machine` moves `time.time()` for the windows (not `monotonic`, so the event loop keeps running; Postgres's `now()` doesn't move); the race test pauses inside the limiter's `test()` so ignoring a `hit()` result turns it red.
  - *Second branch, built 2026-12-16/17 (`feat/rate-limits-content`). Create post user 5/min + 50/day and IP 60/h; like + unlike user 30/min + 300/h; block + unblock user 10/min + 100/h; username change user 1/day; public reads user 60/min or, logged out, IP 100/min; global baseline IP 600/min:*
    - **Global baseline:** a pure ASGI middleware, so it also covers paths that match no route. Inside `CORSMiddleware` (preflights aren't counted), excludes `/health`, passes `websocket` and `lifespan` scopes through (what a WS handshake should do is an M3 decision).
    - **Test-then-hit lives in one function**, `rate_limit_test_raise_hit`; use it whenever more than one limit applies to a request. A single limit needs only `rate_limit_hit_raise_if_too_many`.
    - **The email + IP key is built only in `email_ip_identifiers`:** the login limit and the clear after a successful login must use the same order.
    - **Writes are keyed on the user** and run after authentication. Block + unblock have their own counter, so likes can never use up the budget for a safety action. Writes the handler rejects still use a slot.
    - **Username change:** `hit()` runs in the service after the flushed `UPDATE`, so a taken name is free (a hit can't be undone). A `test()` before the `UPDATE` refuses a user whose slot is used (added 2026-12-17 after the audit: without it, `409` vs `429` was a free username oracle, and every refusal still wrote). `hit()` stays the authority: a race loser's `UPDATE` is rolled back.
    - **Public reads share one budget per key.** A missing or defective cookie counts as logged out.
- *Planned (M3):* message send rate per WebSocket connection.

**WebSockets [M3]**
- Validate the `Origin` header on the handshake (Cross-Site WebSocket Hijacking).
- Authenticate at the handshake (cookie or a single-use short-lived WS ticket from an HTTP endpoint). Never put a JWT in the query string.
- Re-check authorization on every action. When the access token expires, force re-auth.
- Max frame/message size, and a typed Pydantic event envelope (`{"type": ..., "data": ...}`) validated per frame. Unknown event types are rejected.
- Heartbeat (ping/pong) with a timeout, and correct close codes (e.g. 1008 policy violation).

**Uploads (R2) [M4]**
- Private bucket, random object keys (never user-supplied filenames).
- Presigned PUT URLs with content-type and size conditions, and a short expiry.
- Post-upload validation: magic bytes, allowed formats, `Image.MAX_IMAGE_PIXELS` (decompression-bomb guard), and **re-encode with Pillow** to strip EXIF/GPS metadata.
- Serve chat images only to conversation members, through short-lived presigned GET URLs.

**2FA and OAuth [M5]**
- TOTP secret encrypted at rest (AES-GCM or Fernet, key from env). Backup codes are hashed and single-use. Prevent TOTP code replay.
- Step-up auth (password or TOTP) for sensitive actions: change email or password, disable 2FA, delete account.
- OAuth: authorization code flow with `state` + PKCE. Only link accounts on a **verified** provider email.

**Secrets and operations [baseline; scanners in H1; audit log in M6]**
- `.env` is gitignored, and only `example.env` is committed. Use `SecretStr` for secrets in settings. Production secrets live only in the hosting platform's env vars.
- gitleaks runs as a pre-commit hook (since H1). Still check `git diff --staged` before every commit.
- Log redaction: never log passwords, tokens, cookies, or full emails.
- Audit log for security events *(M6)*.
- `pip-audit` *(built, in CI)*, ruff's `S` security rules plus `PLE2502` for hidden bidirectional characters *(built, pre-commit and CI; decided 2026-12-22: no separate bandit)*, and gitleaks *(built, pre-commit and CI)*.

## Roadmap: milestones

Principles:
- **Walking skeleton first.** Deploy something trivial on day 1, then keep `main` deployable. Deploying early surfaces the hard problems (env vars, migrations, CORS, cookies across domains) while the app is still small.
- **Features first, then harden.** Write routes right away. Tooling and test setup come in **H1**, after there's enough code that manual testing hurts. That pain is part of the lesson.
- **Each milestone is a shippable demo.** Milestones are made of small feature branches (`feat/posts-crud`, `feat/likes`, …), not one giant branch.

**Definition of done for every milestone:**
1. All feature branches are merged into `main` via PRs.
2. It's deployed, and smoke-tested on the live URL.
3. The README and `docs/` are updated: what's live, how to try it, the design notes, and the known security gaps.
4. Claude has reviewed it against the security items tagged for this milestone or earlier.
5. `version` in `pyproject.toml` bumped to match (then `uv lock`), a git tag `vX.Y.0`, and a GitHub Release with short notes. This teaches semantic versioning.

### M0–M2: done
M0 walking skeleton (`v0.0.1`), M1 accounts (`v0.1.0`) and M2 social (`v0.2.0`) are built and deployed on Railway. Migrations run as a pre-deploy step using the direct Neon URL.

### H1: Hardening and safety net → `v0.3.0` (no new features): done 2026-12-29
Now that ~15 endpoints exist, manual re-testing hurts. That's the motivation. Do it in this order:
1. ✅ **Tooling:** ruff config, mypy (strict, fixing existing code), and pre-commit with gitleaks.
2. ✅ **Tests:** pytest + Docker Postgres. Every `TODO(test)` turned into a real test, including authz-negative and validation-negative tests.
3. ✅ **Auth hardening** (done 2026-12-19; password change deferred to M5):
   - ✅ a `sessions` table, refresh token rotation with reuse detection, the `sid` check in `get_current_user`, access token cut to 5–15 min (design: Security → Tokens and sessions)
   - ✅ a sessions list (+ revoking one session) and "log out all devices"
   - ✅ login revokes this browser's previous session (decided 2026-12-10)
   - ✅ fixes for the first full security audit (2026-12-11): `sid` bound to `sub`, client IP format check, lone surrogates (login oracle + `422` handler without `input`), `Zl`/`Zp` in display text
   - ✅ fixes for the full audit before `v0.3.0` (2026-12-29): one lowercase form of the email for login and its limits; logout falls back to the access token's session when the refresh cookie is missing or unknown
   - *deferred to M5 (decided 2026-12-10):* password change and revoking all sessions on it. A logged-in change only needs re-authentication with the current password, not email. It's deferred so that it's built together with M5's step-up auth, email verification and password reset (which does need email). Until then there's no endpoint, so no hole: just a missing feature (known gaps in `docs/security.md`).
   - ✅ CSRF (2026-12-11): required custom header on unsafe methods + CORS allowlist validated at startup; signed token and Fetch Metadata deferred to RP
   - ✅ rate limiting with backoff on register, login and refresh, plus the client IP from `X-Real-IP` (2026-12-16, `feat/rate-limits`: design in Security → Rate limiting)
   - ✅ per-user limits on posts, likes, blocks and username changes, limits on public reads, and a global per-IP baseline (2026-12-17, `feat/rate-limits-content`)
   - ✅ security headers, TrustedHost, and a body size limit (2026-12-18, `feat/security-headers`: see Security → HTTP hardening)
   - ✅ the HIBP breached-password check on register (2026-12-19, `feat/hibp-check`: see Security → Passwords)
4. ✅ **CI:** a GitHub Actions workflow on every PR and push to `main` (ruff, mypy, pytest, pip-audit when dependencies change; one final `ci-ok` job sums it up) *(built 2026-12-25)*. Also gitleaks, actionlint and zizmor, a daily pip-audit, and Dependabot with a 7-day cooldown *(built 2026-12-26)*. A ruleset on `main` requires a PR, up to date with `main`, with `Is CI ok?`, `gitleaks`, `Run actionlint` and `Run zizmor` green (no bypass), and Railway's "Wait for CI" is on *(built 2026-12-27)*.
   - *Decided 2026-12-19:* CI also gets a **Claude Code agent** (`anthropics/claude-code-action`). *Decided 2026-12-25 (built and live 2026-12-27):* it only reviews and explains, and never commits (`contents: read`). It runs only when the user writes `@claude` on a PR, so small PRs don't use it up. A review points out the problem and gives a solid hint instead of the fix, then asks about 3 questions on the PR's important design decisions; the user answers them in a local session, where Claude checks the answers. It uses the subscription's OAuth token rather than an API key: a leak would cost usage limits, not money. It's never a required check, so an outage can't block a merge.
   - *How it's limited (`.github/workflows/claude.yaml`, 2026-12-27):* only the repo owner can start it, checked by account ID in the job's `if:` and again by the action (write access). It starts on PR comments, diff-line comments and submitted reviews; the last two run the PR's version of the workflow. It uses `GITHUB_TOKEN`, not the Claude App's token, so the job's `permissions:` are the real limit. Permission mode `default` denies what no rule allows, and `claude_args` also denies editing and the four git commands the action allows through its own scripts (a denial in `.claude/settings.json` doesn't cover those). `.claude/ci-agent.md` replaces both `CLAUDE.md` files. One run at a time per PR; a second request waits.
   - *Decided 2026-12-25:* its comments are public, so it gives details only for problems the PR itself adds. For a security hole already on `main` it posts just a warning ("found something outside this PR, run the local security audit"), without saying what or where.
   - *Decided 2026-12-22:* pip-audit, because it's the established, stable tool (`uv audit` is still experimental); ruff's `S` rules alone, without bandit (of the four bandit rules ruff lacks, three are for PyTorch, Hugging Face and Django; the fourth, hidden bidirectional characters, is ruff's `PLE2502`, enabled 2026-12-25).
   - *Decided 2026-12-23:* branch protection also requires a PR to be up to date with `main` before merging, so two PRs that are green on their own can't break `main` together. Cost: other open PRs must be updated and re-checked after each merge.
   - *Decided 2026-12-25 (on since 2026-12-27):* Railway's "Wait for CI", so a merge deploys only when its checks are green.
   - *Decided 2026-12-27:* the scheduled pip-audit runs daily, not weekly, and pushes to `main` audit only when dependencies changed. Finding a vulnerability shouldn't depend on when someone pushes, and a newly published one shouldn't block an unrelated fix: the running version has it anyway. GitHub's Dependabot alerts and security updates, secret scanning and push protection are on too.
- **Why here:** WebSockets (M3) build on the *final* token design, so auth must be finished first.
- **Done when:** CI is green, the security regression tests exist, and the "Known security gaps" list in `docs/security.md` has shrunk.

### F1: Frontend foundation → `v0.4.0` (demo: a real UI)
- **Where the details are (since 2026-12-29):** the stack and its reasons in `../wyd-frontend/CLAUDE.md`, the order of work in `../wyd-frontend/docs/roadmap.md` (draft), the design in `../wyd-frontend/design/`.
- **Build:** `wyd-frontend/` (React + Vite + TS) with login/register, profile, feed, posting, and likes. It calls the API with `credentials: "include"` and sends the CSRF header. Deploy it as a static site.
- **Key lesson:** the **same-site cookie problem** (see Security → Cookies). Decided (2026-11-22): use Vite's dev proxy locally and a cheap custom domain (~$10/yr) for the deploy. The Go reverse proxy comes right after the MVP (see **RP** below). Set this up *before* debugging why login "doesn't work".
- **Open question for the frontend (found 2026-12-17):** the public reads never return `401`. With an expired access token they answer `200` as if logged out: no `is_liked`, no `logged-in` posts, and counted on the IP's budget. So "refresh on `401`" doesn't trigger there. The frontend has to refresh before the token expires, or notice that it expected to be logged in. A `429` is not that signal: it should wait for `Retry-After`.
- **People search, `GET /v1/users/search?q=` (*decided 2026-12-29, not built*):** without it a person can only be found through the feed or by typing their exact username. Logged-in users only, because an open search makes it easy to copy the whole user list. The page is designed for at least 2 characters and a match at the start of the username or of any word in the display name, ignoring case and accents. `search` is already a reserved username, and the route has to be registered before `/{username}`. *Open, for its design round:* the maximum number of results and their order, the rate limit, blocked people (in both directions), escaping `%` and `_` in the search text (`_` is legal in usernames), and the index: the unique one on `lower(username)` can't find a word inside a display name.
- **Open question, unblocking (found 2026-12-29):** a blocked user's profile answers `404` and no endpoint lists the people you've blocked, so a UI can't offer "unblock" later. Either add a small list endpoint in F1 or ship only an "Undo" right after blocking.
- After F1, disable `/docs` in production.

### M3: Realtime DMs → `v0.5.0` (demo: two browsers chatting live)
- **Backend:** direct conversations, messages, a WS endpoint (handshake auth + Origin check), an in-memory connection manager, persist-then-broadcast, history pagination, reconnect and resync, and per-connection rate limits. Write WS tests, including security tests.
- **Frontend:** a chat UI: a chat page, a messages corner with several small chat windows that stay open across pages and expand into the chat page, and "lit windows" (decided 2026-12-29, see `../wyd-frontend/design/README.md`): a member's window is lit if they sent a message in that chat within the last few minutes. That only needs message timestamps, so it doesn't wait for real presence, which stays in M6. Group chats get it in M4. With several chats open at once, one WebSocket has to serve them all: one connection per tab, messages routed by conversation id, one shared cache for the small window and the chat page. Message history needs cursor pagination from newest to oldest, because the chat loads older messages while scrolling up. *Say hi* on a profile opens a chat that may not exist yet. *New chat* in the chat list finds a person with the F1 people search (designed 2026-12-29). In both cases the chat is created with its first message, not when it's opened, and there can be only one direct chat between two people.
- **Learn:** the WebSocket protocol, event envelope design, CSWSH, asyncio concurrency, and why one worker is required for now.
- **Known prerequisite (found by the CSRF audit, 2026-12-11):** the global CSRF dependency (`csrf_custom_header_validation`) takes `request: Request`, and app-level dependencies also run on `@app.websocket` routes, so the first WS route fails its handshake with `TypeError`. Make it accept WebSocket connections (or skip them on purpose: a browser can't set custom headers on a WS handshake, so the Origin check is the CSWSH defense there).
- **Known prerequisite (found by the rate-limits audit, 2026-12-17):** the global rate-limit middleware passes `websocket` scopes through uncounted, so handshakes are unlimited. Harmless while there are no WS routes; once a handshake does authentication work, it needs a limit.

### M4: Groups and media → `v1.0.0` 🎉 MVP / portfolio launch
- **Build:** group chats (create, invite, kick, leave), roles and permissions, chat customization (name, icon, theme, emoji, per-member nicknames), message edit and soft delete. The R2 media pipeline for avatars, banners, post images and chat images.
- **Learn:** RBAC, presigned URLs, upload attacks, image processing.
- **Launch:** a polished README with an architecture diagram, screenshots, a security write-up (what you implemented and why), a demo account, and seed data.

### RP: Go reverse proxy → WYD `v1.1.0` (right after the MVP)
The immediate next step after `v1.0.0`, planned for mid-February to end of March 2027. The proxy is its own repo and the user's first Go project, hand-written. WYD's side of the switch ships as `v1.1.0`. Decided 2026-11-22; the full context is in `Projects/career-context.md`.
- **Why:** WYD's auth cookie is `SameSite=Strict`. If the frontend and the API sit on different hosting domains, they're cross-site, so the browser drops the cookie and login silently breaks.
- **Fix:** one origin. The proxy serves the React build and forwards `/api` and the WebSocket to FastAPI, so the cookie settings stay unchanged.
- **Open, the path prefix (found 2026-12-29):** the refresh cookie has `Path=/v1/auth`, and the browser compares it with the URL it sees. Behind an `/api` prefix (`/api/v1/auth/refresh`) the cookie would never be sent. Either forward `/v1` without a prefix, or change the cookie's path together with the proxy. Vite's dev proxy has the same constraint.
- **Proxy design:** config-driven, with routes defined in YAML. Must get right: WebSocket upgrades, forwarded headers, and locking down direct access to the backend.
- **WYD side:** trust forwarded headers only from the proxy (this replaces `--forwarded-allow-ips="*"`, which trusts every sender and leaves the client IP up to Railway's edge). The proxy then sets the client-IP header the app reads. Make the backend reachable only through the proxy. Re-check CORS, the WebSocket Origin check and TrustedHost for the single origin.
- **Safety net until then:** Vite's dev proxy locally and a cheap custom domain for the first deploy (F1), so a proxy bug can't break a demo.
- **Later:** it grows into project 2's API gateway: multi-service routing, JWT checks at the gate, rate limiting, request IDs and health checks.

### M7: Scale (right after the MVP, alongside RP)
Moved up from post-MVP on 2026-12-07.
- **Baseline load test first** (Locust or k6: check their current docs when we start). Never point it at the Neon/Railway production deploy (cost, quotas, real users). Use a local or staging stack.
- **Measure the limiter's clean-up cost** (found 2026-12-17, accepted until here): `limits`' in-memory storage walks through every counter again and again while requests come in. One IP can build up ~43,000 day-long counters with failed logins; measured on a laptop, that took ~70% of one core at 20 requests/s. Include a run with that many counters, before and after Redis.
- **Break it on purpose:** run 2 workers and watch chat and rate limiting break.
- **Fix:** Redis pub/sub for chat fan-out, Redis-backed rate limits.
- **Caching candidate:** the public profile body (read-heavy, the same for every viewer). Cache the *data*, never the access decision: `get_public_profile` keeps its per-viewer block check. Invalidate on PATCH `/me`, profile PATCH, rename (the cache key changes!) and deactivation. The feed is per-viewer, so it's not a first candidate: a stale cache after a block is a privacy leak.
- **Load test again** and compare against the baseline.

### Post-MVP (after RP and M7; not scheduled yet, order is flexible)
- **M5: Advanced auth:** TOTP 2FA + backup codes + step-up auth; OAuth with GitHub and Google. Also (moved here from H1 on 2026-12-10): **password change** (re-authenticate with the current password, revoke all sessions, email notification), **password reset** by email (single-use, expiring token), and **email verification** on register.
- **M6: Polish and observability:** typing indicators, read receipts, unread counts, presence, notifications; structlog JSON logs, request IDs, OpenTelemetry, audit log; a multi-stage non-root Dockerfile.
- **M8 (optional, at the very end, or saved for the next project): Cloud fundamentals.** WYD stays on Railway. Once the app is finished, learn the basics of one big cloud (AWS, Azure or Google Cloud) and try deploying WYD there: IAM and least privilege, networking (VPC, security groups), a container service (e.g. AWS ECS/App Runner, Azure Container Apps, Google Cloud Run), managed secrets, and billing alerts set up *before* anything else. The user decides at the end whether to do this here or in the next project.

### Ideas backlog (after the MVP, not scheduled)
Good ideas that would cost more than they're worth before `v1.0.0` (decided 2026-12-16: write them down instead of building them, so they're not forgotten and don't slow the MVP). The user picks from here after the MVP. Claude adds an idea here whenever one is parked, with the date and where it came from.
- **Account-age tiers for post creation** (2026-12-16, rate-limits design): accounts younger than ~24 h get a stricter post limit. Makes the multi-account (Sybil) attack slower without punishing established users. `users.created_at` already exists.
- **Duplicate-content detection for posts** (2026-12-16): a rate limit caps *how many*, not *how alike*. E.g. reject a post identical to one of the same user's recent posts.
- **Mutation testing in CI** (2026-12-16, coverage discussion): `mutmut` or similar, to automate the hand-made mutations used to prove tests can fail. Coverage only shows what never ran.
- **Partial unique index "one live refresh token per session"** (2026-12-09, considered): `refresh_tokens (session_id) WHERE replaced_at IS NULL`, so the DB enforces it even if a future code path forgets the conditional `UPDATE`.
- **Conditional like insert** (M2 known gap): `INSERT … SELECT … WHERE NOT EXISTS (block)` to close the like-vs-block race.
- **Warn on login when the password is breached** (2026-12-19, HIBP design): check the password against HIBP after a successful login and return a flag so the frontend can warn the user. Parked because the user can't act on it before password change exists (M5), it adds an outbound call to every login, and it would have to fail open (never block a login when HIBP is down). Best built together with M5's password change.
- **Formal PR review from the CI agent** (2026-12-25, CI agent design): approve or request changes, instead of only a comment. The Claude action can't do it itself. Our own workflow step could, after turning on GitHub's "Allow GitHub Actions to create and approve pull requests" setting. Parked because of the extra setup, and because text in a PR could trick the agent into approving.
- **Emoji ZWJ sequences in display text** (M1 known limitation): allow U+200D only inside valid emoji sequences (needs an emoji-sequence parser).

## Testing conventions (from H1)

Before H1, test ideas were marked with `# TODO(test): …`; all of them are now real tests. New untested cases can still get a `TODO(test)` note until the test exists.

- `pytest` + `pytest-asyncio`, with httpx `AsyncClient` over the ASGI transport against the Postgres from `compose.yaml` (built with Alembic, not `create_all`, because of the triggers), and a transaction rollback per test. `conftest.py` refuses to run unless `TEST_DATABASE_URL` points at `db_testing` on localhost.
- No test reaches the network: the `hibp_client` fixture gives every test a fake HIBP (`httpx.MockTransport` on `app.state.client`); a test that needs another answer passes its own handler (`recording_handler` in `tests/helpers.py` records the requests).
- Every endpoint gets at least a happy-path test, an **authz-negative** test (wrong user or not logged in), and a **validation-negative** test.
- WebSocket tests *(M3)* use Starlette's `TestClient.websocket_connect`.
- **Security regression tests are mandatory:** refresh token reuse, IDOR, missing CSRF header (unsafe-route sweep) and rate limit triggers (race, backoff windows, lockout regressions), HIBP privacy (nothing but the 5-char prefix leaves the server) and fail-closed *(exist)*; bad `Origin` on WS *(M3)*, oversized uploads *(M4)*.
- Never run tests against the Neon database.

## Teaching reminders for Claude

- **At the start of a milestone or feature:** name the concepts to learn, link the docs to read, and remind the user to create a branch (suggest a name). Keep the setup minimal: only what this milestone needs.
- **During work:** answer with explanations and hints. Ask what the user thinks before revealing the solution.
- **At a checkpoint:** remind the user to commit and suggest a Conventional Commit message.
- **At the end of a feature branch:** remind the user to open a PR, self-review the diff, and merge into `main`.
- **At the end of a milestone:** walk through the definition of done: deploy, smoke-test live, README, a security review against the items tagged for this milestone, then tag + GitHub Release.
- **Scope creep:** if the user starts pulling in a later milestone's work, point it out and ask whether it's worth doing now. Shipping the current demo comes first.
