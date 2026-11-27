# FlowPilot Architecture

## Architectural style
Modular monolith with background workers.

## Components
- Next.js: user interface and workflow configuration.
- FastAPI: REST API and application services.
- PostgreSQL: persistent application data.
- Redis: background task broker.
- Celery: asynchronous workflow execution.
- Docker Compose: local infrastructure and deployment.

## Backend modules
- api: HTTP endpoints.
- core: application configuration.
- db: database connections.
- models: persistence models.
- schemas: request and response contracts.
- services: application business logic.
- engine: workflow execution.
- integrations: reusable automation nodes.
- workers: background processing.

Preserve the existing backend/src/backend package.

## Execution engine
- Validate workflow definitions.
- Detect invalid connections and cycles.
- Resolve node execution order.
- Execute registered node handlers.
- Pass outputs between nodes.
- Record execution results and failures.

Initially support directed acyclic graphs.

## Security
- Encrypt stored credentials.
- Restrict unauthorized network and file access.
- Prevent SSRF and path traversal.
- Validate workflow configurations.
- Enforce execution timeouts and resource limits.
- Redact sensitive information from logs.
- Enforce workspace isolation before multi-user deployment.
