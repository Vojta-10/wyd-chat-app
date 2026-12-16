# Security

Security is the main thing this project practises. This page is the summary: what an attacker would try, what stops it, and which tests prove it. The reasoning behind each defence is in [design.md](design.md).

**Attacker model:** has this public repository, including every limit's numbers, and can send requests from one IP or from thousands. Defences must hold anyway (Kerckhoffs's principle).

**How it's checked:** every endpoint has happy-path, authorization-negative and validation-negative tests against a real Postgres. Before each feature is merged, an AI-assisted adversarial review (an AI agent given the public source and the attacker's goals) reads the change as an attacker and proves suspected holes with throwaway proof-of-concept tests against a local database. Each finding is re-checked before anything changes, and the real ones are fixed together with a regression test.

## Threats and defences

| Threat | Defence | Tests |
|---|---|---|
| Password guessing, credential stuffing | Argon2id (OWASP parameters, capped thread pool). Login limits per email+IP (5/min, 10/h, 20/day), per email (50/h) and per IP (30/min). A refused attempt costs no hash and takes no slot (except, rarely, for a request that loses a race), so the limits back off instead of locking anyone out | `tests/auth/test_auth_login_rate_limits.py` (incl. a concurrency test) |
| Finding out which emails have accounts | Unknown email and wrong password give the same `401` with similar timing (a dummy hash). The limiter treats unknown emails exactly like real ones | `test_auth_login.py`, the enumeration test in `test_auth_login_rate_limits.py` |
| Stolen refresh token | Rotated on every use and stored only as a SHA-256 hash. A replaced token that comes back revokes the whole session (reuse detection). The cookie is sent only to `/v1/auth` | `test_auth_refresh_token.py` |
| Stolen access token or device | 5–15 min lifetime, and every request checks that the token's session is live and belongs to its user, so revoking a session (sessions list, logout everywhere) works at once | `test_auth_jwt.py`, `test_auth_sessions_revoke.py`, `test_auth_logout.py` |
| Forged or tampered JWT | Algorithm pinned on decode; `iss`, `aud`, `exp`, `iat`, `sub`, `jti` and `sid` all required | `test_auth_jwt.py` |
| CSRF | `SameSite=Strict` cookies, plus a required custom header on every unsafe method, whose strength is the CORS allowlist validated at startup | `tests/test_csrf.py` (a sweep over every unsafe route in the OpenAPI schema), `tests/test_config.py` |
| Reading or changing other users' data (IDOR) | Ownership and visibility checks in the service layer. Hidden things are `404`, visible-but-not-yours is `403`, so status codes don't confirm that something exists | `tests/posts/test_post_access_maxtrix.py`, `test_auth_sessions_revoke.py`, `tests/users/test_users_blocking.py` |
| Mass assignment | `extra="forbid"` schemas, only sent fields applied, plus a column allowlist in each repository | `test_users_patch_me.py`, `test_users_patch_profile.py`, `test_post_patch.py` |
| SQL injection | ORM and bound parameters only, never string-built SQL | (by construction) |
| Race conditions | The database decides: unique indexes instead of "is it taken?" checks, `ON CONFLICT` for likes, a conditional `UPDATE` for token rotation, triggers for counters, an atomic check-and-take for rate limits | `test_auth_login_rate_limits.py`, `tests/db/test_db_check_constraints.py` |
| Impersonation with invisible Unicode | Display text rejects control and format characters (incl. right-to-left overrides) and line separators; reserved usernames | `test_users_patch_profile.py`, `test_auth_register.py` |
| Leaking secrets or data | Response schemas only (no ORM objects), `SecretStr` settings, SQL parameters hidden from logs, `422`s never echo input, gitleaks on every commit | across the suite; pre-commit |
| Spoofed client IP | Production reads only Railway's documented `X-Real-IP` and fails closed without it | `tests/test_ip_header.py` |
| Man-in-the-middle to the database | TLS with full certificate and hostname verification | (configuration) |

## Known security gaps

Being explicit about what is *not* done yet. Each item is scheduled for a milestone or consciously accepted.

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
