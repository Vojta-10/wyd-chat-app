# Design notes

Why the backend works the way it does, one section per area. For the threat-by-threat summary see [security.md](security.md); for the endpoints see [api.md](api.md).

**Contents:** [Architecture](#architecture) · [Sessions and refresh tokens](#sessions-and-refresh-tokens) · [Rate limits](#rate-limits) · [CSRF and CORS](#csrf-and-cors) · [Security headers, trusted hosts and body size](#security-headers-trusted-hosts-and-body-size) · [Accounts](#accounts) · [Breached passwords (HIBP)](#breached-passwords-hibp) · [Profiles](#profiles) · [Posts, likes and feed](#posts-likes-and-feed) · [Blocking and visibility](#blocking-and-visibility) · [Database and lifecycle](#database-and-lifecycle)

## Architecture

Organized by technical layer. Dependencies point one way only: `routes → services → repositories → models`. Routes are thin (parse, call a service, return a schema). Services hold the business rules and authorization checks, raise domain exceptions and know nothing about HTTP; handlers in `core/exceptions.py` map those exceptions to responses. Repositories only run queries. Calls to outside HTTP services live in `clients/` (today only HIBP): like repositories for the database, they turn transport errors into domain exceptions, so services only pass the shared `httpx` client along and never see its responses or errors. ORM models never leave the API: every response is a Pydantic schema.

## Sessions and refresh tokens

*One login on one device is one server-side session; tokens rotate, and revoking a session works on the next request.*

- **Session = one login on one device.** Login creates a `sessions` row; every access and refresh token from that login belongs to it. The access JWT carries its id as `sid`.
- **Short access token, checked on every request.** The access token lives 5–15 minutes. On every request the server also checks that its session exists, belongs to the token's user, isn't revoked and hasn't expired, so revoking a session locks it out on the next request, without waiting for the token to expire. A deny-list of token ids couldn't do "log out all devices": the server never sees the thief's token id.
- **Refresh token:** an opaque random value in a second cookie, `__Secure-refresh-bearer-token` (`Secure`, `HttpOnly`, `SameSite=Strict`, `Path=/v1/auth`, so the browser sends it only to the auth routes). Only its SHA-256 hash is stored (a fast hash is enough for a 256-bit random value; Argon2 is for low-entropy passwords).
- **Rotation on every refresh.** `POST /v1/auth/refresh` marks the old token replaced and issues a new pair in the same session. Marking it replaced is a conditional `UPDATE … WHERE replaced_at IS NULL`, so two concurrent refreshes with the same token can't both win.
- **Reuse detection.** A replaced token that comes back after the grace window revokes the whole session: the server can't tell whether the user or a thief sent it, so both lose it. The revoke is committed before the `401`, so the error's rollback can't undo it. Inside the grace window (a few seconds, two tabs refreshing at once) it's just a `401` and the tab retries with the new cookie.
- **Two deadlines.** A 30-day absolute lifetime fixed at login, plus a 7-day idle timeout that every refresh pushes forward. Either one ending means logging in again.
- **Revocation:** logout (this session), log out on all devices, revoking one device from the sessions list, reuse detection, and logging in again from the same browser (revokes that browser's previous session, only if it belongs to the same user; this also kills a thief's session that was forked from it). Revoking never overwrites an existing `revoked_at`.
- **Sessions list.** Shows device (parsed from the user agent on the server), the IP the session logged in from (stored once at login, not updated on refresh) and last use, so you can spot a device you don't recognise and revoke only that one. User agent and IP are display-only and never used to allow or block anything: both are client-controlled. A session that isn't yours gets the same `404` as one that doesn't exist (no IDOR).

## Rate limits

*Backoff instead of lockout: refused attempts cost nothing, and concurrent requests can't all pass on the same count.*

- **The client IP comes from one place.** In production it's Railway's `X-Real-IP`, the only client-IP header Railway documents. It's required: a missing or invalid value means Railway's edge changed, so the request fails closed with a generic `500` and an `error` log line, instead of falling back to a value the client could choose. In dev it's the socket peer. One shared function applies this rule for the sessions list, every limit and the global middleware, so they can't disagree.
- **The limits** (moving windows, numbers in `app/core/constants.py`):

  | Endpoint | Key | Limit | Stops |
  |---|---|---|---|
  | login | email + IP | 5/min, 10/h, 20/day | guessing one account's password from one place (backoff, never a lock) |
  | login | email | 50/h | guessing one account from many IPs |
  | login | IP | 30/min | one IP spraying many emails (loose: shared IPs such as eduroam or CGNAT) |
  | register | IP | 5/h | mass sign-ups, probing which emails are taken |
  | refresh | IP | 60/min | one IP trying token after token (loose: one NAT, many devices) |
  | refresh | session | 10/min | one session rotating in a loop (every rotation inserts a row) |
  | create post | user | 5/min, 50/day | one account flooding the feed |
  | create post | IP | 60/h | one IP rotating through many accounts |
  | like + unlike | user | 30/min, 300/h | toggling: each round inserts and deletes a row |
  | block + unblock | user | 10/min, 100/h | the same, and each block also deletes likes. Its own counter, so likes can never use up the budget for blocking someone |
  | username change | user | 1/day | cycling through names to keep others from taking them |
  | public reads: feed, post, profile, a user's posts | user when logged in | 60/min, shared by all four | scraping with one account, even from many IPs |
  | the same four, logged out | IP | 100/min, shared by all four | scraping without an account |
  | everything except `/health` | IP | 600/min | floods, including paths that match no route (a middleware, so it runs before routing) |

- **The global limit is a middleware**, so it runs before routing and dependencies: it also counts paths that match no route and requests that fail authentication. It sits inside the CORS middleware, so preflights aren't counted and its `429` still gets CORS headers. Its `429` and `500` are identical to the ones from the dependencies. WebSocket handshakes pass through for now (M3).
- **Keyed on the user after login.** An IP limit on normal actions would punish everyone behind one NAT. Creating posts has both, because new accounts are cheap. Logged-in reads don't count against the IP's logged-out budget, so one scraper on a campus network can't lock out the logged-in students there.
- **Reads share one budget**, or a scraper would get four times as much by rotating endpoints. A missing, expired or garbage cookie counts as logged out.
- **A failed username change is free.** The limit counts after the `UPDATE`, so a name that's already taken doesn't cost the day's only slot. Once the slot is used, the request is refused *before* the `UPDATE`: otherwise `409` (taken) vs `429` (free) would keep answering which names exist, even for accounts the API hides. If two changes race, the loser's `UPDATE` is rolled back.

- **Keys.** The email is stripped and lowercased exactly like the login lookup, and it's the same whether or not the account exists, so the limits don't reveal which emails are registered. IPv6 clients are keyed on their `/64` network (one home connection owns all of it); an IPv4-mapped address counts as the IPv4 inside it.
- **Refused attempts cost nothing.** Where several limits apply to one request (login, create post, like, block), one shared function first *tests* all of them without counting. If any refuses, the answer is `429` with the longest wait, and no counter changes, so a burst of attempts can't push the hour and day windows full, and one IP can't fill an email's account-wide cap. Only when every limit allows it is the attempt counted (`hit()`), and every `hit()` result is checked again, because another request may have taken the last slot in between. That keeps concurrent requests from all passing on the same count, and an attempt over a limit never costs an Argon2 hash.
- **Race losers:** test-then-hit isn't atomic, so a request that loses a race for the last slot keeps the slots its earlier hits took (the library has no undo), and its `Retry-After` may be shorter than the longest wait. Accepted: it needs concurrent requests landing in a microsecond gap, and the next retry gets the right wait.
- **A successful login clears only the email + IP counter**, so a user's own typos don't follow them. Clearing the account-wide counter would reset a botnet's progress.
- **Refresh** is limited per IP before the token is looked up (garbage tokens cost a slot), and per session right after the lookup, before anything is written. Failed refreshes (revoked, expired, reused) still use their slot.
- **One generic `429` body for every limit.** `Retry-After` is sent: the numbers are in this public repo anyway, and it lets the frontend show "try again in N s".
- **Counters live in process memory**, so the app must run as a single worker until Redis (M7). `/health` is not limited.
- **Tested** with fresh counters per test, a time-travel library for the windows (no `sleep`), a race test that sends concurrent wrong-password logins and pauses inside the limiter to prove only 5 reach Argon2, and regression tests for two lockouts found by a security audit of the first version.

## CSRF and CORS

*A required custom header on every state-changing request, backed by a CORS allowlist the app validates before it boots.*

- **One global check.** An app-level dependency rejects every `POST`/`PUT`/`PATCH`/`DELETE` without an `X-CSRF-Token` header (`403`). Global, so a new route can't forget it; listing the *safe* methods (`GET`, `HEAD`, `OPTIONS`, `TRACE`) means an unknown method needs the header too (fail closed).
- **Why a header is enough today.** An HTML form can't set a custom header, and a `fetch` that sets one must pass a CORS preflight first, which only an allowlisted origin passes. So it blocks the attack `SameSite=Strict` can't: a page on a sibling subdomain (`evil.example.com` is *same-site* as `api.example.com`). The header carries no secret; its value doesn't matter.
- **CORS is a browser-enforced read protection**, not server-side access control: only listed frontend origins may read responses in a browser.
- **The allowlist is the real defense, so it's checked at startup.** `CORS_ORIGINS` must hold exact origins in the form a browser sends (`scheme://host[:port]`, lowercase host, no default port, no `*` anywhere), `https` only in production. Anything else stops the app from booting instead of silently allowing (or never matching) an origin.
- **Declared in OpenAPI** through `APIKeyHeader`, so Swagger's **Authorize** button can send it. It is not a credential.
- **Order of checks:** a malformed JSON body gets `422` and an unknown path `404` before the CSRF check; neither runs a handler. Logged out *and* without the header gets `403`, not `401`.
- **Tested** by a sweep that takes every state-changing route from the app's OpenAPI schema (so a new route is covered automatically) and expects `403` without the header, plus a test that a rejected "log out on all devices" leaves the sessions alive.
- **Later (reverse proxy, one origin):** a signed token bound to the session and Fetch Metadata (`Sec-Fetch-Site`) as independent layers. Today both would depend on the same CORS setup as the header.

## Security headers, trusted hosts and body size

*Built 2026-12-18 (branch `feat/security-headers`).*

- **Body size: 16 KB for every request**, refused with `413` before the body is fully read. The check runs when something reads the body (or, with an honest `Content-Length`, when the response starts), so a route that takes no body never reads one: its handler still runs and, with an honest length, its response is replaced by the `413`. For logout and refresh that means the work is done but the new cookies never arrive: a refresh rotates the token, the client keeps the old one, and its next refresh after the grace window counts as reuse and revokes its own session. Only the caller can do this to itself (a cross-site request is stopped by the CSRF check and `SameSite=Strict` first). That's accepted: the limit exists to stop reading and parsing big bodies. Today the whole body is read and parsed before Pydantic's length limits apply, so a 50 MB login costs memory and CPU first. The largest real body is register, about 5 KB in the worst case (JSON can escape one character as 12 bytes). Starlette's `RequestBodyLimitMiddleware` checks `Content-Length` and also counts the bytes as they arrive, so a false or missing length doesn't get around it. Uploads (M4) go straight to R2, never through the API.
- **Trusted hosts:** requests whose `Host` isn't in `ALLOWED_HOSTS` get `400`. The setting is validated at startup like `CORS_ORIGINS`, but an empty list is rejected: it's never a valid setting, and the app would answer every request with `400`. Production allows the app's Railway domain and `healthcheck.railway.app` (Railway's health check sends that name). Defence in depth: Railway routes by `Host` today, but anything that builds a URL from `Host` (redirects; password-reset links in M5) must never see an attacker's value, and the check also stops DNS rebinding against a local dev server.
- **Security headers on every response** (except the generic `500` for an unhandled error, which Starlette's outermost `ServerErrorMiddleware` builds outside every app middleware; it has no body worth protecting): `Content-Security-Policy: default-src 'none'; frame-ancestors 'none'`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, `Cache-Control: no-store` (only if the route set none itself), and in production `Strict-Transport-Security: max-age=63072000; includeSubDomains` (no `preload`). A JSON API renders nothing itself, so these matter when a response is opened or framed as a page. The frontend's own CSP comes with the HTML that serves it (F1).
- **Swagger at `/docs`** gets its own CSP: scripts and styles from the CDN it loads from, and its one inline script by SHA-256 hash, not `'unsafe-inline'`; images from `data:` (Swagger's icons) and the FastAPI favicon; fetches only to its own origin. A test fails if a FastAPI upgrade changes that script. `/redoc` is turned off: it would need a second loose CSP, and one docs page is enough.
- **Middleware order**, outermost first: security headers → CORS → global rate limit → trusted hosts → body limit. A middleware only sees responses created inside it, so the headers go outside every layer that answers on its own; the `400` and `413` stay inside CORS so a browser frontend can read them; refused requests still count against the global limit.
- **Response shapes:** TrustedHost's `400` and the `413` with an honest `Content-Length` are plain text (Starlette's own responses); a `413` found while reading a body with a false or missing length is JSON `{"detail": ...}`. Kept as they are: clients act on the status, and our frontend never sends such a request.
- **Headers are appended**, not replaced: only `Cache-Control` defers to a route's own value. No route sets any of the other headers; one that did would send it twice (kept as is, decided 2026-12-18).
- **`/docs/oauth2-redirect`** (FastAPI's helper page for Swagger's OAuth2 login) gets the strict API CSP, so its inline script can't run. Harmless: Swagger's OAuth2 flow isn't used (login is cookies plus the CSRF header).
- **Tested:** headers on a `200`, `404` and `429`, on every refusal (`401`, `403`, `422`, `413`, `400`, the `/redoc` `404`) and on a CORS preflight; the loose CSP only on the exact path `/docs`; HSTS only in production; a route's own `Cache-Control` kept; a test that hashes Swagger's live inline script and compares it with the stored hash. Trusted hosts and the body limit: a bad host on a route, an unknown path and `/health`; honest, false and missing lengths (each followed by a normal register to prove nothing was created); exactly 16 KB passes; refused requests count against the global limit and keep their CORS headers.

## Accounts

*Let the database decide uniqueness, hash with Argon2id, and answer the same way whether or not an account exists.*

- **UUIDv7 primary keys**, generated by Postgres. Unlike auto-increment IDs, they don't reveal how many accounts exist (they do contain a creation timestamp, which is accepted).
- **Case-insensitive uniqueness** for email and username through unique indexes on `lower(email)` and `lower(username)`. Lookups use `lower()` on both sides so they match the index (verified with `EXPLAIN`). The username is stored as typed.
- **Let the database decide.** Register and username changes don't check "is it taken?" first (a race between two requests would pass both checks). They insert/update and translate the unique-index violation into a `409`. Unknown integrity errors are re-raised, never swallowed.
- **Argon2id** with OWASP parameters (`t=4`, `m=9 MiB`, `p=1`). Hashing runs in a thread pool capped at 8 concurrent hashes, so a burst of logins can't exhaust the instance's memory. Hashes made with old parameters are upgraded on the next successful login.
- **Enumeration-safe login.** Unknown email and wrong password return the same `401`, and the unknown-email path still does Argon2 work so response times are similar. A password that can't be encoded as UTF-8 (a lone surrogate such as `\ud800`) is rejected by the schema with the same `422` for every email, before any lookup. Otherwise it would crash Argon2 only for registered emails: a `500` vs `401` difference that reveals which emails exist.
- **JWT access token** (HS256) in a `__Host-` cookie: `Secure`, `HttpOnly`, `SameSite=Strict`, `Path=/`. Decoding pins the algorithm and requires `exp`, `iat`, `iss`, `aud`, `sub`, `jti` and `sid` (see [Sessions](#sessions-and-refresh-tokens)). `sub` is parsed into a UUID at that boundary, so a malformed token is a `401`, never a `500`. The cookie attributes live in one shared constant, so setting and deleting the cookie can't drift apart.
- **Mass-assignment protection** on `PATCH /users/me`: the schema rejects unknown fields (`extra="forbid"` → `422`), only fields the client actually sent are applied (`exclude_unset`), and the repository enforces its own allowlist of updatable columns. Email and password changes are deliberately not part of this endpoint (they will need re-authentication).
- **Public profiles hide inactive accounts.** A deactivated user gets the same `404` as a username that doesn't exist, on the profile and on block/unblock. The public schema exposes only `id`, `username`, `created_at` and the public profile fields.
- **Validation errors (`422`)** go through our own handler and return `{"detail": [{"loc", "msg", "type"}]}`: FastAPI's default shape without the raw `input` and the `ctx` details. The default echoes each rejected value, which would send a too-short or too-long password back in plain text, and turns any `422` containing a lone surrogate into a `500`.

## Breached passwords (HIBP)

*Refuse passwords that attackers already have, without telling anyone the password.*

- **Why.** Password spraying from many IPs (one try per account, each from a different IP) passes every per-IP and per-account login limit. The attacker's list is real passwords from old breaches, so refusing those at register takes the list's value away. NIST SP 800-63B requires checking a new password against known-compromised values.
- **k-anonymity.** Register hashes the password with SHA-1 (UTF-8) and sends only the first 5 hex characters to `https://api.pwnedpasswords.com/range/{prefix}`. HIBP answers with every breached suffix that starts with that prefix (hundreds of them) and how often each was seen; the comparison happens on our server. The password, the full hash and the suffix never leave it. SHA-1 is fine here: the API is defined with it, a collision could only mark a good password as breached, and the hash is never stored.
- **Padding.** Every request sends `Add-Padding: true`, so the response size doesn't hint at the prefix. Padded entries have a count of `0` and are ignored. A password counts as breached at a count of 1 or more.
- **Strict parsing.** Every line must be exactly 35 hex characters, a colon and a number. One malformed line (an HTML challenge page, a blank line, a 36-character suffix) makes the whole answer unusable, and so does an answer with no non-padded line. The suffix is compared case-insensitively, because HIBP's docs don't promise a case.
- **Fail closed.** If the check can't run, register is refused and no account is created. A timeout (3 s; httpx applies it to each phase: connect, read, write and pool) gives `504`. A connection error, any non-2xx status (redirects aren't followed) or an unusable body gives `503`. Every failure logs a `warning` that never contains the password or the hash. Failing open was rejected: an outage, or anyone able to slow HIBP down, would silently turn the check off.
- **Order in register:** rate limit → schema validation → HIBP → Argon2 → database. An invalid password (`422`) or an over-limit request (`429`) makes no HIBP request. A breached password costs no Argon2 hash, but it does use a register slot, so WYD can't be used as a free HIBP proxy (at most 5 lookups per IP per hour).
- **The answer.** A breached password gets `400` with a message that says so: the user must know it's the password, or they'll retry the same one. It reveals nothing about any account, since anyone can ask HIBP. `400`, not `422`, because `422` means the request's *shape* is wrong.
- **Where it lives.** `app/clients/hibp.py` does the SHA-1, the request, the parsing, and decides "breached". It raises domain exceptions only. The service calls it before hashing. One `httpx.AsyncClient` is shared by the whole app (connection pooling, as httpx recommends): created in the lifespan, stored on `app.state`, closed on shutdown. Requests carry a descriptive `User-Agent`, as HIBP's acceptable-use rules ask.
- **Not checked:** login (a warning on login is in the ideas backlog), existing accounts (their plaintext isn't available), and password change and reset, which don't exist yet (M5 must run the check there too).
- **Tested** without the network: every test gets a fake HIBP (an `httpx.MockTransport` client on `app.state`), and a test that needs another answer swaps in its own handler. A privacy test checks the exact URL and that no header, in any letter case, and no body carries the password, the hash or the suffix. Further tests cover both suffix cases, padding, five non-2xx statuses, eight unusable bodies, the timeout value, and on register: no hash and no row when breached or when HIBP is down; no request on `422`, `429` and login; and a breached attempt using a slot. Hand-made mutations (moving the check after the hash, swallowing HIBP errors, dropping the padding filter or the case-insensitive compare…) each turn a test red.

## Profiles

*Presentation data in its own table, created by the database, validated twice, and safe against invisible Unicode.*

- **Separate `user_profiles` table, 1:1 with `users`.** `user_id` is both the primary key and a foreign key with `ON DELETE CASCADE`. Account data (credentials, email) and presentation data (bio, theme…) live in different tables, which keeps the `users` table small and makes it clear which data is sensitive.
- **The database creates the profile.** An `AFTER INSERT` trigger on `users` inserts the profile row (display name = username), so every way of creating a user gets a profile, not only the code path through the API. The migration that added the table also backfilled profiles for existing users with `INSERT … WHERE NOT EXISTS`. Note: tests must build their database with Alembic, not `metadata.create_all()`, which doesn't know about the trigger.
- **Self-heal on write, never on read.** If a profile row is ever missing, `PATCH /users/me/profile` recreates it instead of failing with a `500` the user can't fix. The insert runs in a **savepoint**, so if a concurrent request created the row first, only the savepoint rolls back; the unique violation is swallowed and the existing row is re-read. Any other database error is re-raised. `GET` requests never write: a missing profile is returned as `user_profile: null`. Safe methods must not change state (they're also the methods CSRF protection skips).
- **Validation in two layers.** Pydantic validates and normalises the input (trimming, uppercasing the color, `\r\n`, `U+2028` and `U+2029` → `\n`, `null` → the column's default). The database enforces the same rules with `CHECK` constraints on `theme`, `accent_color` and `visibility`, as the last line of defence. The allowed themes are defined once as a `Literal` type, and the database constraint is generated from it.
- **Unicode-safe text.** Display name, bio and pronouns reject every Unicode control and format character (category `C*`) and the Unicode line and paragraph separators (`U+2028`/`U+2029`, categories `Zl`/`Zp`), except a line break in the bio. In the bio, both separators are normalised to `\n` first, like `\r\n`. This blocks invisible characters and **right-to-left overrides** (`U+202E`), which can make a display name look like a different name (impersonation).
- **Mass-assignment protection** works as on `PATCH /users/me`: `extra="forbid"`, `exclude_unset`, and a column allowlist in the repository. The profile has its own endpoint and schema, so a stray `username` in a profile update is a `422`, not a silent change.
- **Eager loading by design.** The `user_profile` relationship is configured with `lazy="raise"`: an accidental lazy load (which would be an implicit, async-unsafe query) fails loudly instead of quietly running extra queries. Queries whose result needs the profile load it explicitly with `joinedload` (one query with a `LEFT OUTER JOIN`); the others leave it out on purpose.
- **Known limitation:** because format characters are rejected, emoji sequences joined with a zero-width joiner (`U+200D`, e.g. 👨‍👩‍👧 or 🏳️‍🌈) are rejected in display names, bios and pronouns. Single emoji like 😀 work. Allowing ZWJ only inside valid emoji sequences would need an emoji-sequence parser, so it's out of scope for now.

## Posts, likes and feed

*Keyset pagination, one query builder for every read, and counters the database keeps correct.*

- **Keyset (cursor) pagination, not `OFFSET`.** The feed is ordered by post id (UUIDv7, so newest first) and each page asks for `id < cursor`. A new post arriving between two page loads can't shift the pages, so there are no duplicates and no skipped posts, and Postgres doesn't have to read past all the earlier rows. The query fetches `page_size + 1` rows: the extra row only tells whether another page exists. A user's posts use an index on `(user_id, id)` (checked with `EXPLAIN`).
- **One query builder for every post read.** The feed, a user's posts, a single post and the response after a write all use the same select, so a post looks the same everywhere and the block and visibility rules can't be forgotten in one place. Columns are selected explicitly with real joins (no `joinedload` aliases), and the author's display name falls back to the username with `COALESCE`.
- **Idempotent likes.** A like is a row in `post_likes` with the composite primary key `(post_id, user_id)`, inserted with `ON CONFLICT DO NOTHING`: liking twice is harmless and can't fail with a race. Like/unlike use `PUT`/`DELETE`, the idempotent HTTP methods.
- **`like_count` is kept by the database.** `AFTER INSERT` / `AFTER DELETE` triggers on `post_likes` update the counter, so every way of adding or removing a like (including cascades when a user or post is deleted) keeps it right, and a `CHECK (like_count >= 0)` guards it. Reading a viral post's count stays a single column read instead of a `COUNT(*)`.
- **`is_liked`** is a correlated `EXISTS` per post for the current viewer (always `false` when logged out), served by the primary key index.
- **Ownership checks in the service.** Editing or deleting someone else's post is a `403` if you can see it, and a `404` if it's hidden from you (blocked either way, visibility, or an inactive author), so the status code doesn't reveal that the post exists. Post schemas use `extra="forbid"` and the repository has a column allowlist, so `user_id` or `like_count` can't be changed through `PATCH` (mass assignment).
- **Descriptions** follow the same text rules as profiles: trimmed, 1–256 characters, line breaks allowed (`\r\n`, `U+2028` and `U+2029` stored as `\n`), control and format characters rejected.
- **Reserved usernames** (route words like `settings` or `block`, and impersonation names like `admin` or `support`) are rejected case-insensitively on register *and* on username change.

## Blocking and visibility

*Blocks and visibility are part of the SQL query, and the status code never confirms that something hidden exists.*

- **A block hides both directions.** If either user has blocked the other, they can't see each other's profile, posts or likes, and get the same `404` as for something that doesn't exist. The rule is a `NOT EXISTS` against `user_blocks` inside the SQL query, not a filter in Python after `LIMIT`: filtering afterwards would return short or empty pages and end pagination early.
- **Can't see it → `404`; can see it but can't change it → `403`.** Editing or deleting a post you can't see is a `404` too, so the response doesn't confirm that a hidden post exists.
- **Silent blocks.** Blocking someone who has already blocked you still returns `204`. A `404` or `409` would tell them "this person blocked you". Each block row belongs to its blocker, so unblocking only removes your own block.
- **Blocking removes likes** between the two users in both directions, in one set-based `DELETE` (the counter triggers adjust `like_count`). The block and the delete run in one transaction.
- **Self-blocks** are rejected in the service (`400`) and by a `CHECK (blocker_id <> blocked_id)` constraint in the database.
- **Posts visibility** (`everybody` (default) / `logged-in` / `nobody`) is a profile setting that applies to all of a user's posts. Logged-out viewers only see `everybody`. Authors always see their own posts. The profile itself stays public. Set it with `PATCH /v1/users/me/profile` (`{"visibility": "nobody"}`). Only you see your setting (in `/users/me`). Sending `null` is a `422` rather than a reset to the default: a buggy client must never silently make hidden posts public (fail closed).

## Database and lifecycle

*The app owns its engine, fails fast on a bad database, and never logs SQL parameters.*

- **Engine lifecycle in the lifespan.** The engine and session factory are created when the app starts and disposed when it shuts down (closing pooled connections cleanly). They live on `app.state`, owned by the app instance rather than a module global, and requests reach them through the `get_db_session` dependency.
- **Fail fast.** On startup the app opens a connection and runs `SELECT 1`. A wrong URL or password crashes the boot, so a broken deploy fails its health check and the platform keeps the previous version running.
- **TLS with full verification.** Connections to Neon use `ssl.create_default_context()`, which checks the certificate chain *and* the hostname (equivalent to `sslmode=verify-full`), protecting against man-in-the-middle attacks. Alembic's `env.py` uses the same TLS setup.
- **`pool_pre_ping`.** Neon scales to zero and closes idle connections. Pre-ping tests each pooled connection on checkout (one extra round trip) instead of failing the first request after an idle period with `connection is closed`.
- **No SQL parameters in logs.** The engine uses `hide_parameters=True`, so bound values (emails, password hashes) appear neither in the dev echo log nor in database error messages, which would otherwise end up in the production logs whenever an error isn't handled.
- **Session per request.** `get_db_session` commits on success, rolls back on any exception (and re-raises), and always returns the connection to the pool.
