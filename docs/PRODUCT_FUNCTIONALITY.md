# Business workflows and files

Start with the [demonstration workflows](../examples/DEMO.md) for current guided setup and expected outputs.

See the [Data Studio guide](DATA_STUDIO.md) for complete dataset processing, sampling, and current file limits.

## Initial file and connector milestone

| Area | Existing functionality retained | Added in this milestone | Remaining limits |
| --- | --- | --- | --- |
| Files | Bounded base64 CSV, XLSX and PDF connectors with typed outputs | Workspace upload, inventory, authenticated download, deletion, expiration and file IDs. Writers can save outputs without including the artifact bytes in execution results | Binary streaming and chunked PostgreSQL storage with configurable quotas |
| Documents | PDF text extraction and plain-text generation | PDF page selection, optional text requirement, page numbering and optional isolated OCR with English language data. Explicit invoice number and total parsing | Arbitrary invoice layouts, complex script shaping, full PDF editing and visual extraction remain limited. OCR output requires review before financial use |
| Tables | CSV and XLSX read/write with formula neutralization on export | Named XLSX sheets, header-aware append, exact filtering, projection, trimming, required values, typed conversions, and first-row deduplication | Append requires matching headers. No key joins, formula calculation or large-workbook mode |
| Engine | Full-string typed references, bounded data-only iteration, DAG branching, versioned subworkflows, execution limits and retry policy | Numeric comparison operators and table operations through the existing connector interface | No arbitrary code, embedded string expressions or per-item side effects in iteration |
| Providers | HTTP, SMTP, Slack, Discord, Telegram, PostgreSQL, MySQL, Google Sheets and an OpenAI-compatible connector | Google refresh-token exchange, SMTP attachments, bounded email extraction, and HTTP status probes | Live Google credentials, mailbox delivery wiring, provider-specific validation and end-to-end alert routing remain installation checks |
| Frontend | Workflow editor, manual execution, history, authentication and workspace switching | Workspace **Files** dialog and numeric comparison choices | Template import and credential handling use the existing API and JSON editor. A dedicated template library and richer editing are subsequent UI work |

## Files and connectors

Open **Files** from the workspace sidebar. Editors and higher roles can upload or delete CSV, XLSX, PDF, and EML files. Viewers can list and download. Select the displayed ID for workflow inputs. API clients use `POST /api/v1/files` with `{"filename":"report.csv","content":"<base64>"}`, `GET /api/v1/files` for metadata, and `GET` or `DELETE /api/v1/files/{id}`. Supply `X-Workspace-Id`. Cookie-authenticated mutations need the existing CSRF header. API keys need explicit `files:read` or `files:write` scopes in addition to the required workspace role.

Browser uploads use the binary endpoint, which defaults to 10 MiB per file and a 128 MiB workspace quota. The legacy JSON route accepts files up to 128 KiB. New files expire after seven days by default. PostgreSQL backups include stored artifacts, while extracted content in executions follows execution retention. See [backend completion](BACKEND_COMPLETION.md) for limits, API contracts and deployment considerations.

| Connector | Workflow parameters and result |
| --- | --- |
| `csv.read`, `excel.read`, `pdf.extract`, `email.extract` | Provide either `file_id` or legacy base64 `content`. XLSX accepts an optional `sheet`. PDF accepts unique 1-based `pages` and optional `require_text`. |
| `csv.write`, `excel.write`, `pdf.generate` | Provide optional `filename` ending in the matching extension to save an artifact. The result has `file_id`, `filename`, `size` and `media_type`. Default output still returns inline base64. CSV and XLSX also accept separate `headers`. PDF generation accepts `page_numbers`. |
| `table.clean` | Provide `rows` with a unique header row. Optional `append` contains up to eight tables with identical headers. The combined input is limited to 1,000 rows including the header, with at most 256 columns. Trimming and filters precede required-value checks and type conversion. `deduplicate_by` retains the first matching row in input order. `columns` projects or reorders output. Conversion types are `text`, `integer`, `number` and `boolean`. |
| `pdf.ocr` | Provide `file_id` or `content` and up to three unique page numbers from 1 to 20. The default is page 1. It returns `pages` in the requested order. Enable the optional OCR profile below. |
| `invoice.read` | Pass extracted `pages`. Supported labels include `Invoice Number: INV-42` and `Total: 120.50 USD`. It returns `reference`, `amount` as a decimal string, and `currency`. Missing or conflicting matches fail the node. |
| `email.extract` | Pass an EML file. Returns sender and subject display text, bounded plain body text, stored PDF/XLSX/CSV attachments and the number skipped. MIME limits are 32 parts, eight nested levels and eight supported attachments. Sender text is untrusted. |
| `smtp.send` | Add up to three `attachments` containing `file_id` and `filename`. Total attachment bytes are limited to 128 KiB. The installed TLS relay and workspace SMTP credentials remain required. |
| `http.check` | Supply an allowlisted `url`. The connector returns the response status and whether it is 2xx. It does not follow redirects or retain a response body. DNS, connection and policy errors fail the run and appear in execution history. |

