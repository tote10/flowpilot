# FlowPilot product completion

See the [backend completion report](BACKEND_COMPLETION.md) for current file limits, frontend API contracts, and final backend verification.

Release status is **release candidate, production sign-off pending**. A milestone is complete when its acceptance checks pass and the evidence is recorded here.

## Repository audit

The sprint started from `e505378` on `main`. The earlier release baseline had four Alembic revisions, tenant-scoped workflows and execution history, PostgreSQL-backed dispatch, Celery workers and Beat, and a production Compose stack with Caddy. Hosted CI is configured for service-backed Python tests, frontend checks and dependency advisories. Both dependency lockfiles were preserved.

## Work and acceptance criteria

| ID | Requirements | Dependencies | Acceptance criteria | Status |
| --- | --- | --- | --- | --- |
| P1 | Repository audit, existing baseline, implementation tracker | Existing checkout and local services | Inventory and contracts reviewed. Unit, infrastructure, and frontend checks recorded. | Verified against current checkout |
| S1 | Identity, password hashing, bootstrap, sessions, password reset | P1, PostgreSQL, Redis, SMTP for reset delivery | One-time bootstrap adopts legacy workflows. Credentials are not logged. CSRF, expiration, rate limits, reset replay, and session revocation tested. | Verified with an actual authenticated TLS SMTP exchange to a local inbox, including reset replay rejection and session revocation |
| S2 | Workspaces, invitations, roles, tenant isolation, audit | S1 | Every protected workflow and execution route checked across workspaces and roles. Invitations expire and cannot be replayed. Audit records attribute mutations. | Verified locally with migration, authorization tests, and Chrome |
| S3 | Encrypted credentials, scoped API keys, webhook security and SSRF protection | S2, operator encryption and egress configuration | Keys enforce workspace and scope. Credential values are encrypted at rest and never listed. Webhooks reject invalid/replayed signed requests as applicable. HTTP rejects forbidden destinations and redirects. | Regression-tested. Rotated credentials and signed webhooks on the restored PostgreSQL installation and verified both after rerunning rotation |
| O1 | Drafts, immutable workflow versions, publishing, replay and idempotency | S2 | Draft changes do not affect published triggers. Runs identify their version. Repeated idempotent submissions return one execution. Replay is explicit. | Verified locally |
| O2 | Configurable timeouts, cancellation, retry policy, recovery, concurrency limits | O1, worker delivery model | Races, worker loss and exhausted retries are tested. Limits bound work per tenant and run. Uncertain external side effects are surfaced. | Worker-child crash, duplicate delivery, PostgreSQL outage, Redis outage and recovery rehearsed. Downstream exactly-once delivery is provider-dependent |
| O3 | Parallel execution, bounded loops, batches, sub-workflows | O2 | Branch ordering and joins, loop/depth limits, batch backpressure, and nested failures are tested. | Implemented bounded batches, pinned sub-workflows, and opt-in native-node parallelism |
| O4 | Cron and timezones, execution retention | O1, worker scheduler | Cron and daylight-saving behavior are defined and tested. Retention removes eligible records without deleting active or foreign-tenant executions. | Verified locally with DST and retention tests |
| I1 | Typed integration SDK, credential requirements, standardized errors | S3, O1 | Connector config, input/output, and errors validated through a fake transport and a reference implementation. | Implemented and tested through the connector catalog and real workflow execution |
| I2 | HTTP, SMTP, Telegram, Discord, Slack | I1 | Local endpoint tests exercise real protocol calls. Live provider claims require separate evidence. | HTTP and authenticated TLS SMTP passed locally. Telegram, Discord and Slack use simulated transports pending authorized provider credentials |
| I3 | CSV, Excel, PDF generation and extraction, PostgreSQL, MySQL, Google Sheets, configurable AI | I1 | Fixtures cover success and invalid inputs, size limits and redaction. Tests distinguish simulated and live integrations. | Files, real PostgreSQL, isolated MySQL and a local OpenAI-compatible HTTP contract passed. Google Sheets and live AI provider verification remain open |
| F1 | Auth and workspace UI, stable OpenAPI contracts, errors and examples | S1, S2 | Frontend agent verifies auth, workspace switching, role controls and tenant-scoped runs. Backward-compatible workflow shapes are documented. | Verified in Chrome against an isolated authenticated API and worker. Advanced controls integrated |
| F2 | Advanced workflow UI and real-time execution events | F1, O1–O4, I1 | Authorized subscribers see only their workspace. Reconnect and missed-event recovery tested. | Chrome received live execution events over Caddy. Twelve simultaneous streams delivered heartbeats and all twelve reconnects recovered the terminal snapshot |
| D1 | Reproducible self-hosted deployment, migration, TLS, secrets, backup/restore | S1–S3 | Clean install and in-place upgrade verified. Restore tested against a populated installation. | Isolated production Compose installation, MVP upgrade, local TLS and populated restore verified. Public certificate issuance remains open |
| D2 | Logging, health, metrics, worker monitoring, CI/CD, dependency checks | D1 | Runtime signals and operational runbooks exercised. CI runs security checks and service-backed suites. | Health, authenticated metrics, worker and scheduler signals, and package checks verified locally. Hosted CI and alert delivery remain open |
| R1 | Business templates, release verification and performance | S1–D2 | Representative workflows verified trigger to output. Unit, authorization, integration, end-to-end, concurrency, recovery, security, and load gates pass. | Both templates and the latest load profiles passed. Production sign-off remains pending |

