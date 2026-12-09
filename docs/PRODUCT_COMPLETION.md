# FlowPilot product completion

Release status is **in development**. A milestone is complete only when its acceptance checks pass and the evidence is recorded here. Keep the existing workflow engine and deployment foundation runnable at every migration boundary.

## Repository audit

The checkout is on `main`. The verified MVP and foundation changes are in the working tree. Preserve those changes and both dependency lockfiles. The MVP has one Alembic revision for workflows and executions, a single-operator workflow API and React Flow UI, PostgreSQL-backed dispatch, Celery workers and Beat, interval schedules, hashed webhook tokens, and allowlisted HTTP actions. Compose starts the data services. CI currently runs backend static checks and tests that need no services. The locked Python environment includes HTTPX, cryptography, PostgreSQL support, and openpyxl. The frontend already uses React Flow and TanStack Query.

## Work and acceptance criteria

| ID | Requirements | Dependencies | Acceptance criteria | Status |
| --- | --- | --- | --- | --- |
| P1 | Repository audit, existing baseline, implementation tracker | Existing checkout and local services | Inventory and contracts reviewed. Unit, infrastructure, and frontend checks recorded. | Verified against current checkout |
| S1 | Identity, password hashing, bootstrap, sessions, password reset | P1, PostgreSQL, Redis, SMTP for reset delivery | One-time bootstrap adopts legacy workflows. Credentials are not logged. CSRF, expiration, rate limits, reset replay, and session revocation tested. | Implemented and regression-tested. Live reset email delivery pending |
| S2 | Workspaces, invitations, roles, tenant isolation, audit | S1 | Every protected workflow and execution route checked across workspaces and roles. Invitations expire and cannot be replayed. Audit records attribute mutations. | Verified locally with migration, authorization tests, and Chrome |
| S3 | Encrypted credentials, scoped API keys, webhook security and SSRF protection | S2, operator encryption and egress configuration | Keys enforce workspace and scope. Credential values are encrypted at rest and never listed. Webhooks reject invalid/replayed signed requests as applicable. HTTP rejects forbidden destinations and redirects. | Verified locally with replay, scope, storage, IP-policy, and redirection checks. Production key rotation still pending |
| O1 | Drafts, immutable workflow versions, publishing, replay and idempotency | S2 | Draft changes do not affect published triggers. Runs identify their version. Repeated idempotent submissions return one execution. Replay is explicit. | Verified locally |
| O2 | Configurable timeouts, cancellation, retry policy, recovery, concurrency limits | O1, worker delivery model | Races, worker loss and exhausted retries are tested. Limits bound work per tenant and run. Uncertain external side effects are surfaced. | Verified locally for time budgets, cancellation, stale claims, backoff and concurrency. Broker/outage and external idempotency drills pending |
| O3 | Parallel execution, bounded loops, batches, sub-workflows | O2 | Branch ordering and joins, loop/depth limits, batch backpressure, and nested failures are tested. | Implemented bounded batches, pinned sub-workflows, and opt-in native-node parallelism |
| O4 | Cron and timezones, execution retention | O1, worker scheduler | Cron and daylight-saving behavior are defined and tested. Retention removes eligible records without deleting active or foreign-tenant executions. | Verified locally with DST and retention tests |
| I1 | Typed integration SDK, credential requirements, standardized errors | S3, O1 | Connector config, input/output, and errors validated through a fake transport and a reference implementation. | Implemented and tested through the connector catalog and real workflow execution |
| I2 | HTTP, SMTP, Telegram, Discord, Slack | I1 | Local endpoint tests exercise real protocol calls. Live provider claims require separate evidence. | Live local HTTP verified. Messaging and SMTP tested with simulated transports |
| I3 | CSV, Excel, PDF generation and extraction, PostgreSQL, MySQL, Google Sheets, configurable AI | I1 | Fixtures cover success and invalid inputs, size limits and redaction. Tests distinguish simulated and live integrations. | Files and local PostgreSQL verified. MySQL, Google Sheets, and AI provider calls tested with simulated transports |
| F1 | Auth and workspace UI, stable OpenAPI contracts, errors and examples | S1, S2 | Frontend agent verifies auth, workspace switching, role controls and tenant-scoped runs. Backward-compatible workflow shapes are documented. | Verified in Chrome against an isolated authenticated API and worker. Advanced controls integrated |
| F2 | Advanced workflow UI and real-time execution events | F1, O1–O4, I1 | Authorized subscribers see only their workspace. Reconnect and missed-event recovery tested. | SSE API and builder controls implemented. Builder polls execution history. Reconnect load testing remains open |
| D1 | Reproducible self-hosted deployment, migration, TLS, secrets, backup/restore | S1–S3 | Clean install and in-place upgrade verified. Restore tested against a populated installation. | Compose syntax verified. Docker socket access blocks image builds, clean install and restore drill |
| D2 | Logging, health, metrics, worker monitoring, CI/CD, dependency checks | D1 | Runtime signals and operational runbooks exercised. CI runs security checks and service-backed suites. | Runtime metrics and CI gates added. Public package advisory scans passed locally. Hosted CI and alerts not exercised |
| R1 | Business templates, release verification and performance | S1–D2 | Representative workflows verified trigger to output. Unit, authorization, integration, end-to-end, concurrency, recovery, security, and load gates pass. | Release gate open. Workflow examples and local verification available |