Google Sheets accepts the existing access-token string or JSON under the same encrypted `google_sheets_oauth` credential kind. For refresh, supply `client_id`, `client_secret`, and `refresh_token`. Allow both `https://oauth2.googleapis.com` and `https://sheets.googleapis.com` for refresh-backed runs. Each invocation exchanges the refresh credential for a temporary access token through the pinned HTTP transport and uses that token only for the Sheets call. The OAuth consent flow and reconnect UX are outside this connector. [Google OAuth refresh protocol](https://developers.google.com/identity/protocols/oauth2/web-server#offline)

For inbound automation, an operator-owned mail gateway can forward a bounded raw message as `{"content":"<base64 EML>"}` to an existing signed workflow webhook. Configure the first integration node as `email.extract` with `{"content":"{{input.content}}"}`. Use a stable provider delivery ID for deduplication. The gateway must authenticate upstream and enforce its own sender and message admission policy. FlowPilot does not listen for incoming SMTP or poll an IMAP mailbox.

## Try the new flows

1. Back up the database before upgrading, then follow the [upgrade runbook](OPERATIONS.md#upgrade-and-roll-back). The migration head is `20261211_file_chunks`. Restart API, Beat and worker from the same revision.
2. In an authenticated workspace, upload a file named `customers.csv` using **Files**. Use the sample below and copy the file ID.

   ```csv
   email,name,status
   a@example.test, Alice ,active
   a@example.test,Alice,active
   b@example.test,Bob,inactive
   ```

3. Create the template using the authenticated API. The example assumes `BASE` is the HTTPS origin without a trailing slash, `WORKSPACE_ID` is the target workspace ID, and `COOKIE_JAR` holds an existing FlowPilot session from `POST /api/v1/auth/login`.

   ```sh
   curl --fail-with-body --cookie "$COOKIE_JAR" \
     -H "X-Workspace-Id: $WORKSPACE_ID" -H 'X-FlowPilot-CSRF: 1' \
     -H 'Content-Type: application/json' \
     --data-binary @examples/templates/clean-csv.json "$BASE/api/v1/workflows"
   ```

4. Refresh the workflow list, open **Clean active customer CSV**, and use **Run** with `{"file_id":"<uploaded UUID>"}`. When it succeeds, open **Files** and download `clean-customers.csv`. Expect the columns `email,name` and a single row `a@example.test,Alice`.
5. For a scanned invoice, enable the optional OCR service and use [process-scanned-invoice.json](../examples/templates/process-scanned-invoice.json) instead. Upload a PDF with an image of the two invoice lines described above. Run it with the uploaded file ID and verify the extracted fields against the document.

### Enable local OCR

Add `http://ocr:8090` to both existing HTTP origin lists and set `OCR_ENDPOINT=http://ocr:8090/ocr`. For a fresh installation dedicated to testing:

```sh
export OCR_ENDPOINT=http://ocr:8090/ocr
export HTTP_ALLOWED_ORIGINS='["http://ocr:8090"]'
export HTTP_PRIVATE_ORIGINS='["http://ocr:8090"]'
docker compose -f compose.production.yaml --profile ocr up -d --build --wait
```

Only the worker and OCR service join the internal documents network. The OCR service publishes no ports and mounts no application secrets. It processes one request at a time under a 20-second rendering and recognition budget, a 1,600-pixel longest image side, and container CPU, memory and temporary storage limits. The optional image includes Poppler and Tesseract with English language data. Include this image in the advisory, notice and source-obligation review if it is part of a customer distribution. [Alpine Tesseract English package](https://pkgs.alpinelinux.org/package/v3.24/community/x86_64/tesseract-ocr-data-eng)

## Template catalog

Template definitions leave schedules disabled. Replace placeholder credential IDs, endpoints, and recipient addresses before saving external-action templates. Test with authorized sandbox or local fixture data first.

| Template | Input and setup |
| --- | --- |
| [Process invoice](../examples/templates/process-invoice.json) and [scanned invoice](../examples/templates/process-scanned-invoice.json) | Uploaded PDF ID. Use the OCR version with the optional service enabled. The parser expects labeled invoice number and total. |
| [Clean CSV](../examples/templates/clean-csv.json) | One uploaded CSV. The guided setup detects columns and configures trimming, the matching key, an optional status/value filter, duplicate retention and output column order. Its sample defaults keep active customers, require and deduplicate by email while retaining the first row, and export `email,name`. File-backed processing supports complete uploads within the configured installation limits. |
| [Clean Excel](../examples/templates/clean-excel.json) | `file_id` and `second_file_id` with matching headers and an `order_id` column. |
| [Extract document](../examples/templates/extract-document.json) and [extract email](../examples/templates/extract-email.json) | PDF or EML file ID respectively. |
| [Daily business report](../examples/templates/daily-business-report.json) | Read-only PostgreSQL connector for `daily_orders(order_id,total)`, approved SMTP credentials and recipients. Test manually before adding a daily cron schedule and timezone. |
| [Customer sync](../examples/templates/customer-sync.json) | Input `external_id`, `name`, and `email`. Replace the placeholder with an approved endpoint that supports idempotent upserts. |
| [Email notification](../examples/templates/email-notification.json) | Input `message`, approved workspace SMTP credential and recipient. |
| [Database to spreadsheet](../examples/templates/database-to-spreadsheet.json) | Read-only PostgreSQL and Sheets credentials, target spreadsheet ID and range. Sheets append can add duplicate rows if rerun. |
| [API monitoring](../examples/templates/api-monitor.json) | Replace target URL and SMTP credential and addresses. HTTP non-2xx statuses take the email branch. Use execution-failure monitoring for transport errors. |
