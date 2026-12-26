# FlowPilot first-customer pilot: CSV cleanup workflow

**Status:** limited pilot offer; not a production-readiness or SLA claim.

## The problem

Small teams repeatedly receive CSV exports that need the same cleanup before they can be used in reports or imported into another system.

## What the pilot demonstrates

Using the existing FlowPilot Data Studio workflow, a customer can:

1. Upload a CSV file.
2. Inspect automatically detected columns.
3. Filter records using a selected column and value.
4. Trim text fields.
5. Deduplicate records using a chosen key.
6. Select the output columns.
7. Preview, save and run the workflow.
8. Export the result as CSV.

The repository's synthetic demo uses three input records and produces one validated output record. Follow [the demo walkthrough](../examples/DEMO.md#data-studio).

## Initial paid-pilot scope

**Proposed introductory price: US$35 for one narrowly scoped workflow**, subject to reviewing a representative, non-sensitive sample and agreeing the exact acceptance criteria before work starts.

Included:
- One customer-provided CSV format.
- One configured sequence of supported cleanup steps.
- One expected-output example and a basic validation checklist.
- A short handover note explaining how to run the workflow.

Not included:
- Multi-file Excel workbook consolidation unless separately verified and scoped.
- Scanned-PDF OCR, accounting integrations or live third-party credentials.
- Hosting, cloud subscriptions, paid APIs or infrastructure.
- Guaranteed delivery dates, uptime, support response times or an SLA.
- Transfer of FlowPilot core source code or exclusive ownership.

## Acceptance checks

Before accepting a pilot, agree on a synthetic or redacted sample and expected output. Verify:
- output row count;
- selected column names and order;
- filter behavior;
- trimming behavior;
- deduplication key and retained-record rule;
- exported file opens and matches the expected result.

Customer data must not be sent until a suitable deployment, access controls, retention and data-handling arrangements have been agreed.

## Commercial and IP boundary

This is a proposed service scope, not a signed agreement. FlowPilot's reusable core, orchestration engine, connectors and general improvements remain the developer's intellectual property. The customer retains its source data and agreed business outputs. Any customer-specific extension and its rights must be described separately in a written statement of work.

A nonexclusive, nontransferable right to use a specified self-hosted release may be offered only under a separately signed license and order form. Third-party license obligations and the distribution review in [release acceptance](RELEASE_ACCEPTANCE.md#distribution-review) must be cleared before distributing application binaries or a self-hosted bundle.

## Next step

A prospective customer can share a redacted sample schema and describe the repeated cleanup rules. No credentials, personal data or confidential records are needed for initial qualification.
