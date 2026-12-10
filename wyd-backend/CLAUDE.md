# wyd-backend

FastAPI backend for WYD. The project-wide rules in `../CLAUDE.md` apply here too: **Claude teaches and reviews, and writes only the repetitive part of an agreed split** (the user writes anything that teaches something new), and the user does all git operations.

## Commands

```bash
# From M0/M1
uv sync                                            # install deps from uv.lock
uv run fastapi dev                                 # dev server with reload (entrypoint: app/main.py)
uv run alembic revision --autogenerate -m "msg"    # create a migration (always review it!)
uv run alembic upgrade head                        # apply migrations

# From H1 (hardening milestone)
docker compose up -d                               # local Postgres for tests
uv run pytest                                      # tests
uv run ruff check --fix && uv run ruff format      # lint + format (until H1: just the ruff editor extension)
uv run mypy app                                    # type check (strict)
uv run pip-audit                                   # known-vulnerable dependencies
uv run bandit -r app                               # static security analysis
```

Entrypoint: once the code moves to `app/main.py`, point the FastAPI CLI at it with `[tool.fastapi] entrypoint = "app.main:app"` in `pyproject.toml` (check the current FastAPI CLI docs), or pass the path explicitly: `uv run fastapi dev app/main.py`.

Add dependencies with `uv add <pkg>` / `uv add --dev <pkg>`. Never edit `uv.lock` by hand.

## Stack and versions

Latest on PyPI as of 2026-10-24. Before adding a package, check the current version and changelog. Claude must verify the current docs for these libraries instead of relying on memory.

**Just-in-time tooling:** add a package in the milestone where it's first needed (the "Added in" column), not up front. Each tool should solve a problem the user can already feel.

| Purpose | Package | Version | Added in |
|---|---|---|---|
| Runtime | Python | 3.14 | M0 |
| Web framework | `fastapi[standard]` (starlette 1.10, uvicorn 0.54, websockets 17.3) | 0.162.0 | M0 |
| Validation / settings | `pydantic` / `pydantic-settings` / `email-validator` | 2.14.1 / 2.16.1 / 2.3.0 | M0 / M0 / M1 |
| ORM / migrations | `sqlalchemy[asyncio]` / `alembic` | 2.1.6 / 1.20.1 | M0 / M1 |
| DB driver | `asyncpg` | 0.32.0 | M0 |
| Password hashing | `argon2-cffi` (Argon2id) | 25.1.0 | M1 |
| JWT | `pyjwt[crypto]` | 2.15.1 | M1 |
| Rate limiting | `limits` (in-memory now, Redis in M7) | 5.8.0 | H1 |
| Dev: tests | `pytest` / `pytest-asyncio` / `httpx` / `testcontainers[postgres]` | 9.1.1 / 1.4.0 / 0.28.1 / 4.15.0 | H1 |
| Dev: quality | `ruff` / `mypy` | 0.17.2 / 2.4.0 | H1 (ruff editor extension from day 1) |
| Dev: security | `bandit` / `pip-audit` (+ `pre-commit` with gitleaks) | 1.9.4 / 2.10.1 | H1 |
| Object storage (Cloudflare R2, S3 API) | `aioboto3` | 15.5.0 | M4 |
| Image processing | `pillow` | 13.0.0 | M4 |
| Encryption at rest (TOTP secrets) | `cryptography` | 50.0.2 | M5 |
| 2FA / OAuth | `pyotp` / `authlib` | 2.10.0 / 1.9.1 | M5 |
| Logging / tracing | `structlog` / `opentelemetry-sdk` | 26.1.0 / 1.45.1 | M6 |

Database: **PostgreSQL on Neon.** Redis is intentionally **not** used yet. WebSocket connections and rate-limit counters live in memory, which only works with a **single process**, so deploy with one worker. Introducing Redis is a planned lesson in M7.

**Write type hints from day 1**, even though mypy only arrives in H1. Typing as you go makes turning on strict mode later a small cleanup instead of a rewrite.

## Architecture: organized by technical layer

