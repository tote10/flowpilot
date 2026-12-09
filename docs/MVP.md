# FlowPilot MVP

This document records the single-operator baseline. Current authentication, workspace, and orchestration contracts are in the [product tracker](PRODUCT_COMPLETION.md).

## Repository assessment

FastAPI, SQLAlchemy sessions, Alembic, Redis, the Celery diagnostic, health checks, and local Compose services were already in place. The workflow schema, engine, trigger routes, real execution tasks, and visual builder were missing. The frontend was a Next.js starter with React Flow already installed.

## Delivery order

1. Save and validate a DAG, queue it from the API, run it in Celery, and read its persisted execution.
2. Add JSON mapping, true/false paths, outbound HTTP, node retries, webhook secrets, and interval scheduling.
3. Connect workflow editing and execution inspection in React Flow. Verify with a real worker, database, broker, and browser.

## API contract

Base URL for local development is `http://localhost:8000/api/v1`. FastAPI serves OpenAPI at `http://localhost:8000/docs`. Successful list responses are JSON arrays. Validation errors use FastAPI's `detail` field.

| Method and path | Request | Response |
| --- | --- | --- |
| GET /workflows | | Active workflows |
| POST /workflows | Workflow write | Workflow, 201 |
| GET /workflows/{id} | | Workflow |
| PUT /workflows/{id} | Workflow write | Workflow |
| DELETE /workflows/{id} | | 204 |
| POST /workflows/{id}/run | `{"input": null}` or any JSON value in `input` | Queued execution, 202 |
| GET /workflows/{id}/executions | Optional `limit` and `offset` | Executions, newest first |
| GET /executions/{id} | | Execution |
| POST /workflows/{id}/webhook | | `{"token":"…"}`, shown once and rotated on every call |
| DELETE /workflows/{id}/webhook | | 204 |
| POST /webhooks/{id} | Raw JSON with `X-Webhook-Token` header | Queued execution, 202 |

Workflow writes contain `name`, `definition`, and optional `schedule_seconds` (null to disable or 60–2592000). Reads add `id`, `webhook_enabled`, `created_at`, and `updated_at`. A definition has `nodes` and `edges`. A node has `id`, `type`, `label`, `position:{x,y}`, and `config`. Node IDs accept letters, digits, underscores and hyphens. The name `input` is reserved. An edge has `source`, `target`, and optional `branch` (null or the strings `"true"` and `"false"`). Each graph starts at exactly one trigger. A join waits for all predecessors and runs if at least one incoming edge is active.

| Node type | Configuration | Output |
| --- | --- | --- |
| trigger | `{}` | Raw input |
| transform | `{value: JSON}` | Resolved JSON |
| condition | `{left: JSON, right: JSON, operator: "eq" or "ne"}` | Boolean |
| http | `{url: string, method: "GET" or "POST" or "PUT" or "PATCH" or "DELETE", body?: JSON, retries?: 0–3}` | `{status,body}` |

An exact reference such as `{{input.customer.id}}` or `{{fetch.body.items.0}}` resolves to its original JSON type. References can point to prior executed nodes. Missing values fail the step. Condition edges require a true or false branch. Other edges have no branch.

Executions include `id`, `workflow_id`, `trigger` (manual, webhook, schedule), `status` (queued, running, succeeded, failed), `input`, `created_at`, `started_at`, `finished_at`, `error`, and `steps`. Step fields are `node_id`, `status` (succeeded, failed, skipped), `attempts`, `output`, and `error`.

## Demonstration

1. Start the API, worker, scheduler, and web app using the repository READMEs.
2. In the builder, create a workflow and connect a Trigger to a Transform. Set the Transform's JSON value to `{"customer":"{{input.customer}}"}`. Save it and run with `{"customer":"Acme"}`.
3. Open Executions and select the run to see each step and its output. The Transform returns `{"customer":"Acme"}`.
4. Enable the webhook in the workflow settings. Publish JSON to `POST /api/v1/webhooks/{id}` with the issued token in the `X-Webhook-Token` header. The new execution appears in the same history.
5. Set the schedule to 60 seconds and save. The first scheduled run becomes eligible after one minute. Scheduled input contains `scheduled_for`, the timestamp of the scheduled occurrence.

The API queues a copy of the workflow definition and the input in PostgreSQL. Celery Beat asks the worker to check for due executions every five seconds. The dispatcher leases each queued execution and can redeliver it after a broker failure. Workers claim each execution atomically before performing actions. Edits apply to newly queued runs. Deleting a workflow stops future triggers and preserves its existing execution history. An overdue schedule enqueues one run and resumes from the current time.

HTTP actions are limited to exact origins allowed by the operator. Transient transport failures, HTTP 408, 429, and 5xx responses can be retried with a short exponential delay. A retried request may repeat a side effect, so enable retries for repeatable calls. Other failures stop the run and preserve completed steps. Interrupted runs are marked failed after the worker timeout window. A run has a 60-second execution budget, a 256 KiB limit per JSON input or step output, and a 1 MiB limit across step outputs. Workflow definitions are also limited to 256 KiB.

The management API and editor are intended for one trusted operator. Use a TLS reverse proxy to expose only the webhook route if external callers need it. Store credentials outside workflow definitions and inputs. The MVP stores execution data in the database and has no automatic retention policy.
