# Backend completion

The backend exposes the workflows, execution history, schedules, files, connector schemas and template setup data needed to build the core FlowPilot frontend. See the [release acceptance checklist](RELEASE_ACCEPTANCE.md) for the separate customer release decision.

## Files and document processing

The original path encoded files as base64 inside JSON. Base64 enlarged the request, the JSON guard buffered it, and storing content in workflow input or output also counted against execution payload limits. That path retains its 128 KiB decoded file limit for compatibility. Use binary upload and pass a file UUID to workflow nodes.

| Control | Default and behavior |
| --- | --- |
| `FILE_MAX_BYTES` | 10 MiB, configurable up to 32 MiB. Individual parsers have their own lower or independent limits. |
| `FILE_WORKSPACE_BYTES` | 128 MiB combined stored file quota, with the existing 128-file count limit. |
| `FILE_UPLOAD_CONCURRENCY` | Four uploads per API process. The upload body has a 60-second deadline. |
| `FILE_RETENTION_DAYS` | Seven days for new uploads and generated files. Existing expiration timestamps stay in force. |
| `STUDIO_MAX_COLUMNS` | 256 columns by default, configurable from 51 through 2,048 for file-backed Studio processing. |
| `STUDIO_SCRATCH_BYTES` | 256 MiB per scratch database by default, configurable from 16 MiB through 1 GiB. |
| `STUDIO_EXPORT_BYTES` | 64 MiB per generated export by default, configurable from 1 through 512 MiB. |
| `STUDIO_RECORD_BYTES` | 1 MiB per processed record by default, configurable from 64 KiB through 16 MiB. |
| Database | New binary files use 256 KiB PostgreSQL rows and are committed atomically. The workspace lock serializes quota updates. Downloads read in chunks and hold a shared file lock while the response is open. Workers copy to a seekable spool for parsers. |
| Storage operations | Uploads exceeding the in-memory spool threshold use temporary disk. Provision temporary storage and PostgreSQL headroom for concurrent uploads, backups and transaction logs. The dispatcher expires files, and workspace database backups include file data. Monitor database growth and backup duration. |
| Validation | The extension allowlist is CSV, XLSX, PDF and EML. Binary uploads check PDF and XLSX signatures. Parsers enforce format checks and reject malformed input. Downloads use attachment disposition and disable caching. File IDs always resolve within the current workspace. |

`csv.read` and XLSX readers accept `offset`, `limit` and header handling; each in-memory read is bounded to at most 1,000 data records and 256 columns. Use explicit windows when a workflow needs those in-memory tables. For a full CSV, use the file-backed `studio.export` connector: it processes records incrementally and writes to bounded scratch storage, with no fixed row count. Its total capacity depends on the installation upload limit (10 MiB by default), configured per-record, scratch, export and execution-time budgets. Node results retain the 240 KiB reader result ceiling and a 24 MiB expanded XLSX limit. PDF extraction supports page selection and a 100-page source limit. Unicode text generation uses DejaVu Sans in the production image. Glyph availability depends on the configured font. Complex script shaping and full PDF editing remain outside this implementation.

