# wyd-frontend

React single-page app for WYD. The project-wide rules in `../CLAUDE.md` apply here too: **Claude teaches and reviews, and writes only the agreed part of a split**, and the user does all git operations. The API it talks to is described in `../wyd-backend/docs/api.md`.

**Status (2026-12-29): no code yet.** Everything below is *decided* unless it's marked *planned* or *open*. The order of work is in [docs/roadmap.md](docs/roadmap.md), the visual design in [design/README.md](design/README.md), its values in [design/tokens.md](design/tokens.md) and the approved screens in [design/screens/](design/screens/).

## Stack

Decided 2026-12-29. Versions are npm's latest on that day; check them again when adding a package.

| Purpose | Choice | Version | Added in |
|---|---|---|---|
| UI | React | 19.3 | scaffold |
| Build tool, dev server | Vite | 8.4 | scaffold |
| Language | TypeScript, **pinned to 6.0.3** (see below) | 6.0.3 | scaffold |
| Lint + format | Oxlint with type-aware rules (`oxlint-tsgolint`), Prettier | 1.100 / 3.10 | scaffold |
| Tests | Vitest, Testing Library, MSW (fake API at the network level) | 5.1 / 16.3 / 3.0 | scaffold |
| API types and client | `openapi-typescript` + `openapi-fetch` | 7.13 / 0.17 | walking skeleton |
| Routing | TanStack Router, file-based routes | 1.172 | walking skeleton |
| Server data | TanStack Query | 5.109 | walking skeleton |
| Styling | Tailwind CSS 4, design tokens as CSS variables | 4.3 | design system |
| Accessible behaviour (dialogs, menus…) | Base UI, unstyled | 1.10 | design system |
| Forms | *planned:* React Hook Form + Zod | 7.94 / 4.6 | auth screens |
| UI motion | CSS first; *planned:* Motion where CSS can't do it | 15.0 | first real need |
| End-to-end tests | *planned:* Playwright, one smoke test of the main path | 1.66 | release |

**Just-in-time tooling**, as in the backend: a package arrives in the slice that first needs it.

### Why a client-only app, and not Next.js

FastAPI is already the server. A framework that renders on its own server puts a second one between the browser and the API, and that hurts WYD in three concrete places:

1. **Refresh token rotation.** Next.js Server Components can't set cookies while rendering. If one triggered a refresh, the new token would be lost, and the next use of the old one looks like theft to the backend's reuse detection, which revokes the session.
2. **Per-IP rate limits.** Server-rendered requests would reach FastAPI from the Next server's IP, so all visitors would share one budget unless a trusted IP-forwarding path is built first.
3. **CSP.** Static files can use a strict policy with no nonces. In Next.js, nonces force every page to render dynamically.

Next.js does run fine outside Vercel, so "bad deployment" is not the reason. The reason is that WYD would pay for a server it doesn't need.

**What we give up:** a slower first load, weaker SEO, and no rich link previews for shared profiles and posts.

**Also considered:**
- **TanStack Start:** stable since 2026-10-13, but we'd turn its server half off. It's built on TanStack Router, so moving to it later is realistic.
- **React Router:** a good runner-up, better known. TanStack Router won on typed routes and typed search params.
- **Astro:** made for content sites, not for a logged-in chat app.

### Why these tools

- **TypeScript 6.0.3, not 7.1:** the API type generator needs the older compiler interface. Tested 2026-12-29 against the live schema: with 6.0.3 the generator, `tsc`, the Vite build and type-aware Oxlint all work and `npm audit` is clean. `openapi-typescript` declares TypeScript 5 as its peer, so `package.json` needs `"overrides": {"openapi-typescript": {"typescript": "$typescript"}}`. Move to 7 when the generator supports it.
- **`openapi-typescript`, not `@hey-api/openapi-ts`:** the second one generates a whole client (about 4,000 lines for our API) and had 6 known vulnerabilities in its dev dependencies on 2026-12-29. We want one generated types file and a thin client, so the refresh logic is our own code.
- **Oxlint, not ESLint:** it's what Vite's React template ships.

## Talking to the API

