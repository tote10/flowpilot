# FlowPilot first-customer pilot: CSV cleanup workflow

**Status:** limited pilot offer; not a production-readiness or SLA claim.

## The problem

Small teams repeatedly receive CSV exports that need the same cleanup before they can be used in reports or imported into another system.

## What the pilot demonstrates

Using the existing FlowPilot Data Studio workflow, a customer can:

1. Upload a CSV or one XLSX workbook and choose a worksheet.
2. Inspect automatically detected columns and preview records.
3. Filter records using agreed column and value rules.
4. Trim or normalize text fields.
5. Remove duplicate records using a chosen key.
6. Select and order the output columns.
7. Preview, save and run the reusable workflow.
8. Export and download the result as CSV.

The workflow uses FlowPilot's local parser and worker; this cleanup path does not require an external provider. A saved workflow can be reopened and run with another compatible workspace file.

## Initial paid-pilot scope

**Proposed introductory price: US$35 for one narrowly scoped workflow**, after reviewing a representative, non-sensitive sample and agreeing the exact acceptance criteria.

Included:

- One customer-provided CSV format or one worksheet from an XLSX workbook.
- One configured sequence of supported cleanup steps.
- One expected-output example and a basic validation checklist.
- A short handover note explaining how to run the saved workflow again.

Not included:

- Multi-file consolidation or workbook consolidation.
- Scanned-PDF OCR, accounting integrations or live third-party credentials.
- Hosting, cloud subscriptions, paid APIs or infrastructure.
- Guaranteed delivery dates, uptime, support response times or an SLA.
- Transfer of FlowPilot core source code or exclusive ownership.

## Repeatable synthetic example

Use [first-customer-cleanup.csv](../examples/samples/first-customer-cleanup.csv). It has eight records, whitespace and case differences, two duplicate email keys, one inactive record, one empty email, an empty optional note, punctuation in headings and a Unicode name. Apply these steps in order:

- Trim and lowercase `Customer Email`.
- Trim `Full name (preferred)`.
- Trim and lowercase `Status`.
- Keep `Status` equal to `active`.
- Keep `Customer Email` not equal to an empty string.
- Remove duplicates by `Customer Email`.
- Select `Customer Email` and `Full name (preferred)` in that order.

The expected output is [first-customer-cleanup.expected.csv](../examples/samples/first-customer-cleanup.expected.csv): eight input records and four output records, with the first row for each normalized email kept. Save the workflow as **First-customer CSV cleanup**. The same cleanup is covered against CSV and a selected XLSX worksheet in the backend regression.

## Acceptance checks

Before accepting a customer pilot, agree on a synthetic or redacted sample and expected output. Verify:

- output row count;
- selected column names and order;
- filter behavior;
- trimming and normalization behavior;
- deduplication key and which record is retained;
- exported file opens and matches the expected result;
- the saved workflow can run again with a compatible file.

## Verified product boundaries

- Data Studio supports CSV, XLSX and flat JSON input. This service scope accepts one CSV or one selected worksheet from one XLSX workbook and returns one CSV. JSON and multi-file processing are outside the initial offer.
- The default upload limit is 10 MiB per file. Generated output defaults to 64 MiB. A worker run has a 180-second ceiling; each processed record defaults to a 1 MiB limit; and file-backed Studio supports 256 columns by default and 24 processing steps. Scratch, column, record and export limits are installation-configurable. Confirm the installation's configured limits before accepting a file. The legacy in-memory `csv.read` connector uses explicit windows of up to 1,000 records; the clean-customer template uses full-file Studio processing.
- CSV supports comma, semicolon, tab and pipe delimiters. An explicit delimiter overrides detection. Automatic encoding accepts valid UTF-8 and BOM-marked UTF-16/32; select CP1252 explicitly for Windows-1252 files. Malformed UTF-8 and decoded NUL characters fail instead of being silently reinterpreted.
- A zero-byte upload is rejected. A header-only CSV is accepted and can export its header with zero records. Blank CSV lines are ignored, short records are padded with missing values, and records with extra fields fail with the data-record number. Malformed quoting and duplicate headings fail with a clear error; no partial export is published.
- Missing values remain empty unless an explicit operation handles them. The quality panel counts empty cells and flags leading or trailing whitespace; trim a key before blank filtering or deduplication. Blank cells in CSV and XLSX are treated alike by equality and inequality filters.
- Dedupe treats selected columns as a composite key and compares exact types and values after preceding operations. It can keep the first or last duplicate with a fully populated key. Rows with `None`, empty strings, or whitespace-only values in any key column are preserved because their identity is ambiguous. Normalize whitespace and case before deduplication when those differences should count as the same populated key. `Require values` reports an error for a missing value; it does not silently discard that record.
- Preview processes up to 500 records from each input range and displays at most ten processed results. Its output count describes only the sample and can differ from full execution, especially for joins, deduplication, sorting, and summaries. **Run and export** processes the configured range; validate the final downloaded file against agreed business rules.
- Confirm retention and deletion timing before customer upload. The local default file-retention period is seven days and is configurable by the installation owner.

## Data handling and ownership

Customer data must not be sent until a suitable deployment, access controls, retention and data-handling arrangements have been agreed. Ask the client to remove fields that are not needed for the result. Use a dedicated workspace, restrict access, and never use customer rows in public examples, screenshots or synthetic regression fixtures.

FlowPilot retains ownership of its reusable core, orchestration engine, connectors and general improvements. The customer retains its source data and agreed business outputs. Any customer-specific extension and its rights must be described separately in a written statement of work.

This is a proposed service scope, not a signed agreement. A nonexclusive, nontransferable right to use a specified self-hosted release may be offered only under a separately signed license and order form. Review the [release distribution obligations](RELEASE_ACCEPTANCE.md#distribution-review) before distributing application binaries or a self-hosted bundle.

## Local demonstration

Follow the [backend setup](../backend/README.md) and [frontend setup](../frontend/README.md). Then use **Templates → Clean a customer CSV** for the original short demo, or open **Data Studio** and follow the synthetic example above. The browser rehearsal is `frontend/tests/product-browser.mjs`; set `FLOWPILOT_STUDIO_ONLY=1`, `FLOWPILOT_TEST_ORIGIN`, `FLOWPILOT_API_ORIGIN`, and `FLOWPILOT_TEST_ACCOUNT` for an isolated loopback installation. It compares the complete downloaded CSV with the expected fixture and verifies the saved workflow can be run again.

## Next step

A prospective customer can share a redacted sample schema and describe the repeated cleanup rules. No credentials, personal data or confidential records are needed for initial qualification.
