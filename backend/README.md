# FlowPilot backend

Use Python 3.12, uv, and Docker Compose. If the repository root has no `.env`, create one from `.env.example` and choose a local PostgreSQL password before first starting PostgreSQL. Keep the existing file and credentials if the database is already initialized. Quote the password in `.env` if it contains special characters such as `@` and `#`.

From the repository root:

```sh
docker compose up -d
cd backend
uv sync --locked
uv run --locked alembic upgrade head
uv run --locked backend
```

Set `BOOTSTRAP_TOKEN` in the root `.env` to a random installation token of at least 32 characters. For loopback HTTP development set `SESSION_COOKIE_SECURE=false`. Start the frontend and use **First-time setup** to create the installation owner. All workflow operations require a session or scoped API key and a workspace ID. See the [current API contract](../docs/PRODUCT_COMPLETION.md).

Settings load from the root `.env` in the source checkout regardless of the working directory. Exported environment variables override dotenv values. `CORS_ORIGINS` is a JSON list of explicit origins, with `http://localhost:3000` allowed by default. `LOG_LEVEL` controls JSON application logs. `DEPENDENCY_TIMEOUT_SECONDS` controls PostgreSQL connection, pool checkout, and statement timeouts and Redis socket timeouts.

From `backend/`, start the worker and scheduler in two additional terminals.

```sh
uv run --locked celery -A backend.workers.worker:app worker --concurrency=2 --loglevel=info
```

```sh
uv run --locked celery -A backend.workers.worker:app beat --loglevel=info --schedule "$(mktemp -d)/flowpilot-celerybeat"
```

The API binds to loopback by default. The worker uses Celery's prefork pool to enforce a hard execution timeout. Beat checks for queued and scheduled work every five seconds. Run one Beat instance for this setup.

Set `HTTP_ALLOWED_ORIGINS` in the root `.env` to a JSON list of trusted, exact origins such as `["https://api.example.com"]`, then restart the worker. HTTP requests use that allowlist and stop at redirects. For a private destination, add the exact origin to both `HTTP_ALLOWED_ORIGINS` and `HTTP_PRIVATE_ORIGINS`. The production reverse proxy and secret-handling procedure are in the [self-hosting runbook](../docs/OPERATIONS.md).

Probe the API from another terminal:

```sh
curl -fsS http://127.0.0.1:8000/
curl -fsS http://127.0.0.1:8000/api/v1/health/live
curl -i http://127.0.0.1:8000/api/v1/health/ready
```

Readiness runs a PostgreSQL query and a Redis ping. It returns HTTP 503 and names any unavailable dependency.

Run these commands from `backend/`:

```sh
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked pytest
uv run --locked pytest -m integration
uv run --locked alembic current
uv run --locked alembic upgrade head --sql
```

The default test suite runs without services. Integration tests use PostgreSQL and Redis from the local settings, create and remove a temporary schema, and start a loopback HTTP endpoint. The configured PostgreSQL role needs permission to create a schema for the integration suite.

With the worker running, enqueue the diagnostic task:

```sh
uv run --locked python -c 'from backend.workers.worker import app; print(app.send_task("flowpilot.diagnostic").get(timeout=10))'
```