```
wyd-backend/
├── app/
│   ├── main.py            # app factory, lifespan, middleware, router registration
│   ├── core/              # config.py (pydantic-settings, SecretStr), security.py (hashing, JWT, CSRF),
│   │                      # exceptions.py, logging.py, constants.py
│   ├── db/                # engine.py, session.py (async_sessionmaker), base.py (DeclarativeBase + naming convention)
│   ├── models/            # SQLAlchemy ORM models, one file per aggregate (user.py, post.py, conversation.py…)
│   ├── schemas/           # Pydantic request/response models (Create / Update / Read split)
│   ├── repositories/      # DB queries only, no business rules
│   ├── services/          # business logic + authorization checks; calls repositories
│   ├── routes/v1/         # thin HTTP routers: parse → call service → return schema
│   ├── websockets/        # connection manager, event envelope schemas, WS router, event handlers
│   ├── dependencies/      # get_db, get_current_user, require_csrf, pagination, rate-limit deps
│   ├── middleware/        # security headers, request ID, body size limit
│   └── utils/
├── alembic/ + alembic.ini
├── tests/                 # unit/, integration/, conftest.py
├── docker-compose.yml     # Postgres for tests
├── .env.example           # every setting with dummy values, committed
├── .env                   # real secrets, NEVER committed
└── pyproject.toml
```

**Layer rules** (Claude points out violations in reviews):
- Dependency direction: `routes → services → repositories → models`. Never the other way round.
- Routes contain no DB queries and no business logic.
- Services know nothing about HTTP (no `Request`, no `HTTPException`). They raise domain exceptions, which handlers in `core/exceptions.py` map to HTTP responses.
- ORM models never leave the API. Responses are always Pydantic schemas (`response_model`), so fields like `password_hash` can't leak.
- Async all the way: async engine and sessions, and no blocking I/O in request handlers. CPU-heavy work (Argon2 hashing, Pillow) runs in a thread pool (`anyio.to_thread.run_sync`).

## Data model sketch

The user designs the models; Claude reviews them.

- `users`: email (unique, case-insensitive), username (unique), password_hash (nullable for OAuth-only users), email_verified, is_active, timestamps
- `sessions` (one row = one login on one device = one refresh-token family; decided 2026-12-07): user_id, revoked_at, absolute expiry (30 days from login), whatever the sliding idle timeout needs (length and column still to decide), user_agent, ip (display and audit only), created_at. These facts describe the *session*, so they're stored once here and not repeated on every token row.
- `refresh_tokens` (decided 2026-12-08): session_id (= the family, indexed for the `ON DELETE CASCADE`), token_hash (SHA-256 hex, primary key), replaced_at (NULL while live), created_at. One row per issued token. Only the newest row of a session is live. No per-token `expires_at`: the session's deadlines already bound the live token, and replaced tokens are dead anyway.
- `oauth_accounts`: user_id, provider, provider_user_id (unique together)
- `user_totp`: encrypted secret, enabled_at, hashed single-use backup codes
- `user_profiles` / settings: display name, bio, pronouns, avatar, banner, accent color, theme, status text, privacy (who can DM me / see my posts)
- `user_blocks`
- `posts`, `post_likes` (composite PK `(user_id, post_id)` makes a like idempotent)
- `media`: owner, object key, mime, size, width/height, status (`pending` / `ready` / `rejected`)
- `conversations`: type (`direct` | `group`), name, icon, theme/emoji/wallpaper
- `conversation_members`: role (`owner` | `admin` | `member`), nickname, muted_until, last_read_message_id
- `messages`: conversation_id, sender_id, type (`text` | `image`), body, media_id, edited_at, deleted_at (soft delete)
- `audit_log`: security events (login, failed login, token reuse, 2FA changes, password change…)

Conventions: choose UUIDv7 or bigint IDs (Claude explains the tradeoffs), `timestamptz` everywhere (`created_at`/`updated_at`), a constraint naming convention on `MetaData` (so Alembic migrations are stable), **keyset (cursor) pagination** for feeds and message history (no `OFFSET`), and indexes for every foreign key and every common query.

## Neon notes

- Use the **pooled** connection string for the app and the **direct** (non-pooled) one for Alembic migrations.
- asyncpg doesn't understand `?sslmode=require`. Pass TLS via `connect_args={"ssl": "require"}` (a common gotcha).
- Check Neon's PgBouncer prepared-statement support and configure asyncpg's statement cache if needed.
- Consider a least-privilege **app role** (DML only) that is separate from the **migration role** (DDL).
- Branches: Neon `main` = production (the deployed app), and a `dev` branch for local development (`.env`). Make throwaway branches for risky migrations.

