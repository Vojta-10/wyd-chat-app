# wyd-backend

The backend of **WYD**: a REST API for a social app with accounts, profiles, posts, likes, a feed and blocking. Real-time chat comes next. FastAPI, async SQLAlchemy and PostgreSQL, built as a learning and portfolio project with security as the main focus.

**Live:** https://wyd-chat.up.railway.app · [Swagger UI](https://wyd-chat.up.railway.app/docs)

> The database scales to zero when idle, so the first request after a quiet period can take about a second longer.

## Try it (2 minutes)

1. Open [Swagger UI](https://wyd-chat.up.railway.app/docs), click **Authorize** and enter any value for `X-CSRF-Token` ([why](docs/api.md#conventions)).
2. `POST /v1/auth/register`, then `POST /v1/auth/login`. The browser stores the session cookies.
3. `POST /v1/posts/` with `{"description": "hello WYD"}`, then like it with `PUT /v1/posts/{post_id}/like`.
4. `GET /v1/posts/?page_size=5`, and pass the returned `next_cursor` as `cursor` for the next page.
5. `GET /v1/sessions/` lists your logged-in devices; `DELETE` one to log it out at once.

## Highlights

- **Sessions you can kill instantly.** Rotating refresh tokens with reuse detection; revoking a device works on its next request. [→](docs/design.md#sessions-and-refresh-tokens)
- **Rate limits without lockouts.** Stacked windows that back off, where refused attempts cost nothing, proven by a concurrency test. [→](docs/design.md#rate-limits)
- **CSRF protection a new route can't forget.** One global check, backed by a CORS allowlist validated at startup. [→](docs/design.md#csrf-and-cors)
- **Breached passwords refused, the password never shared.** Register checks HIBP with a 5-character hash prefix and fails closed if HIBP can't answer. [→](docs/design.md#breached-passwords-hibp)
- **The database guards the invariants.** Unique indexes instead of racy checks, idempotent likes, trigger-kept counters, blocks inside the SQL. [→](docs/design.md#posts-likes-and-feed)
- **Tested like it matters.** 650+ tests against a real Postgres with 98% line and branch coverage, authorization-negative tests for every endpoint, and an AI-assisted adversarial review with proof-of-concept tests before each merge. [→](docs/security.md)

## Architecture

```mermaid
flowchart LR
    client["Browser / Swagger UI"] -->|HTTPS| edge["Railway edge<br/>TLS, sets X-Real-IP"]
    edge --> mw
    subgraph app["FastAPI app (one worker)"]
        mw["Middleware<br/>CORS, global per-IP limit"] --> deps
        deps["Dependencies<br/>CSRF check, auth, client IP, rate limits"] --> routes["Routes<br/>parse, return schemas"]
        routes --> services["Services<br/>business rules, authorization"]
        services --> repos["Repositories<br/>SQL only"]
        services --> clients["Clients<br/>outside HTTP APIs"]
    end
    repos -->|"TLS, verified"| db[("PostgreSQL on Neon")]
    clients -->|"HTTPS, 5-char hash prefix"| hibp[("HIBP Pwned Passwords")]
    mw -.-> limiter
    deps -.-> limiter[("In-memory<br/>rate-limit counters")]
```

Dependencies point one way: `routes → services → repositories → models`. Services know nothing about HTTP, and ORM models never leave the API. [More](docs/design.md#architecture)

## Stack

Python 3.14 (uv) · FastAPI + Pydantic 2 · SQLAlchemy 2.1 async + asyncpg · Alembic · PostgreSQL on Neon · Argon2id, PyJWT, `limits`, httpx · Railway. Dev: pytest against Postgres in Docker, ruff, strict mypy, pre-commit with gitleaks, GitHub Actions CI.

## Quick start

```bash
cd wyd-backend
uv sync && cp example.env .env   # fill in both database URLs (a Neon dev branch), a JWT secret and the two number settings
uv run alembic upgrade head
uv run fastapi dev               # http://127.0.0.1:8000/docs
```

The tests run against Postgres in Docker, not Neon, and read the same `.env`: `docker compose up -d && uv run pytest`. Details, configuration and the code layout are in [docs/development.md](docs/development.md).

## Status

H1 (hardening) is in progress; the latest release is `v0.2.0`. Built and live: accounts, profiles, posts, likes, the feed, blocking and visibility, server-side sessions, CSRF protection, rate limits (auth, writes, public reads and a global per-IP baseline), security headers, a trusted-hosts check, a request body limit, and a breached-password check on register. CI runs on every PR, with secret, workflow and dependency scanning, and only green PRs can be merged and deployed. Next: the `v0.3.0` release, then the React frontend and real-time chat. The full roadmap is in the [main README](../README.md#roadmap).

## Known gaps (top 5)

- **No password change or reset yet** (M5, together with email).
- **Per-IP limits are shared by everyone behind one NAT**: on a university network, logged-out readers can use up each other's budget. Logged-in reads and most writes count per user instead.
- **Rate-limit counters live in memory**, so the app runs one worker until Redis (M7).
- **Register reveals whether an email is taken** (`409`); slowed down by the register limit, fixed with email sending later.
- **No email verification**: someone can register with another person's email before they do.

All gaps, with risk and plan: [docs/security.md](docs/security.md#known-security-gaps).

## Docs

- [api.md](docs/api.md): endpoints, request rules, profile fields
- [design.md](docs/design.md): why it works the way it does, by area
- [security.md](docs/security.md): threats, defences, the tests that prove them, known gaps
- [development.md](docs/development.md): setup, tests, configuration, code layout
- [deployment.md](docs/deployment.md): Railway, migrations, proxy headers
