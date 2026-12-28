# Development

Setup, tests, configuration and the code layout.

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
│   ├── clients/           # calls to outside HTTP services (HIBP); map transport errors to domain exceptions
│   ├── services/          # business rules; raise domain exceptions, know nothing about HTTP
│   ├── routes/v1/         # thin HTTP routers: parse → call service → return a schema
│   ├── middleware/        # the global per-IP rate limit (every route except /health) and the security headers
│   ├── utils/             # DB error → domain error translation, shared validators, client IP, rate-limit keys and helper
│   └── scripts/           # dev tools (print_ddl: show the DDL the models generate)
├── alembic/               # migrations (async env.py)
├── tests/                 # pytest suite: auth/, users/, posts/, repositories/, db/, plus app-wide tests (CSRF, config, dependencies, client IP, rate limits)
├── docs/                  # these docs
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

## Tests

The tests run against a local Postgres in Docker, never against Neon.

```bash
docker compose up -d   # Postgres 18 on 127.0.0.1:5433, database db_testing (password from DB_PASSWORD in .env)
uv run pytest
uv run pytest --cov=app --cov-branch   # line + branch coverage report
```

`TEST_DATABASE_URL` (from the environment, otherwise from `.env`) must point at `db_testing` on localhost; `tests/conftest.py` refuses to start otherwise, so a typo can't wipe a real database. The schema is built with Alembic (the triggers don't exist in `create_all`), and each test runs in a transaction that is rolled back.

No test reaches the network: every test client gets a fake HIBP (the `hibp_client` fixture puts an `httpx.MockTransport` client on `app.state`), and a test that needs another HIBP answer passes its own handler to the fixture.

Code quality: `pre-commit run --all-files` runs ruff, ruff-format, gitleaks, strict mypy, and actionlint and zizmor for the GitHub workflows (the same hooks run on every commit).

CI ([`.github/workflows/ci.yaml`](../../.github/workflows/ci.yaml)) runs lint, the format check, mypy and the tests on every PR, plus `pip-audit` when `pyproject.toml` or `uv.lock` changes. A PR that changes only `*.md` files skips them, and every push to `main` runs everything except `pip-audit`, which again needs a dependency change. The last job, `ci-ok`, fails if a job that should have run didn't pass. Separate workflows run gitleaks, actionlint and zizmor on every PR and push to `main`, gitleaks scans the full history every day, and a daily pip-audit catches vulnerabilities published since the last dependency change. Dependabot opens weekly update PRs for the Python packages, the GitHub Actions and the pre-commit hooks, for versions at least 7 days old; its security updates don't wait.

A review agent ([`claude.yaml`](../../.github/workflows/claude.yaml)) answers when the repo owner writes `@claude` on a PR. It reviews and explains, can't change code, and isn't a required check.

`main` accepts only PRs that are up to date with it and pass `Is CI ok?`, gitleaks, actionlint and zizmor. Nobody can bypass this, the owner included.

## Configuration

All settings come from environment variables (or `.env` locally). Missing or invalid values make the app **fail at startup** instead of misbehaving later.

| Variable | Example | Purpose |
|---|---|---|
| `DATABASE_URL_POOLING` | `postgresql+asyncpg://user:pass@ep-xxx-pooler.region.aws.neon.tech/db` | Neon **pooled** connection string, used by the app |
| `DATABASE_URL_NO_POOLING` | `postgresql+asyncpg://user:pass@ep-xxx.region.aws.neon.tech/db` | Neon **direct** connection string, used by Alembic (PgBouncer's transaction mode breaks migrations) |
| `ENVIRONMENT` | `dev` or `prod` | Required, no default. `dev` enables SQL echo logging (statements only, parameters hidden). `prod` takes the client IP from the required `X-Real-IP` header (missing or invalid → `500`); `dev` uses the socket peer and ignores the header |
| `CORS_ORIGINS` | `["http://localhost:5173"]` | JSON list of allowed browser origins (the frontend). Checked at startup, and the app won't boot otherwise: each entry exactly `scheme://host[:port]` as a browser sends it (lowercase host, no default port, no path or trailing slash), no `*`, `http` only when `ENVIRONMENT=dev`. May be empty |
| `ALLOWED_HOSTS` | `["localhost", "127.0.0.1"]` | JSON list of `Host` values the app answers; anything else gets `400`. Checked at startup: plain lowercase host names or IPv4 addresses only (no port, no `*` wildcard, no IPv6), never empty. Production also needs `healthcheck.railway.app` ([deployment](deployment.md)). The tests set their own value |
| `JWT_SECRET` | output of `python -c "import secrets; print(secrets.token_urlsafe(32))"` | HS256 signing key, at least 43 characters. Different per environment |
| `JWT_ACCESS_TOKEN_LIFETIME` | `15` | Access token lifetime in **minutes** (5–15). It is also the longest a stolen access token stays usable if the per-request session check were ever skipped |
| `REFRESH_TOKEN_GRACE_WINDOW` | `5` | Seconds (3–30) during which an already-rotated refresh token gets a plain `401` instead of revoking the session, so two tabs refreshing at once don't log the user out |
| `TLS` | `true` | Optional, default `true`. Verified TLS to the database. Only the tests turn it off (local Docker Postgres) |
| `TEST_DATABASE_URL` | `postgresql+asyncpg://tests:<DB_PASSWORD>@localhost:5433/db_testing` | Tests only: the local Docker database |
| `DB_PASSWORD` | any local password | Tests only: read by `compose.yaml` for the test Postgres |

Do not put `?sslmode=...` in the URLs: asyncpg doesn't understand libpq query parameters. TLS is configured in code (see [design](design.md#database-and-lifecycle)).