## Security requirements

Security is the core lesson of this project. Claude checks these in **every** review, against the milestone tag in brackets after each heading.

Security comes in layers that follow the milestones:
- **Baseline: always, from the first route.** It needs no setup, just correct code: Argon2id, enumeration-safe auth, Pydantic validation with length limits, response schemas, authorization checks in services, ORM-only queries, secrets only in env vars, CORS allowlist, and secure cookie flags.
- **Hardening: in H1 and later milestones.** Refresh rotation, CSRF, rate limiting, headers, tests, scanners.

Until H1, the README keeps a **"Known security gaps"** list. Being honest about what isn't done yet is itself a good portfolio signal. Before H1, Claude flags a missing H1 item only if it's actively dangerous in the current code.

**Passwords [M1; HIBP check in H1]**
- Argon2id with OWASP-recommended parameters; rehash on login when the parameters change.
- Length 12–128, no composition rules, and a breached-password check via the HIBP k-anonymity API.
- No user enumeration: unknown user and wrong password get the same response and similar timing (hash against a dummy hash).

**Tokens and sessions [M1: access JWT only; H1: everything else]**

The design below was worked out on 2026-12-07 (H1 step 3). It replaces the earlier sketch.
- **Session = family.** Each login on a device creates one `sessions` row. Every refresh token and every access token from that login belongs to it.
- **Access token:** a JWT. Pin the algorithm on decode, and validate `iss`, `aud`, `exp`, `iat`, `sub`, `jti`. From H1 it carries the session id as a **`sid` claim**, and its lifetime drops to 5–15 minutes (M1's ~60 min was an accepted known gap).
- **Immediate revocation without Redis:** `get_current_user` already queries Postgres on every request, so it also checks that the `sid` session exists, isn't revoked and hasn't expired. Revoking a session kills every access token carrying that `sid` on its next request, without waiting for `exp`.
  - Logging out by deleting the cookie only makes *that* browser forget its token. Revocation has to be server-side state.
  - A denylist of revoked `jti`s doesn't work: on "log out all devices" the server only knows the `jti` of the device that sent the request, never the thief's.
  - **Not** done: binding an access token to one specific refresh-token row. It gains almost nothing, because the real browser refreshes when that same access token expires, and after a device theft nobody refreshes at all. The kill switches are a session revoke + the `sid` check, and the short lifetime.
  - **Fails closed:** the check runs on the same Postgres as the user lookup, so if Postgres is down the request fails anyway. Fail open vs. closed becomes a real decision only in **M7**, once a check depends on Redis, which can be down while Postgres is up.
- **Refresh token:** opaque random value (`secrets.token_urlsafe`), stored **hashed** (SHA-256). It's **rotated on every `/refresh` call** (in practice whenever the access token has expired), not when the refresh token itself expires. Rotation sets the old row's `replaced_at` and issues a new access + refresh token, both in the **same session**.
  - **Concurrent rotation** (decided 2026-12-09): two requests with the same token at once. Marking the old row replaced is a **conditional** `UPDATE … WHERE replaced_at IS NULL`, and the code checks how many rows it updated. Under READ COMMITTED the second UPDATE waits for the first to commit, then re-checks its WHERE against the new row version and updates 0 rows. The loser is always a grace-window case (the token was replaced milliseconds ago), so it gets a 401 with no clock check. Without the condition, both would win and the session would end up with two live tokens.
  - **Considered, not done (yet):** a partial unique index on `refresh_tokens (session_id) WHERE replaced_at IS NULL`, so the DB itself enforces "one live token per session" and a future code path that forgets the condition fails with an `IntegrityError` instead of quietly creating a second live token. Skipped for now because the conditional UPDATE already covers the only write path. Adding it later needs a new migration (`6f85105` is applied).
- **Reuse detection:** a refresh token that was **already replaced** and comes back to `/refresh` revokes the **whole session** and is logged to the audit log. The server can't tell whether the thief or the real user sent it, so both lose it. If the thief refreshed first, the family revoke is what takes the thief's newer token away. An **expired** refresh token is simply rejected (401), with no revoke.
  - **Grace window** (decided 2026-12-08): a token replaced only **a few seconds** ago (two tabs refreshing at once) is not treated as reuse. The request is rejected with 401: **no revoke and no new token**. All tabs share one cookie jar, so the first tab's response has already set the new refresh and access cookies, and the second tab only has to retry. This keeps "only the newest row is live" true. Auth0 and Okta issue a new token inside their window instead (Okta defaults to 30 s, max 60 s), because their clients may hold tokens per tab. `replaced_at` makes the window possible.
    - **Residual risk, accepted:** if a thief rotates first and the real user presents the old token inside the window, the user is only rejected, so the theft isn't detected then. If the user then logs in again instead of retrying, the thief's session used to live on until its deadlines, a manual revoke (sessions list) or "log out all devices"; since 2026-12-10 that login revokes it (see "Login revokes this browser's previous session" below). What's left: the theft is never *detected* (no audit entry), and if the user never logs in again from that browser, the thief keeps the session. The short window keeps this unlikely.
    - **Frontend (F1):** a 401 from `/refresh` → retry the original request once with the cookies now in the jar. Only a second failure means "log in again".
    - **Login revokes this browser's previous session** (decided 2026-12-10). This closes the gap above: the user who logs in again instead of retrying still sends the old refresh token, and its whole family (including the thief's newer token) is revoked. Rules: only *this browser's* old session, never all of the user's sessions (or logging in on a phone would log out the laptop). It's identified by the refresh cookie, which reaches `/v1/auth/login` (`Path=/v1/auth`) and outlives the 15-minute access cookie. It's revoked regardless of the token's state (live, replaced or expired), but only if the session belongs to the user who is logging in (a shared browser may hold someone else's cookie). It runs **after** the password check (before it, the identity is only a claim), never overwrites an existing `revoked_at`, and never makes the login fail (a missing, garbage or unknown cookie is ignored).
