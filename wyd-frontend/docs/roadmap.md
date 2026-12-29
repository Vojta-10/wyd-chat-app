# Frontend roadmap (F1 → `v0.4.0`)

**Draft, 2026-12-29.** The order is proposed, not agreed (only that people search is part of F1). Each slice is one short-lived branch with its own spec and its own split; the split column below is only a first guess.

**Goal of F1:** a person can register, log in, read the feed, post, like, edit their profile and manage their sessions, in a real UI on a real domain.

## Order

| # | Slice | Branch | Result | Mostly |
|---|---|---|---|---|
| 0 | Design | `docs/frontend-foundation` | one visual direction, tokens, F1 screens in `design/` | together |
| 1 | Scaffold | `chore/frontend-scaffold` | empty app; lint, types and tests run in CI; Dependabot covers npm | Claude |
| 2 | Walking skeleton | `feat/frontend-skeleton` | an ugly login that works on the real domain | you |
| 3 | Session handling | `feat/frontend-session` | staying logged in, across tabs, without surprises | you |
| 4 | Design system | `feat/frontend-design-system` | tokens, themes, accent colours, base components, app layout | you + Claude |
| 5 | Auth screens | `feat/frontend-auth-screens` | finished register and login with every error state | you + Claude |
| 6 | Feed and posts | `feat/frontend-feed` | infinite feed, create, edit, delete, like | you |
| 7 | Profile and settings | `feat/frontend-profile` | profiles, profile editing, sessions list, blocking | Claude + you |
| 7b | People search | `feat/user-search` | a search endpoint in the backend, and the search page | you |
| 8 | Living background | `feat/frontend-motion` | the night street on login and register, with the "you" window | you |
| 9 | Harden and release | `chore/release-0.4.0` | CSP, accessibility check, smoke test, `/docs` off in production | together |

## Why this order

- **The skeleton comes before the design system** because cookies across `app.` and `api.` are F1's biggest risk. If login can't work on the real domain, it's better to learn that with one ugly form than with nine finished screens.
- **Session handling comes before the screens** because every screen depends on it.
- **The background comes late on purpose.** It's fun and has no natural end. By then there's a real page to measure it on.

## Slices in detail

### 0. Design
**Done 2026-12-29:** the screens are approved and exported, the tokens are written down. Left: commit and merge the branch.

Done when: one direction is chosen, tokens are written down for light and dark, and each F1 screen exists for desktop and phone with its loading, empty and error states. See [../design/README.md](../design/README.md).

### 1. Scaffold
- Vite, TypeScript, Oxlint, Prettier, Vitest, one trivial test.
- CI: a frontend job behind a path filter, included in `Is CI ok?`; `npm audit`; the npm ecosystem in Dependabot.
- *You decide:* the folder structure.

### 2. Walking skeleton
- Vite proxy for `/v1`, generated API types, the API client, a bare login form, and a page that shows `GET /v1/users/me`.
- **Backend part:** CORS with credentials, the missing methods (`PATCH`, `PUT`, `DELETE`), `Retry-After` exposed, the new origin and host in the settings.
- **Needs from you:** a domain (about $10 a year) and a decision on where the static files are hosted.
- Done when: login, reload, still logged in, on the real domain, in Chrome, Firefox and Safari.
- *Learn:* same-site and same-origin, seen in the browser's own tools.

### 3. Session handling
- One refresh at a time however many requests fail, two tabs refreshing together, an expired token on public reads, protected routes, logout in every tab.
- Done when: tests prove that ten parallel `401`s cause one refresh, and that a lost race doesn't log the user out.
- *Learn:* sharing one promise between callers, cross-tab messages.

### 4. Design system
- [Tokens](../design/tokens.md) to CSS variables, light, dark and system theme with no flash on load, base components, the app layout.
- **Accent colours:** users may pick any `#RRGGBB`, so the app has to derive a readable version for each theme. The limits are in [tokens.md](../design/tokens.md#accent-colours).
- *Learn:* contrast maths, `oklch`, headless components.

### 5. Auth screens
- Register and login with all answers the API gives: `400` breached password, `401`, `403`, `409` taken, `422`, `429` with a countdown, `503` and `504` when the password check is down.
- There's no password reset yet (M5), so the login page must not promise one.

### 6. Feed and posts
- **"Just posted":** the distinct authors of the newest posts, taken from the feed's first page, so it needs no new endpoint. The preview loads the person's public profile when it's opened.
- "Just posted" stays in place while the posts scroll. *Back to top* and *new post* appear once the post form is off screen; the new post box and the form share one draft.
- The post form grows with its text. Plan for a page column that can move aside: from M3, open chat windows take space next to the feed.
- Infinite scroll on `next_cursor`, create, edit and delete, likes that react at once and roll back on failure, a signed-out feed.
- *Learn:* query keys, cache updates, optimistic updates.

### 7. Profile and settings
- Public profile with posts, edit profile (name, bio, pronouns, accent, theme, visibility) in settings with a side menu, one URL per section, a warning before leaving with unsaved changes, username change (once a day), sessions list with revoke, log out everywhere, block.
- *Open:* unblocking needs a backend endpoint first (see [../CLAUDE.md](../CLAUDE.md#open-questions)).

### 7b. People search
- **Agreed 2026-12-29 as part of F1:** without it, people can only be found through the feed. It's the first slice that starts in the backend: endpoint, index, rate limit and tests, then the page.
- The page: results while typing, only for the newest text (an older, slower answer must not replace a newer one), the text in the URL (`?q=`), previous results kept while the next ones load.
- M3 reuses the finder for *New chat*.
- *Open:* some of the endpoint's rules (see [../CLAUDE.md](../CLAUDE.md#open-questions)).
- *Learn:* prefix and trigram indexes, `EXPLAIN`, debouncing, cancelling requests.

### 8. Living background
- **Decided 2026-12-29:** a night street on login and register, whose windows slowly switch on and off. The feed has no background animation.
- After a login, "your" window lights up in your accent colour with an arrow and "you", then the feed opens. `POST /v1/auth/login` already returns the profile with `accent_color`, so it needs no extra request. After registering, the colour is neutral. Slice 5 ships with a still picture.
- Limits, agreed before any code: no effect on typing or scrolling, paused in hidden tabs, a still version for reduced motion, and a page that's complete without it.
- *Learn:* canvas or WebGL, the frame budget, profiling.

### 9. Harden and release
- CSP and Permissions-Policy on the frontend's HTML, a keyboard and screen-reader pass, one Playwright smoke test, `/docs` off in production, README with screenshots, then the usual definition of done in `../../wyd-backend/CLAUDE.md`.

## Not in F1

- Chat (M3), including the messages corner, the lit windows, *New chat* and *Say hi* on profiles. The app layout keeps a place for them, but F1 shows no dead chat buttons. The final screens are designed when M3 starts; a sketch is on the canvas.
- Avatars, banners and images (M4). Until then a person is their initial and their accent colour.
- Comments, follows, searching posts and notifications: there's no API for them.

## Schedule

The current target for `v0.4.0` is 2027-01-17. It was set on 2026-12-15, before this design phase existed, and there are exams in that window. The design is done now, so set a new date when the slices are agreed; people search added backend work to F1.