- **Types come from the backend.** They're generated from FastAPI's OpenAPI schema, never written by hand and never edited. *Open:* how CI notices that the generated file is out of date.
- **Every request** goes through one client that sends `credentials: "include"` and the `X-CSRF-Token` header on `POST`, `PUT`, `PATCH` and `DELETE` (any non-empty value).
- **Who is logged in** comes only from `GET /v1/users/me`. JavaScript can't read the `HttpOnly` cookies, and must not keep its own copy of login state in `localStorage`.
- **Refreshing:** a `401` → one `POST /v1/auth/refresh` → retry the original request once. If the refresh itself gets a `401`, another tab may have just rotated the token, so still retry the original request once. Only a second failure means "log in again".
- **`429`** is never a login problem. Show the wait from `Retry-After`, and don't retry automatically.
- **Register doesn't log in.** It returns a summary and sets no cookies, so the flow is register, then login.

### The dev proxy must keep `/v1` paths unchanged

*Found 2026-12-29, to be proven in the walking skeleton.* The refresh cookie has `Path=/v1/auth`. The browser compares that with the URL **it** sees. If Vite's proxy exposes the API as `/api/v1/…`, the browser never sends the refresh cookie, and sessions silently die when the access token expires. So the proxy forwards `/v1` as it is, and no frontend route may start with `/v1`. The Go proxy (RP) has the same constraint.

Also check there: whether each browser accepts the `Secure` and `__Host-` cookies over `http://localhost`. Safari is the likely problem.

### Open questions

- **Expired token on public reads.** The feed, posts and profiles never answer `401`. With an expired access token they return `200` as if logged out: no `is_liked`, no `logged-in` posts. The app has to refresh before the token expires, or notice that it expected to be logged in. The user decides this in the session slice.
- **People search needs an endpoint** (missing until 2026-12-29, when the user noticed nobody could be found). Today there's only `GET /v1/users/{username}`, an exact match. **Decided 2026-12-29:** the endpoint is built in F1, for logged-in users only (an open search is an easy way to copy the whole user list). The search page is designed for: at least 2 characters, and a match at the start of the username or of any word in the display name, ignoring case and accents. *Still open, for the backend design round:* the maximum number of results, their order, its rate limit, blocked people, and which index makes it fast. See F1 in `../wyd-backend/CLAUDE.md`.
- **Unblocking has no screen.** A blocked user's profile answers `404`, and there's no endpoint that lists the people you've blocked, so the UI can't offer "unblock" later. Needs a small backend endpoint, or F1 ships with only an "Undo" right after blocking.
- **Where the static files are hosted.** Needs: a custom domain (`app.` next to `api.`), our own response headers (CSP), and a fallback to `index.html` for unknown paths.

## Security requirements

- **React escapes text; keep it that way.** No `dangerouslySetInnerHTML`. Usernames, display names, bios and posts are untrusted.
- **The frontend is not a security boundary.** Hiding a button protects nothing, because the API decides. Form checks here only help the user.
- **Display names can contain right-to-left text,** so isolate them (`<bdi>`), and always show the `@username` next to a display name: names can be imitated, usernames are unique.
- **Links** built from user content (if we ever add them) allow only `http` and `https`.
- **CSP** on the frontend's own HTML: `script-src 'self'`, no inline scripts, `connect-src` limited to the API, `frame-ancestors 'none'`. The API's CSP doesn't cover our pages. *Planned for the release slice; check Base UI and the theme switch against it earlier.*
- **Dependencies:** commit `package-lock.json`, use `npm ci` in CI, and read what a package does before adding it. npm install scripts are the usual way in for supply-chain attacks.
- **No secrets.** Everything in the build, including every `VITE_` variable, is public.

## Conventions

- **Structure (*planned*, the user designs it in the scaffold slice):** by feature (`auth`, `posts`, `profile`…), with shared UI and the API client apart from them.
- **State:** server data lives in TanStack Query, things worth sharing or reloading live in the URL, the rest is local `useState`. No global store until something needs one.
- **Every screen has four states:** loading, empty, error and full. Each is designed before it's built.
- **Accessibility is part of "done":** keyboard reachable, visible focus, labels on inputs, 4.5:1 text contrast, `prefers-reduced-motion` respected.
- **Tests** check what a user sees and does, through roles and labels, not component internals. Like in the backend, a test must be able to fail.

## Teaching notes for Claude

The user already knows React and Next.js from two earlier projects, so skip the basics. What's new here, and theirs to write first: a typed API client, refresh with several requests and tabs at once, cursor-based infinite scroll, optimistic updates with rollback, a token-based design system, canvas animation within a frame budget, and testing with MSW.