- **Lifetimes:** a **30-day absolute cap** fixed at login (a sliding-only lifetime would let a thief who keeps rotating stay in forever) **plus a sliding idle timeout of 7 days** (`SESSION_IDLE_TIMEOUT`; every `/refresh` moves `slide_timeout_deadline` to now + 7 days). Either one ending → log in again.
- **Revocation triggers:** logout (this session), "log out all devices" (all of the user's sessions), revoking one device from the **sessions list**, password change (all sessions; **deferred to M5**, see the H1 list), and reuse detection (automatic).
- **Sessions list:** one line per device ("Chrome on macOS, last used 2 h ago"), so a user can spot a device they don't know and revoke only that one. `user_agent` and `ip` are for display and audit only, never for enforcement. Revoking on an IP change would log out every phone that switches from Wi-Fi to mobile data, and today the client controls the IP the server sees anyway (the XFF issue).
- **Cleanup (job in M6/M7; README known gap until then):** a *replaced* row must stay until its session's deadlines (`absolute_expiry` / `slide_timeout_deadline`) have passed; there's no per-token expiry. If it's deleted earlier, a reused stolen token looks "unknown" instead of "reused", the family isn't revoked, and the thief keeps the newer token. Rows of *revoked* or expired sessions can go. For a very large table, look at time-based partitioning in Postgres (M7).

**Cookies, CSRF, CORS [cookies + CORS from M0/M1; CSRF in H1]**
- Cookies: `Secure`, `HttpOnly`, `SameSite=Lax`/`Strict`, never a `Domain` attribute (host-only; tests assert `domain == ""`).
  - Access cookie: `__Host-` prefix (requires `Secure`, **no** `Domain`, `Path=/`).
  - Refresh cookie (decided 2026-12-07): **`__Secure-`** prefix, `Path=/v1/auth`, so the browser sends it only to the auth routes (`/refresh`, `/login`, `/logout`, `/logout/all`), never to the rest of the API. Routes that don't need it stay outside `/v1/auth` (e.g. the sessions list lives at `/v1/sessions`). It can't be `__Host-`, because that prefix requires `Path=/`. `__Http-` would fit, but not every browser supports it (e.g. Safari), and where a prefix isn't supported it's only a name with no checks. Neither `__Secure-` nor `__Http-` forbids `Domain`, so keeping it host-only is the code's job.
- CSRF: signed double-submit token plus a required custom header on all state-changing requests.
- CORS: explicit origin allowlist (the Vite dev origin), `allow_credentials=True`, **never** `*`.
- **Same-site gotcha (F1):** `SameSite` cookies are only sent if the frontend and API are on the *same site*. `wyd.pages.dev` → `wyd-api.onrender.com` is cross-site, and login silently breaks. Fix it with a custom domain (`app.example.com` + `api.example.com`) or a reverse proxy. This is a key lesson.

**HTTP hardening [H1]**
- Security-headers middleware: CSP, HSTS, `X-Content-Type-Options: nosniff`, Referrer-Policy, Permissions-Policy, `frame-ancestors 'none'`.
- `TrustedHostMiddleware`, a request body size limit, and correct client IPs behind the platform proxy (uvicorn `--proxy-headers` / `--forwarded-allow-ips`, needed for rate limiting).
- Disable `/docs` in production once the frontend exists (F1). Until then the live docs *are* the demo.
- Errors: never send stack traces or internal details to the client. Use consistent error response shapes (baseline).

**Input and authorization [baseline, always]**
- Pydantic with `extra="forbid"`, a length limit on every string, and strict types where it makes sense.
- Only the ORM or bound parameters. **Never** build SQL with f-strings.
- **AuthZ in services.** Every resource access checks ownership, membership, or role (IDOR prevention). Blocked users can't DM or see each other's content.
- Negative cases like "user B cannot read user A's conversation" need tests. Before H1, check them by hand and leave a `# TODO(test): …` comment so they're easy to find with grep later.

**Rate limiting and abuse [H1; per-connection limits in M3]**
- Login, register, refresh and 2FA: limit per IP **and** per account, with progressive backoff or temporary lockout.
- Message send rate per WebSocket connection; post and like rate per user.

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
- `.env` is gitignored, and only `.env.example` is committed. Use `SecretStr` for secrets in settings. Production secrets live only in the hosting platform's env vars.
- Until gitleaks arrives in H1: check `git diff --staged` before every commit.
- Log redaction: never log passwords, tokens, cookies, or full emails.
- Audit log for security events.
- `pip-audit`, `bandit`, and a gitleaks pre-commit hook, which also run in CI.

## Roadmap: milestones

Principles:
- **Walking skeleton first.** Deploy something trivial on day 1, then keep `main` deployable. Deploying early surfaces the hard problems (env vars, migrations, CORS, cookies across domains) while the app is still small.
- **Features first, then harden.** Write routes right away. Tooling and test setup come in **H1**, after there's enough code that manual testing hurts. That pain is part of the lesson.
- **Each milestone is a shippable demo.** Milestones are made of small feature branches (`feat/posts-crud`, `feat/likes`, …), not one giant branch.

**Definition of done for every milestone:**
1. All feature branches are merged into `main` via PRs.
2. It's deployed, and smoke-tested on the live URL.
3. The README is updated: what's live, how to try it, and the known security gaps.
4. Claude has reviewed it against the security items tagged for this milestone or earlier.
5. A git tag `vX.Y.0` and a GitHub Release with short notes. This teaches semantic versioning.

### M0: Walking skeleton → `v0.0.1` (aim: 1–2 evenings)
- **Build:** move to `app/main.py`, set up pydantic-settings config + `.env` / `.env.example`, an async SQLAlchemy engine to Neon, `GET /health` that runs `SELECT 1`, and CORS.
- **Deploy:** Render or Railway (check current free tiers and WebSocket support). Auto-deploy from `main` with env vars set in the dashboard, a single uvicorn worker, and Neon branches `main` (prod) and `dev` (local).
- **Learn:** ASGI/uvicorn, 12-factor config, the async engine/session lifecycle, Neon pooled vs. direct connections, and how the platform builds a uv project.
- **Done when:** the public `/health` returns OK, including the DB check.

### M1: Accounts → `v0.1.0` (demo: live Swagger `/docs`)
- **Build:** `User` model + Alembic (first migration; migrations run as a pre-deploy step using the direct Neon URL), register, login, logout, `GET/PATCH /users/me`, and `GET /users/{username}`. Argon2id. An access JWT in an httpOnly cookie, and a `get_current_user` dependency. Basic profile fields: display name, bio, pronouns, accent color, theme.
- **Learn:** Alembic autogenerate (and *reviewing* what it generates), Argon2id, JWT anatomy and validation, cookie flags, dependency injection, Create/Read/Update schemas, layering.
- **Manual testing:** Swagger UI, plus a committed `requests.http` file (VS Code REST Client or the JetBrains HTTP client) that doubles as API documentation.

### M2: Social → `v0.2.0` (demo: live Swagger `/docs`)
- **Build:** posts CRUD, idempotent like/unlike, a keyset-paginated feed, a user's posts, blocking, and a privacy setting for who can see posts.
- **Learn:** relationships, N+1 queries and eager loading, keyset pagination, unique constraints and race conditions, authorization/IDOR in services, counting likes (a denormalized counter vs. `COUNT(*)`).

### H1: Hardening and safety net → `v0.3.0` (no new features)
Now that ~15 endpoints exist, manual re-testing hurts. That's the motivation. Do it in this order:
1. **Tooling:** ruff config, mypy (strict, fixing existing code), and pre-commit with gitleaks.
2. **Tests:** pytest + Docker Postgres. Turn every `TODO(test)` into a real test, including authz-negative and validation-negative tests.
3. **Auth hardening:**
   - a `sessions` table, refresh token rotation with reuse detection, the `sid` check in `get_current_user`, access token cut to 5–15 min (design: Security → Tokens and sessions)
   - a sessions list and "log out all devices"
   - *deferred to M5 (decided 2026-12-10):* password change and revoking all sessions on it. A logged-in change only needs re-authentication with the current password, not email. It's deferred so that it's built together with M5's step-up auth, email verification and password reset (which does need email). Until then there's no endpoint, so no hole: just a missing feature (README known gaps).
   - CSRF
   - rate limiting with backoff on auth endpoints, plus correct client IPs behind the proxy
   - security headers, TrustedHost, and a body size limit
   - the HIBP breached-password check
4. **CI:** a GitHub Actions workflow on every PR (ruff, mypy, pytest, pip-audit, bandit), and branch protection on `main` that requires it to pass.
- **Why here:** WebSockets (M3) build on the *final* token design, so auth must be finished first.
- **Done when:** CI is green, the security regression tests exist, and the "Known security gaps" list in the README has shrunk.

### F1: Frontend foundation → `v0.4.0` (demo: a real UI)
- **Build:** start `wyd-frontend/` (React + Vite + TS; write its own CLAUDE.md first) with login/register, profile, feed, posting, and likes. It calls the API with `credentials: "include"` and sends the CSRF header. Deploy it as a static site.
- **Key lesson:** the **same-site cookie problem** (see Security → Cookies). Decided (2026-11-22): use Vite's dev proxy locally and a cheap custom domain (~$10/yr) for the deploy. The Go reverse proxy comes right after the MVP (see **RP** below). Set this up *before* debugging why login "doesn't work".
- After F1, disable `/docs` in production.

### M3: Realtime DMs → `v0.5.0` (demo: two browsers chatting live)
- **Backend:** direct conversations, messages, a WS endpoint (handshake auth + Origin check), an in-memory connection manager, persist-then-broadcast, history pagination, reconnect and resync, and per-connection rate limits. Write WS tests, including security tests.
- **Frontend:** a chat UI.
- **Learn:** the WebSocket protocol, event envelope design, CSWSH, asyncio concurrency, and why one worker is required for now.

### M4: Groups and media → `v1.0.0` 🎉 MVP / portfolio launch
- **Build:** group chats (create, invite, kick, leave), roles and permissions, chat customization (name, icon, theme, emoji, per-member nicknames), message edit and soft delete. The R2 media pipeline for avatars, banners, post images and chat images.
- **Learn:** RBAC, presigned URLs, upload attacks, image processing.
- **Launch:** a polished README with an architecture diagram, screenshots, a security write-up (what you implemented and why), a demo account, and seed data.

### RP: Go reverse proxy → WYD `v1.1.0` (right after the MVP)
The immediate next step after `v1.0.0`, planned for mid-February to end of March 2027. The proxy is its own repo and the user's first Go project, hand-written. WYD's side of the switch ships as `v1.1.0`. Decided 2026-11-22; the full context is in `Projects/career-context.md`.
- **Why:** WYD's auth cookie is `SameSite=Strict`. If the frontend and the API sit on different hosting domains, they're cross-site, so the browser drops the cookie and login silently breaks.
- **Fix:** one origin. The proxy serves the React build and forwards `/api` and the WebSocket to FastAPI, so the cookie settings stay unchanged.
- **Proxy design:** config-driven, with routes defined in YAML. Must get right: WebSocket upgrades, forwarded headers, and locking down direct access to the backend.
- **WYD side:** trust forwarded headers only from the proxy (this replaces `--forwarded-allow-ips="*"`, which lets clients spoof their IP). Make the backend reachable only through the proxy. Re-check CORS, the WebSocket Origin check and TrustedHost for the single origin.
- **Safety net until then:** Vite's dev proxy locally and a cheap custom domain for the first deploy (F1), so a proxy bug can't break a demo.
- **Later:** it grows into project 2's API gateway: multi-service routing, JWT checks at the gate, rate limiting, request IDs and health checks.

### M7: Scale (right after the MVP, alongside RP)
Moved up from post-MVP on 2026-12-07.
- **Baseline load test first** (Locust or k6: check their current docs when we start). Never point it at the Neon/Railway production deploy (cost, quotas, real users). Use a local or staging stack.
- **Break it on purpose:** run 2 workers and watch chat and rate limiting break.
- **Fix:** Redis pub/sub for chat fan-out, Redis-backed rate limits.
- **Caching candidate:** the public profile body (read-heavy, the same for every viewer). Cache the *data*, never the access decision: `get_public_profile` keeps its per-viewer block check. Invalidate on PATCH `/me`, profile PATCH, rename (the cache key changes!) and deactivation. The feed is per-viewer, so it's not a first candidate: a stale cache after a block is a privacy leak.
- **Load test again** and compare against the baseline.

### Post-MVP (after RP and M7; not scheduled yet, order is flexible)
- **M5: Advanced auth:** TOTP 2FA + backup codes + step-up auth; OAuth with GitHub and Google. Also (moved here from H1 on 2026-12-10): **password change** (re-authenticate with the current password, revoke all sessions, email notification), **password reset** by email (single-use, expiring token), and **email verification** on register.
- **M6: Polish and observability:** typing indicators, read receipts, unread counts, presence, notifications; structlog JSON logs, request IDs, OpenTelemetry, audit log; a multi-stage non-root Dockerfile.
- **M8 (optional, at the very end, or saved for the next project): Cloud fundamentals.** WYD stays on Railway. Once the app is finished, learn the basics of one big cloud (AWS, Azure or Google Cloud) and try deploying WYD there: IAM and least privilege, networking (VPC, security groups), a container service (e.g. AWS ECS/App Runner, Azure Container Apps, Google Cloud Run), managed secrets, and billing alerts set up *before* anything else. The user decides at the end whether to do this here or in the next project.

## Testing conventions (from H1)

Before H1, test by hand with Swagger and `requests.http`, and mark test ideas with `# TODO(test): …`. Claude shouldn't push test setup before H1, but should suggest `TODO(test)` notes for important cases (especially security negatives).

- `pytest` + `pytest-asyncio`, with httpx `AsyncClient` over the ASGI transport against Docker Postgres, and a transaction rollback per test.
- Every endpoint gets at least a happy-path test, an **authz-negative** test (wrong user or not logged in), and a **validation-negative** test.
- WebSocket tests use Starlette's `TestClient.websocket_connect`.
- **Security regression tests are mandatory:** refresh token reuse, missing or invalid CSRF, IDOR, bad `Origin` on WS, rate limit triggers, and oversized uploads.
- Never run tests against the Neon database.

## Teaching reminders for Claude

- **At the start of a milestone or feature:** name the concepts to learn, link the docs to read, and remind the user to create a branch (suggest a name). Keep the setup minimal: only what this milestone needs.
- **During work:** answer with explanations and hints. Ask what the user thinks before revealing the solution.
- **At a checkpoint:** remind the user to commit and suggest a Conventional Commit message.
- **At the end of a feature branch:** remind the user to open a PR, self-review the diff, and merge into `main`.
- **At the end of a milestone:** walk through the definition of done: deploy, smoke-test live, README, a security review against the items tagged for this milestone, then tag + GitHub Release.
- **Scope creep:** if the user starts pulling in a later milestone's work, point it out and ask whether it's worth doing now. Shipping the current demo comes first.