## Evidence and blockers

- The verified MVP baseline had 22 backend tests. The current pre-change run independently passed its three PostgreSQL/Redis integration tests, frontend ESLint, and TypeScript. The initial sandbox-only unit runner stalled. Service-authorized regression runs later included all inherited unit tests.
- The PostgreSQL integration suite upgrades from the MVP schema, preserves seeded legacy workflow ownership, checks Alembic schema drift, starts a real Redis-backed worker, and verifies outbound HTTP retries and concurrent claims.
- Chrome against isolated services exercised bootstrap, login/logout, workspace switching, invite acceptance, viewer restrictions, role changes, and workflow creation, editing, reload, successful execution and deletion.
- npm identified two transitive advisories. The compatible lockfile update cleared both. pip-audit reported no known vulnerabilities in the locked backend set.
- Final acceptance run on the current checkout passed **57 backend tests**, Ruff lint and format checks, offline Alembic SQL generation, frontend ESLint and TypeScript, and the Next.js production build. Chrome passed the authenticated workspace and workflow journey again after the advanced builder controls were added.
- The engine-only performance smoke ran 250 serial 50-node transform workflows at 4.85 ms p95 in this environment. It excludes database, broker, network, and multi-worker load.
- Docker Compose syntax passed. Even with sandbox escalation, Docker denied access to its daemon socket. Image builds, the complete Compose installation, and restore rehearsals are unverified. Live provider verification, failure-injection and multi-worker load exercises, and hosted CI are also open.
- Production release remains blocked by every open acceptance gate above. Live third-party integration verification also requires provider credentials. Local simulations can verify protocol behavior independently.
- Security design references include the OWASP guidance for [password storage](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html), [session management](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html), and [password reset](https://cheatsheetseries.owasp.org/cheatsheets/Forgot_Password_Cheat_Sheet.html).

## Authentication and workspace API contract

The API uses `/api/v1`. OpenAPI is served at `/docs`. The browser uses the HTTP-only session cookie with `credentials: "include"`. Send `X-FlowPilot-CSRF: 1` for browser mutations and `X-Workspace-Id: <uuid>` on existing workflow and execution endpoints. Responses retain the existing workflow and execution JSON shapes. Authentication failures return 401, permission and browser-origin failures return 403, and foreign resources return 404. Input errors use FastAPI's `detail` field. Health checks and webhook invocations retain their own access rules.

| Route | Input | Result |
| --- | --- | --- |
| POST /auth/bootstrap | `{email,password}` and `X-Bootstrap-Token` | First installation owner and session |
| POST /auth/login | `{email,password}` | `{id,email}` and a new session |
| GET /auth/me | Session cookie | `{id,email}` |
| POST /auth/logout | Session cookie | 204 and session revocation |
| POST /auth/password-reset/request | `{email}` | 202 for every admissible address |
| POST /auth/password-reset/confirm | `{token,password}` | 204 and old session revocation |
| GET /workspaces | Session cookie | `[{id,name,role}]` |
| POST /workspaces | `{name}` | `{id,name,role}` |
| GET /workspaces/{id}/members | Session and workspace membership | `[{id,email,role}]` |
| PATCH /workspaces/{id}/members/{user_id} | `{role}` | Updated member |
| DELETE /workspaces/{id}/members/{user_id} | Owner or authorized administrator | 204 |
| POST /workspaces/{id}/invitations | `{email,role}` | `{id,token,expires_at}` delivered privately by the inviter |
| POST /auth/invitations/accept | `{token,password?}` | `{id,email}` and session |

A viewer can read workflows and execution history. An editor can also edit and run workflows and manage their webhooks. Owners and admins can manage invitations and permitted members. Admins cannot change other admins or owners. Ownership transfer is a separate lifecycle operation.

## Versioned workflow and execution contracts

Existing workflow create and update calls still publish a new version, preserving the editor's save-and-run behavior. `PUT /workflows/{id}/draft` accepts the same payload and saves a draft. `POST /workflows/{id}/publish` publishes the latest draft. `GET /workflows/{id}/versions` lists version snapshots. Workflow responses add `draft_version` and `published_version`. Manual runs use the current draft. Scheduled and webhook runs use the active published version. Execution responses add `workflow_version`, `replay_of`, and `timeout_seconds`. Execution rows predating versioning keep their captured definition and have a null version.

`POST /executions/{id}/cancel` accepts queued or running work and records `cancelled`. Workers check cancellation before starting the next node or retry. An in-flight external request can still take effect. `POST /executions/{id}/replay` queues a finished run's captured input, definition, and time budget. On manual run and replay, `Idempotency-Key` returns the original execution on duplicate submission. Reusing the key for a different request returns 409. A worker can only make one database claim for an execution. External services that lack their own idempotency guarantees can still receive duplicate requests from retries or explicit replays.

`GET /executions/{id}/events` uses the same workspace header and authorization as the detail endpoint. It emits `execution` SSE events containing the current execution JSON, heartbeats, and a `reconnect` event after a bounded connection window. Reconnect to receive a fresh snapshot. A terminal snapshot ends the stream. Authorization is checked before streaming and on later refreshes. The browser can use a streaming fetch to supply the workspace header or continue polling.

Workflow writes accept a schedule interval or the pair `cron` and `timezone`. For example, `{"cron":"0 9 * * 1-5","timezone":"Africa/Addis_Ababa"}` runs at 9 a.m. local time on weekdays. Time zones use the IANA database. The scheduler skips nonexistent local times and can trigger twice for two distinct clock instants sharing the same local time during a fall-back transition. `timeout_seconds` accepts 1–60. `WORKSPACE_CONCURRENCY` bounds concurrent running executions per workspace. Optional `EXECUTION_RETENTION_DAYS` deletes finished execution records in bounded batches. Configure retention only after agreeing on customer data and audit requirements.

A data-only `for_each` node accepts `{items,value,limit}` and evaluates its template with `{{item}}` and `{{index}}` for at most 100 items. A `subworkflow` node accepts `{workflow_id,version,output_node,input}`; it runs a pinned published version from the same workspace and returns the selected node output. Calls reject cycles and cap nesting at three levels below the root, with a combined limit of 200 steps. Definitions may set `parallelism` from 1 through 4. Independent native nodes may run concurrently. Integration and sub-workflow nodes run serially within a DAG. In parallel mode references must point to upstream nodes so scheduling order cannot change their meaning.

### Webhook signatures and workspace secrets

`POST /workflows/{id}/webhook?mode=signed` issues a one-time signing secret and selects signature mode. The default `mode=token` preserves existing webhook clients. In signature mode send `X-Webhook-Timestamp` (Unix seconds), `X-Webhook-Delivery` (delivery identifier), and `X-Webhook-Signature` (lowercase hex HMAC-SHA256 over the bytes of `timestamp.delivery.` plus the exact HTTP body). Signatures expire after five minutes. Duplicate deliveries return the original execution and do not enqueue another. Token-authenticated senders can also supply `X-Webhook-Delivery` to deduplicate their submissions.

Workspace owners and admins can list and write `/workspaces/{id}/credentials` with `{name,kind,secret}` and delete individual entries. Reads return metadata. Secret ciphertext binds to workspace, credential ID and kind. Workspace owners and admins can issue and revoke `/workspaces/{id}/api-keys` and read `/workspaces/{id}/audit`. API keys have an explicit expiry, remain scoped to the creator's workspace membership, and permit only selected actions from `workflows:read`, `workflows:write`, and `workflows:run`. Tokens are returned only at issuance.

### Integration SDK

`GET /connectors` returns each connector's parameter schema, output schema, and credential kind. A workflow node of type `integration` uses `{connector,params,credential_id?,retries?}`. Parameters can include workflow references. The engine resolves and validates those values before making a request. Credentials are resolved by workspace and kind at execution time. All messaging providers use operator-approved egress origins and report acceptance without returning their authorization material.

| Connector | Configuration |
| --- | --- |
| HTTP node | Existing URL, method, body, and bounded retry configuration. Exact operator origin allowlist, DNS pinning, IP checks and no redirects |
| `csv.read`, `excel.read`, `pdf.extract` | `{content}` with base64 data. Limits on file size and parser work. PDF extraction reads embedded text |
| `csv.write`, `excel.write` | `{rows}` containing JSON scalar values. Output is base64 and media type |
| `pdf.generate` | `{title,text}` for bounded plain-ASCII text documents |
| `smtp.send` | Sender, recipient, subject and text. Workspace `smtp_login` contains JSON username/password. Installation config fixes the TLS relay endpoint |
| `slack.send`, `discord.send`, `telegram.send` | Text and Telegram chat ID where applicable. Use `slack_webhook`, `discord_webhook`, or `telegram_bot` credentials |
| `postgres.read_rows`, `mysql.read_rows` | Table, columns, optional schema, equality filter, order and limit. Use database, username and password in `postgres_login` or `mysql_login`. The administrator configures the host and port. Use a dedicated read-only database user |
| `google_sheets.read`, `google_sheets.append` | Spreadsheet ID and range, plus rows for append. Use a current scoped OAuth token as `google_sheets_oauth`. Token refresh is an open lifecycle item |
| `ai.complete` | Model, prompt, and maximum token budget. `openai_compatible` contains JSON origin, optional path and optional API key. Keyed requests require HTTPS. Local compatible providers can run without a paid service |

The provider adapters use the official protocol references for [Slack](https://docs.slack.dev/messaging/sending-messages-using-incoming-webhooks/), [Discord](https://docs.discord.com/developers/resources/webhook#execute-webhook), and [Telegram](https://core.telegram.org/bots/api#sendmessage). The PDF and MySQL dependencies are pinned in the lockfile. Their distribution notices are available from [pypdf](https://github.com/py-pdf/pypdf/blob/main/LICENSE), [ReportLab](https://pypi.org/project/reportlab/), and [PyMySQL](https://github.com/PyMySQL/PyMySQL/blob/main/LICENSE).

### Business workflows

Import either JSON definition as the body of `POST /api/v1/workflows`. Supply the authenticated session and workspace headers, then run it via the resulting workflow ID.

- [Route incoming orders](../examples/templates/order-priority.json) takes `{"order_id":"SO-42","priority":"high"}` and produces a queue assignment. The standard path handles other priorities.
- [Export an invoice register](../examples/templates/invoice-register.json) takes `{"invoices":[{"reference":"INV-42","customer":"Acme","total":125.10}]}` and returns an XLSX file as base64 in the register step. Decode the content and save it as an `.xlsx` file.
