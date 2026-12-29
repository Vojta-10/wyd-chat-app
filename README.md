# WYD

A social and chat app built milestone by milestone as a learning and portfolio project, with security as the main focus. **Today:** a deployed REST API for accounts, profiles, posts, likes, a feed and blocking, hardened with server-side sessions, CSRF protection, rate limiting and a breached-password check. **Next:** a React frontend, then real-time 1:1 and group chat with image sharing.

**Live API:** https://wyd-chat.up.railway.app · [Swagger UI](https://wyd-chat.up.railway.app/docs) · [Try it in 2 minutes](wyd-backend/README.md#try-it-2-minutes)

## Highlights

- Rotating refresh tokens with reuse detection, and sessions you can revoke per device
- Rate limits that back off instead of locking users out, proven by concurrency tests
- One global CSRF check plus a CORS allowlist validated at startup
- Invariants enforced in PostgreSQL: unique indexes, triggers, `CHECK` constraints, keyset pagination
- Breached passwords refused at register via HIBP's k-anonymity API, without the password ever leaving the server
- 650+ tests against a real database (98% line and branch coverage), and an AI-assisted adversarial review with proof-of-concept tests before every merge
- Only pull requests with green checks reach `main`, and only a green `main` is deployed

## Repository layout

| Folder | What it is | Status |
|---|---|---|
| [`wyd-backend/`](wyd-backend/README.md) | FastAPI + async SQLAlchemy + PostgreSQL (Neon), on Railway | live |
| [`wyd-frontend/`](wyd-frontend/docs/roadmap.md) | React + Vite + TypeScript | in design |

## Roadmap

| Milestone | Status | Tag |
|---|---|---|
| Walking skeleton: config, database, health check, first deploy | ✅ | v0.0.1 |
| Accounts: register, login, profiles | ✅ | v0.1.0 |
| Social: posts, likes, feed, blocking | ✅ | v0.2.0 |
| Hardening: tests, sessions, CSRF, rate limits, security headers, breached-password check, CI | ✅ | v0.3.0 |
| Frontend (React + Vite + TypeScript) | in design | v0.4.0 |
| Real-time direct messages (WebSockets) | planned | v0.5.0 |
| Group chats and image uploads: **MVP** | planned | v1.0.0 |
| Reverse proxy in Go (own repo): frontend, API and WebSockets on one origin | planned | v1.1.0 |
| Scaling: load tests, two workers, Redis | planned | – |
| Later: two-factor auth and OAuth, polish and observability | not scheduled | – |

## Workflow

GitHub Flow (short-lived branches merged through PRs) and [Conventional Commits](https://www.conventionalcommits.org/).
