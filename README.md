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

## Install and evaluate

Follow the [self-hosting runbook](docs/OPERATIONS.md) to install FlowPilot with Docker Compose. Once signed in, use the [demo walkthrough](examples/DEMO.md) to run data, document and email workflows with synthetic inputs. See the [release checklist](docs/RELEASE_ACCEPTANCE.md) for distribution gates and the [product completion tracker](docs/PRODUCT_COMPLETION.md) for prior verification.

## Repository structure

- backend/ - Backend application and workflow engine
- frontend/ - Web application
- compose.yaml - Local PostgreSQL and Redis services
- docs/ - Engineering documentation

## Run locally

Start PostgreSQL, Redis, the API, worker, and scheduler using the [backend setup](backend/README.md). Then start the [visual builder](frontend/README.md) and open http://localhost:3000. Use the [current API contract](docs/PRODUCT_COMPLETION.md) and the [self-hosting runbook](docs/OPERATIONS.md).

## Licensing

All rights reserved.
Commercial self-hosting requires a signed agreement. See the [draft commercial terms](docs/COMMERCIAL_LICENSE_DRAFT.md).