## Business workflow functionality milestone

The [functional gap review and operator guide](PRODUCT_FUNCTIONALITY.md) covers new file storage, table operations, OCR, invoice extraction, connector lifecycle behavior and the template catalog. The migration head is `20261210_files`. The existing execution model and prior workflow templates were retained.

- Ruff lint and format, offline migration SQL, frontend ESLint, Next.js type generation, TypeScript and the production frontend Docker build passed. The full service-backed backend suite passed 70 tests. The added SMTP attachment regression passed separately. pytest reported the existing Starlette test-client deprecation warning.
- An isolated installation upgraded a populated PostgreSQL database from the previous head, and `alembic check` found no schema drift. Celery read a workspace CSV by file ID, filtered and deduplicated it, and returned a downloadable artifact. A real Poppler and Tesseract run on a synthetic image-only invoice produced reference `INV-42` and total `120.50 USD` through the optional isolated OCR service. Headless Chrome verified authenticated upload, the visible file ID and byte-for-byte download through the Files dialog.
- The rebuilt backend, frontend and optional OCR images had zero high or critical OS package findings with the local Trivy advisory snapshot. The optional OCR image adds third-party distribution review. Hosted CI, redistribution approval and target deployment verification remain open. Google token refresh was verified against fixtures rather than a live Google account.

## Release-candidate follow-up

### Security and distribution

The [backend image review](BACKEND_IMAGE_SECURITY.md) maps all 47 Debian package matches to 11 advisory IDs, documents runtime prerequisites and records the upstream fixes. A simulated Debian purge hit essential-package and base-library dependencies. The final backend uses the official Python 3.12 Alpine 3.25 runtime, with the locked production package installed in a separate build stage. SQLite is 3.54.1 and OpenSSL is 3.5.10 in the candidate. Trivy reported zero high or critical OS findings for the rebuilt amd64 backend without suppressions. The unchanged frontend, PostgreSQL, Redis and Caddy artifact scans also reported zero high or critical OS findings. The Python hash-locked and npm advisory checks passed independently.

The local amd64 backend image ID is `sha256:cf17974558e22b82105b784edebe6fb08a96314887fbca7d6e3e123f4ff1a414`. Generated CycloneDX inventories of the five exact images for distribution review. The inventories identify dependencies and are a starting point for shipping the verified attribution, notices and source-availability materials. Redis server 7.4.12 redistribution and the LGPL declarations on the Psycopg wheels require review of the selected delivery model. The [customer checklist and commercial proposal](RELEASE_ACCEPTANCE.md) keeps the reusable FlowPilot core under FlowPilot ownership and reserves contract approval.