OCR runs in the optional isolated Poppler and Tesseract container. The production image ships English recognition data. Previously saved English OCR settings remain compatible. Remove the former language parameter from saved OCR steps configured for other languages. OCR accepts PDFs up to 10 MiB and three selected pages from the first 20. Use the source document to review financial fields. Invoice extraction requires a labeled invoice reference and total, detects conflicting values, and reports missing text or fields at the failing node. Locale-specific numeric conventions and arbitrary invoice layouts still need validation or manual handling. SMTP/EML path limits remain 128 KiB for the existing email use cases. [Tesseract language data](https://tesseract-ocr.github.io/tessdoc/Data-Files)

The expression resolver continues to support workflow input and prior-node references. `table.clean` supports filtering, deduplication, column selection and stable multi-column sorting with nulls last. `table.group` supports count, sum, average, min and max with numeric validation. The workflow deadline defaults to 60 seconds and can be set up to 180 seconds in a workflow version. Use execution details for the failing node and its error. Existing directed-acyclic-graph validation, branching, bounded iteration and subworkflow rules still apply.

## API inventory

Paths are relative to `/api/v1`. The running API publishes `/openapi.json` with request and response schemas. Session-authenticated browser mutations require `X-FlowPilot-CSRF: 1` and the configured origin. Workspace workflow, execution and file routes select the tenant with `X-Workspace-Id`. Scoped bearer API keys also require the corresponding workspace role. Workspace administration uses the workspace ID in the path.

| Method and path | Authorization and use |
| --- | --- |
| GET `/health/live`, `/health/ready` | No session. Readiness checks dependencies. |
| GET `/operations/metrics` | Configured metrics bearer token. Prometheus exposition. |
| POST `/auth/bootstrap`, `/auth/login` | Browser mutation headers. Bootstrap additionally requires its configured token. |
| GET `/auth/me`, POST `/auth/logout` | Session account and session termination. |
| POST `/auth/password-reset/request`, `/auth/password-reset/confirm`, `/auth/invitations/accept` | Browser mutation headers. Token verification for reset confirmation and invitation acceptance. |
| GET/POST `/workspaces`, GET `/workspaces/{id}/stats` | Session. Stats require membership and return workflow, schedule, active file and execution counts plus stored bytes. |
| GET `/workspaces/{id}/members` | Workspace member session. |
| GET `/workspaces/{id}/audit` | Administrator session. Accepts `limit` and `offset`. |
| PATCH/DELETE `/workspaces/{id}/members/{user_id}`, POST `/workspaces/{id}/invitations`, DELETE `/workspaces/{id}/invitations/{invitation_id}` | Workspace administration. Owner rules govern administrator grants and removals. |
| GET/POST `/workspaces/{id}/api-keys`, DELETE `/workspaces/{id}/api-keys/{key_id}` | Workspace administrator session. An issued key is shown once. |
| GET/POST `/workspaces/{id}/credentials`, DELETE `/workspaces/{id}/credentials/{credential_id}` | Workspace administrator session. List exposes ID, name, kind and timestamp. Optional `limit`, `offset`, `kind`. |
| GET `/connectors`, `/templates`, `/templates/{id}`, `/templates/{id}/samples/{filename}` | Session. Connector configuration and output schemas, template specifications, importable workflow and declared samples. |
| GET `/workflows`, `/workflows/summaries`, `/workflows/{id}`, `/workflows/{id}/versions` | Viewer and `workflows:read` for keys. Summaries accept `q`, `state`, `sort`, `limit` and `offset`, and include the latest execution ID and status. |
| POST `/workflows`, PUT/DELETE `/workflows/{id}`, PUT `/workflows/{id}/draft`, POST `/workflows/{id}/publish` | Editor and `workflows:write` for keys. Edit a draft and publish to update or clear a schedule. Draft saves and publication accept optional `expected_version` to reject stale changes with HTTP 409. |
| GET `/schedules` | Viewer and `workflows:read` for keys. Shows the active published interval or cron and timezone, paginated. |
| POST `/workflows/{id}/run`, POST `/executions/{id}/cancel`, POST `/executions/{id}/replay` | Editor and `workflows:run` for keys. Run and replay support idempotency. |
| GET `/executions`, `/workflows/{id}/executions`, `/executions/{id}`, `/executions/{id}/events` | Viewer and `workflows:read` for keys. The general summary accepts `workflow_id`, `status`, `trigger`, `limit`, `offset`. Use execution detail or events for steps. |
| POST/DELETE `/workflows/{id}/webhook`, POST `/webhooks/{id}` | Editor and `workflows:write` for keys for setup and removal. The receiver uses the workflow webhook authentication contract, including signed deliveries where configured. |
| GET `/files`, `/files/limits`, `/files/{id}/metadata`, `/files/{id}` | Viewer and `files:read` for keys. List supports optional `limit`, `offset`. The final route streams the attachment. |
| POST `/files`, POST `/files/raw?filename=...`, DELETE `/files/{id}` | Editor and `files:write` for keys. Binary upload takes `application/octet-stream`. |

Dashboard collections return `items`, `limit`, `offset` and `has_more`, with a default page of 25 and a maximum of 100. Optional pagination on files and credentials preserves the existing array shape. File lists allow up to 128 entries and credential pages allow up to 100. Validation failures return HTTP 422 with `detail` entries containing `loc`, `msg` and `type`. Domain errors retain the existing string `detail`. Frontend error handling should support both forms, plus execution-step errors and HTTP 413, 415 and 429.

## Test a workflow

Use a scratch workspace and a signed-in browser session. In **Files**, upload [customers.csv](../examples/samples/customers.csv). Retrieve `/api/v1/templates/clean-csv` and import its `workflow` object, or import the [workflow JSON](../examples/templates/clean-csv.json). Run with `{"file_id":"<uploaded UUID>"}`. Download `clean-customers.csv` and expect the header `email,name` and the row `ada@example.test,Ada`. [The catalog](../examples/template-catalog.json) lists required file inputs, credentials, integrations, configuration and expected outputs for all 13 templates.

With an existing session cookie jar, the equivalent upload is

```sh
curl --fail-with-body --cookie "$COOKIE_JAR" \
  -H "Origin: $BASE" -H "X-Workspace-Id: $WORKSPACE_ID" \
  -H 'X-FlowPilot-CSRF: 1' -H 'Content-Type: application/octet-stream' \
  --data-binary @examples/samples/customers.csv \
  "$BASE/api/v1/files/raw?filename=customers.csv"
```

## Frontend implementation requirements

- Use the paginated workflow, schedule and execution summaries to populate lists. Fetch full definitions and steps only for detail views. Keep tenant selection attached to requests.
- Render connector fields from schema and resolve compatible credentials by kind. Workspace administrators manage secrets. Guide editors to an administrator when configuration requires a new credential.
- Build template setup from the catalog. Show samples and expected results, bind uploaded IDs, collect parameters, and let users confirm provider targets before importing or running.
- Use the binary upload path, display limits and retention, and show file progress, quota errors, parsed row limits and actionable node errors. Link file output IDs to authenticated downloads.
- Build schedule editing around draft and publish, with an explicit indication of the published schedule. Offer run, cancellation and replay based on authorization and status.

## Verification and release disposition

| Check | Result |
| --- | --- |
| Backend regression | 88 passed using the isolated PostgreSQL and Redis services. This includes a 10 MiB upload, malformed and unsupported inputs, quotas, tenant boundaries, retention, table transformations and all 13 templates through their final steps. Provider fixtures cover deterministic responses and failures. One existing Starlette TestClient deprecation warning remains. |
| Static and production builds | Ruff lint and format checks passed. Frontend ESLint, Next route type generation, TypeScript and the Docker production build passed. The rebuilt backend, frontend and OCR images started successfully. |
| Migration and backup | Offline Alembic SQL generation passed. The populated rehearsal database reached `20261211_file_chunks`, and `alembic check` found no schema drift. A PostgreSQL custom-format backup restored to a separate rehearsal database and reproduced the exact SHA-256 of the chunked 10 MiB file. |
| Live end to end | Isolated HTTPS through Caddy round-tripped 10 MiB with matching SHA-256, listed catalog samples and returned workspace statistics. Celery produced the expected cleaned CSV, extracted a scanned invoice with the private Tesseract service using English language data, and generated and re-extracted accented PDF text using the production font. |
| Concurrent ingestion | Four concurrent uploads of 7,680,000 bytes each completed and workspace statistics matched the byte and file totals. Client timings ranged from 0.58 to 1.09 seconds on the rehearsal host. This small check provides concurrency evidence only. |
| Worker recovery | A file workflow queued with the rehearsal worker offline. Restarting the worker completed the queued execution and wrote one output artifact. Regression coverage also checks stale lease recovery. |
| OS advisory scan | Zero high or critical OS findings on the three rebuilt images using the locally cached Trivy database updated December 10, 2026. This excludes application dependencies and does not replace current distributor scans. |

- **Release-blocking for general distribution.** Obtain hosted CI evidence for the reviewed revision, generate and review advisories and notices for the exact distribution artifacts, and approve commercial terms. Include the DejaVu font and optional OCR engine and language packs in the distribution review. The [release acceptance checklist](RELEASE_ACCEPTANCE.md) retains the customer release criteria.
- **Deployment-specific.** Verify target TLS, secrets, database and temporary storage sizing, alert routing, backup cadence, provider credentials and origin allowlists. Live Google Sheets and other external providers remain unverified in this phase. Test target-language OCR and document layouts against approved samples before relying on extracted fields.
- **Product limitations.** Use bounded windows for large row sets. Large workflows still have finite JSON budgets, and email messages and attachments retain their tighter limits. Offset pagination may shift if rows are inserted or updated between requests. The current frontend exposes binary uploads and compatible timeouts. The remaining frontend work is presentation and interaction using the API contracts above.

The backend is ready to support development of the complete frontend for the capabilities described here. General production distribution still depends on the outstanding release and environment checks.
