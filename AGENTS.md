# FlowPilot Engineering Instructions

## Project
FlowPilot is a commercially licensed, self-hosted
business automation and workflow orchestration platform.

## Technology stack
- Python 3.12 and uv
- FastAPI, SQLAlchemy, Alembic
- PostgreSQL, Redis, Celery
- Next.js, TypeScript, Tailwind CSS
- React Flow, Zustand, TanStack Query
- Docker Compose

## Architecture
- Modular monolith with background workers.
- Preserve backend/src/backend package structure.
- Keep the workflow engine independent of infrastructure.
- Initially support directed acyclic graphs.
- Prefer simple, maintainable implementations.

## Engineering rules
- Read relevant documentation before implementation.
- Inspect existing code before modifying it.
- Implement only the assigned task.
- Use type annotations and explicit interfaces.
- Never hardcode or commit secrets.
- Validate external inputs.
- Add tests for success and failure cases.
- Preserve dependency lockfiles.
- Avoid unnecessary dependencies and abstractions.
- Never disable tests to hide failures.
- Do not commit, push or deploy without approval.

## Commercial rules
- Preserve ownership of reusable platform components.
- Review third-party dependency licenses.
- Protect customer information.
- Do not automatically apply an open-source license.

## Token efficiency
- Avoid unnecessary repository-wide scans.
- Read only relevant files.
- Avoid repeating existing documentation.
- Keep completion reports concise.
- Ask questions only when genuinely blocked.

## Completion report
- Files changed.
- Implementation summary.
- Tests and results.
- Remaining issues.