### CI and regression

- Local `main` remains at `e505378` and matches the last fetched `origin/main`. The configured HTTPS remote points to `tote10/flowpilot`. A noninteractive read-only remote check failed for lack of credentials. The previously connected Actions lookup returned 404. GitHub documents that it may return 404 for an inaccessible private resource. The available evidence does not establish whether the repository is private, the installation lacks access, or the URL has changed. [GitHub REST troubleshooting](https://docs.github.com/en/rest/using-the-rest-api/troubleshooting-the-rest-api#404-not-found-for-an-existing-resource)
- Ran all frontend workflow shell steps in a clean Node 24 Linux container. `npm ci`, ESLint, Next.js route type generation, TypeScript, the default Turbopack build and `npm audit` passed. The frontend workflow has lint and type/build checks, with no standalone test script configured.
- Reproduced every backend workflow shell step with Python 3.12, uv 0.13.10 and isolated PostgreSQL and Redis. The first local pass found an integration fixture using the developer's dotenv cookie setting. Disabling dotenv for that fixture fixed the test configuration. On rerun the production-only Kombu transport import, Ruff checks, all 59 tests, offline migration SQL and hash-locked pip-audit passed. The suite emitted an existing Starlette test-client deprecation warning. A local reproduction does not execute the hosted checkout or setup actions.

### Latency investigation

Replayed the same two-tenant burst on the four-CPU host. Queue latency is database acceptance to worker claim. Worker latency is claim to completion. Completion includes the two intervals. Percentiles are calculated separately. The native profile used 96 runs and 16 clients, and the HTTP profile used 48 runs and 12 clients.

| Worker slots / Beat interval | Workload | Queue p95 | Worker p95 | Completion p95 |
| --- | --- | ---: | ---: | ---: |
| 2 / 5 s | Native | 8.474 s | 0.199 s | 8.609 s |
| 2 / 5 s | HTTP | 8.427 s | 0.351 s | 8.708 s |
| 2 / 2 s, trial | Native | 7.076 s | 0.213 s | 7.282 s |
| 2 / 2 s, trial | HTTP | 8.591 s | 0.399 s | 8.906 s |
| 4 / 5 s | Native | 7.037 s | 0.181 s | 7.148 s |
| 4 / 5 s | HTTP | 7.540 s | 0.579 s | 7.784 s |
| 4 / 5 s, final Alpine image | Native | 6.053 s | 0.230 s | 6.149 s |
| 4 / 5 s, final Alpine image | HTTP | 6.627 s | 0.928 s | 6.977 s |

The baseline Beat tick median was 5.000 s. The baseline dispatch task's p95 runtime was 54 ms across 27 logged tasks, including both database and broker operations. A separate 40-sample PostgreSQL queue-select and rollback probe measured 1.33 ms p95 while idle. This probe measures one query round trip. It does not capture SQL time for each loaded execution. A separate direct HTTP fixture probe measured 213.061 ms p95 with a configured 200 ms response delay. Two stored scheduled runs had a 0.708 s p95 from requested schedule time to queue acceptance. That sample confirms the timing path and is too small to characterize cron delays under load.

Dispatch cadence and finite worker capacity account for most of the observed waiting. Shortening the tick increased polling 2.5× and did not improve HTTP p95 in the trial, so the five-second cadence remains. Four slots improved the native and HTTP end-to-end p95 in the paired trial, even with longer HTTP worker time. Production Compose now exposes `FLOWPILOT_WORKER_CONCURRENCY` for installations that validate the extra resource and provider demand. The default remains two. Workspace limits, delivery leases, idempotency and execution semantics are unchanged.

The final four-slot Alpine runs completed in 9.025 s and 8.391 s wall time, respectively. The 48 HTTP runs produced exactly 48 downstream requests. The Alpine comparison changes both image and capacity relative to the original baseline, so the separate Debian four-slot trial is the capacity-only comparison.

### Operational verification

The Alpine candidate reached the current Alembic head with no drift and read login, membership and workflow history from the restored database. A fresh signed webhook completed and replay returned the same execution ID. This check reused the previous populated backup and restoration evidence. Compose rendered the intended four-slot setting and exposed only the PostgreSQL password to migration and Beat. The restored stack required authentication for metrics and produced structured application startup logs. During a controlled Beat outage, API health stayed ready and the authenticated dispatch gauge transitioned from 1 to 0, then returned to 1 after restart. Customer alert routing still requires verification in the target deployment.

### Gate classification

| Class | Remaining gate |
| --- | --- |
| Release-blocking | Obtain a green hosted Actions run on the reviewed revision. Confirm delivery rights for the exact artifacts, complete notices and source obligations, and approve the commercial agreement. |
| Deployment-specific | Validate the target DNS and TLS certificate, monitoring and alert delivery, real provider connectivity and authorized credentials, target capacity, retention, backup protection and recovery responsibilities. |
| Non-blocking | Existing Starlette test-client and ESLint dependency deprecation warnings. Benchmark variance and a small scheduler-lag sample limit capacity claims. |

The candidate is technically suitable for a controlled pilot once its distribution, hosted CI and applicable installation gates are approved. General production distribution remains on hold. The existing development volumes were kept outside the verification scope.

## December 10 rehearsal before the Alpine rebuild

The rehearsal resumed from `e505378` and the existing local product-completion changes. It used separate Compose projects, synthetic accounts and data, loopback proxy ports, and new named volumes. Development data and earlier rehearsal volumes were preserved. No commit, push, or external deployment was performed.

### Defects corrected

- A clean Node 24 container reproduced `TS2304: Cannot find name 'LayoutProps'` when CI ran `tsc` before Next.js generated its route types. The frontend job now runs `next typegen` before `tsc`. The clean container passed the corrected sequence, including `npm ci`, ESLint, TypeScript, the default Turbopack production build, and npm audit. The GitHub connector returned HTTP 404 for the hosted Actions lookup, so the hosted failure log and a hosted rerun remain unverified. The direct host Turbopack build also failed on an internal compiler port restriction. The same production build completed inside Docker.
- The first clean Compose rehearsal accepted a run but left it queued. Worker and Beat crashed on `ModuleNotFoundError: No module named 'packaging'` when importing Kombu's Redis transport. pytest had supplied that dependency in the dev environment. Declaring `celery[redis]` installed the required dependency in the locked production environment. The backend CI job now imports the transport with dev dependencies excluded. Package metadata reports BSD-3-Clause for Celery and Kombu, MIT for Redis, and Apache-2.0 or BSD-2-Clause for packaging.

### Passed checks

- **Builds and installation.** Both production application Dockerfiles built locally. The frontend image was `3353fdafe57c`. The backend built with the pinned upstream uv stage as `133ecf724514` once registry access recovered. The clean installation used backend image `3f8c4015bd9d`, built from the same source and lockfile using a cached uv 0.13.10 stage. PostgreSQL 17.12, Redis 7.4.12, Alembic, the API, worker, Beat, Next.js and Caddy 2.11.9 started on isolated networks. Alembic reached `20261209_limits`, and `alembic check` found no schema drift. The broker-backed integration suite also rehearsed upgrading from the MVP revision with existing data.
- **Regression and production security.** All 59 backend tests passed after the dependency fix. Ruff lint and format, offline migration SQL, and the production Redis transport import passed. npm reported zero vulnerabilities, and pip-audit found no known advisories in the corrected locked Python production dependencies. Trusted localhost TLS, HTTP redirect, browser rendering, secure session cookies, origin/CSRF enforcement, metrics bearer authentication, and workspace scoping of workflow and execution requests passed. Runtime inspection confirmed non-root API, worker and frontend processes with all capabilities dropped and `no-new-privileges`. PostgreSQL and Redis were on an internal network, and only Caddy published reachable ports in the rehearsal.
- **Outage recovery.** The worker was killed with SIGKILL. A submission accepted during the outage finished once the worker returned. Redis and PostgreSQL outages returned readiness 503 while API liveness stayed 200. Redis also rejected protected mutations with 503 while request protection was unavailable. Readiness recovered 0.356 s after Redis start returned and 0.378 s after PostgreSQL start returned. A new submission completed after each recovery without recreating the API. Thirty-two concurrent requests sharing one idempotency key returned a single execution ID.
- **Integrations.** The backend suite exercised real PostgreSQL and local HTTP, including an HTTP retry. A MySQL 8.4 container accepted a filtered SELECT using a dedicated SELECT-only account. Invalid credentials and an untrusted TLS certificate were rejected. The successful MySQL test used plaintext only on the private fixture network. Earlier rehearsal evidence below covers authenticated TLS SMTP and a local OpenAI-compatible endpoint. No authorized live Slack, Discord, Telegram, Google Sheets or AI provider credentials were available for this run.

### Load and scheduling

The test ran through Caddy, one API process, PostgreSQL, Redis, one two-slot Celery worker, and Beat on a four-CPU host. Two editor identities submitted jobs across two workspaces. Completion time measures database acceptance to terminal success. Throughput includes dispatch wait and terminal polling.

| Workload | Concurrency | Result | Wall time | Runs/s | HTTPS submission p95 | Acceptance to finish p95 |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| Four-node order routing | 16 | 96/96 succeeded | 13.985 s | 6.86 | 1.060 s | 10.592 s |
| HTTP order delivery with 200 ms downstream delay | 12 | 48/48 succeeded and exactly 48 requests arrived | 14.437 s | 3.32 | 0.395 s | 12.893 s |

The first single-account burst hit the configured 120 mutations per minute rate limit and returned HTTP 429. The measured profiles used separate authorized identities with the limiter enabled. The first scheduled fixture expected an order payload and failed when it received `scheduled_for`. A fixture using the scheduler's actual payload triggered and completed successfully through Beat and the worker. These measurements apply to the rehearsal host and workloads.

### Backup and persistence

The 74,789-byte custom-format PostgreSQL archive restored in a single transaction into fresh PostgreSQL and Redis volumes. Source and target matched at migration `20261209_limits` with nine workspaces, 12 workflows, 241 successful executions and one failed fixture execution. Recreating the source PostgreSQL container preserved those counts and the migration head. Login, membership, and execution history worked on the restored installation with Beat and the worker stopped. After starting both, a signed webhook succeeded using the restored encryption key and returned the same execution ID on a repeated delivery. That restore used the backend built with the pinned upstream uv stage.

### Image advisories and remaining release gates

Trivy scanned the five production images for high and critical OS package advisories with its December 10 advisory snapshot. The backend build now applies signed Debian updates, including the available fixes for glibc, OpenSSL, and zstd. The Redis and Caddy builds apply the signed Alpine updates through `deploy/alpine-service.Dockerfile`. PostgreSQL uses the refreshed upstream image. The final image set started against the restored volumes using backend `a259f93f3f17`, frontend `3353fdafe57c`, PostgreSQL `cc4e2396139b`, Redis `0ad2c62fdd91`, and Caddy `8f30287a107b`. Alembic found no drift, and a fresh signed webhook completed through the updated proxy, API, Redis and worker.

| Image | Initial high-severity package findings | High-severity findings after updates |
| --- | ---: | ---: |
| Backend | 56 | 47 across 11 advisory IDs |
| Frontend | 0 | 0 |
| PostgreSQL | 14 | 0 |
| Redis | 7 | 0 |
| Caddy | 7 | 0 |

The scans reported zero critical findings. The remaining backend advisories have no fixed version listed for these Debian packages in the scan data. The security gate remains open pending upstream fixes or a documented assessment and disposition of those findings.

- **Blocked by hosted access.** The corrected frontend CI sequence passed locally. Hosted Actions logs and a rerun require access to the repository and permission to publish the changes.
- **Blocked by deployment or provider access.** Public TLS issuance, production alert delivery, and live credentialed integrations remain unverified. Isolated TLS and the local or simulated integration results are recorded above.

**Release decision.** Keep this build as a release candidate. Production sign-off requires the remaining OS findings to be resolved or accepted through a documented review, a successful hosted Actions run, and verification of the supported production TLS and alert delivery paths.

## Earlier release rehearsal evidence

- Full backend suite passed **59 tests** against isolated PostgreSQL 17.12 and Redis 7.4.12, including the MVP migration, a running broker-backed worker and credential-rotation success and rollback. Ruff lint and format, offline Alembic SQL, clean schema drift check, frontend ESLint, TypeScript and the Next.js Webpack production build passed. The direct host Turbopack build could not bind its CSS compiler port in this environment. pytest emitted one Starlette test-client deprecation warning.
- The Chrome smoke journey passed through Caddy 2.11.9 with a trusted local CA. Caddy returned an HTTP 308 redirect, TLS-protected readiness and UI responses, and the configured browser security headers. Chrome verified login, invitations, workspace switching, viewer restrictions, role changes, workflow editing, persistence, execution history and receipt of an execution event stream. For this check Caddy used loopback upstreams running the local API and production Next.js build.
- Ran `pg_dump --format=custom` on the populated rehearsal and `pg_restore --single-transaction --exit-on-error` into a separate PostgreSQL container with a fresh Redis volume. The 58,575-byte archive restored three workspaces, three memberships, eight workflows, 105 executions and three stored credentials at `20261209_limits`. The first restore correctly rolled back when a connector grant referenced a missing role. Provisioning that role allowed the restore to complete. Restored login, workflow history, a signed webhook and a credential-backed run all passed. Two CLI rotation passes verified three credentials and one signed webhook under the replacement key.
- Killing an active prefork child after the local HTTP receiver accepted a request left one downstream effect after 12 duplicate broker deliveries and a repeated client submission. Another run completed on the remaining worker capacity. The abandoned claim was marked failed after 97.00 s. Redis and PostgreSQL outages yielded readiness 503 and liveness 200, then readiness recovered in 4.73 s and 2.91 s from stop initiation respectively. Accepted and new work finished after recovery without restarting the host application processes.
- Celery Beat triggered a scheduled run that completed through Redis and a worker. Twelve simultaneous event streams sent heartbeats and requested reconnect after 26.38 s. Every reconnect returned the terminal snapshot.
- Dependency advisory checks returned **zero npm vulnerabilities** and **no known vulnerabilities** in the locked Python production requirements. The local review and tests covered authentication and session handling, workspace authorization, scoped API keys, encryption, signed webhook replay, egress policy, integration input validation and security headers. The OS-package scan, third-party assessment and public TLS issuance remain pending.
- Live local integration evidence includes HTTP, read-only PostgreSQL, an OpenAI-compatible HTTP fixture, and authenticated implicit-TLS SMTP with both a workflow message and a delivered reset token. The order template routed a high-priority order and the invoice template produced a readable XLSX with the expected cells. Automated fixtures also covered CSV, PDF, Excel, and simulated provider responses.

| Workload | Result | HTTPS submission p95 | Database acceptance to finish p95 |
| --- | --- | ---: | ---: |
| 32 concurrent submissions of the same idempotency key | One execution and one downstream request | 0.367 s | — |
| 96 four-node order runs, 16 concurrent clients | 96/96 in 6.837 s, 14.04 runs/s including dispatch wait | 0.496 s | 4.871 s |
| 240 HTTP runs across three workspaces, 20 waves of 12, 200 ms downstream delay | 240/240 in 78.56 s, 3.06 runs/s, one downstream request per run | 0.377 s | 5.208 s |

Load used one API process, two Celery prefork workers with two slots each, one Beat, real container-backed PostgreSQL and Redis, and an HTTPS loopback client on a four-CPU host. The results describe these profiles and do not establish production capacity or an SLA.

## Earlier evidence

- The verified MVP baseline had 22 backend tests. The current pre-change run independently passed its three PostgreSQL/Redis integration tests, frontend ESLint, and TypeScript. The initial sandbox-only unit runner stalled. Service-authorized regression runs later included all inherited unit tests.
- The PostgreSQL integration suite upgrades from the MVP schema, preserves seeded legacy workflow ownership, checks Alembic schema drift, starts a real Redis-backed worker, and verifies outbound HTTP retries and concurrent claims.
- Chrome against isolated services exercised bootstrap, login/logout, workspace switching, invite acceptance, viewer restrictions, role changes, and workflow creation, editing, reload, successful execution and deletion.
- npm identified two transitive advisories. The compatible lockfile update cleared both. pip-audit reported no known vulnerabilities in the locked backend set.
- Final acceptance run on the current checkout passed **57 backend tests**, Ruff lint and format checks, offline Alembic SQL generation, frontend ESLint and TypeScript, and the Next.js production build. Chrome passed the authenticated workspace and workflow journey again after the advanced builder controls were added.
- The engine-only performance smoke ran 250 serial 50-node transform workflows at 4.85 ms p95 in this environment. It excludes database, broker, network, and multi-worker load.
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

`GET /executions/{id}/events` uses the same workspace header and authorization as the detail endpoint. It emits `execution` SSE events containing the current execution JSON, heartbeats, and a `reconnect` event after a bounded connection window. Reconnect to receive a fresh snapshot. A terminal snapshot ends the stream. Authorization is checked before streaming and on later refreshes. The execution detail view subscribes using a streaming fetch with the workspace header and keeps a five-second polling fallback for active runs.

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
| `google_sheets.read`, `google_sheets.append` | Spreadsheet ID and range, plus rows for append. Use a current scoped OAuth token as `google_sheets_oauth`. Refresh is available with compatible OAuth credentials and covered by fixtures. Live Google verification remains open |
| `ai.complete` | Model, prompt, and maximum token budget. `openai_compatible` contains JSON origin, optional path and optional API key. Keyed requests require HTTPS. Local compatible providers can run without a paid service |

The provider adapters use the official protocol references for [Slack](https://docs.slack.dev/messaging/sending-messages-using-incoming-webhooks/), [Discord](https://docs.discord.com/developers/resources/webhook#execute-webhook), and [Telegram](https://core.telegram.org/bots/api#sendmessage). The PDF and MySQL dependencies are pinned in the lockfile. Their distribution notices are available from [pypdf](https://github.com/py-pdf/pypdf/blob/main/LICENSE), [ReportLab](https://pypi.org/project/reportlab/), and [PyMySQL](https://github.com/PyMySQL/PyMySQL/blob/main/LICENSE).

### Business workflows

See [business workflows and files](PRODUCT_FUNCTIONALITY.md#template-catalog) for the expanded template catalog and local test instructions. The two original templates are retained.

Import either JSON definition as the body of `POST /api/v1/workflows`. Supply the authenticated session and workspace headers, then run it via the resulting workflow ID.

- [Route incoming orders](../examples/templates/order-priority.json) takes `{"order_id":"SO-42","priority":"high"}` and produces a queue assignment. The standard path handles other priorities.
- [Export an invoice register](../examples/templates/invoice-register.json) takes `{"invoices":[{"reference":"INV-42","customer":"Acme","total":125.10}]}` and returns an XLSX file as base64 in the register step. Decode the content and save it as an `.xlsx` file.
