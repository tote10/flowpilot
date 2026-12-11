# Development Progress

See [configurable automation](NEXT_PHASE.md) for the current milestones, verification and next implementation step.

## Completed
- Python and Node.js environments.
- Docker and Docker Compose installation.
- Backend initialization and dependencies.
- Backend dependency import verification.
- Frontend initialization and dependencies.
- Frontend startup verification.
- TypeScript and ESLint checks.
- Codex and Copilot authentication.
- Repository inspection and ignore-rule repairs.
- Private GitHub repository setup (owner confirmed).
- FP-001B: Architecture, roadmap, and progress documentation.
- FP-002: Local PostgreSQL and Redis verified through the backend readiness check.
- FP-003: FastAPI factory and lifespan, typed settings, JSON application logs, and configurable CORS.
- FP-004: Synchronous SQLAlchemy engine and request sessions. Alembic online and offline checks passed.
- FP-005: Root, liveness, and readiness endpoints. Readiness passed against local PostgreSQL and Redis, and the Celery diagnostic completed through Redis.
- FP-006: Ruff passed, along with 13 unit tests and 2 opt-in integration tests. The backend GitHub Actions workflow is configured and awaits its first hosted run.

- MVP: Workflow CRUD, DAG execution, manual and token-protected webhook triggers, interval scheduling, JSON transforms, conditions, HTTP actions, retries, and persisted execution results.
- MVP: React Flow editor with workflow management, trigger configuration, and execution inspection.

## Current work

- Tenant identities and workspaces, scoped automation credentials, workflow revisions, and typed connectors have implementation and test evidence in the [product completion tracker](PRODUCT_COMPLETION.md).
- Production installation and commercial release acceptance gates remain open.
