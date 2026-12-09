# FlowPilot

A modular, self-hosted business automation and
workflow orchestration platform.

## Vision

Enable businesses to automate repetitive operations,
connect applications, process data, generate reports
and monitor workflow executions.

## Technology

- Frontend: Next.js and TypeScript
- Backend: FastAPI and Python
- Database: PostgreSQL
- Background processing: Celery and Redis
- Infrastructure: Docker Compose

## Development status

FlowPilot is moving from its verified MVP to a tenant-aware self-hosted product. See the [product completion tracker](docs/PRODUCT_COMPLETION.md) for verified capabilities and open release gates.

## Repository structure

- backend/ - Backend application and workflow engine
- frontend/ - Web application
- compose.yaml - Local PostgreSQL and Redis services
- docs/ - Engineering documentation

## Run locally

Start PostgreSQL, Redis, the API, worker, and scheduler using the [backend setup](backend/README.md). Then start the [visual builder](frontend/README.md) and open http://localhost:3000. Use the [current API contract](docs/PRODUCT_COMPLETION.md) and the [self-hosting runbook](docs/OPERATIONS.md).

## Licensing

All rights reserved.
Commercial licensing terms will be defined separately.
