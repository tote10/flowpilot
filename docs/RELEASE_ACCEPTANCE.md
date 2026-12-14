# Customer pilot and release acceptance

Use the [operations guide](OPERATIONS.md) for commands the [demo walkthrough](../examples/DEMO.md) for acceptance inputs, and the [candidate verification record](RELEASE_CANDIDATE.md) for the latest local results. Record a customer installation against a reviewed application revision and exact image digests.

## Customer installation checklist

- [ ] Identify the installation owner, operators, support contact and approved data location.
- [ ] Provision a supported, patched Docker Engine and Compose host on the verified CPU architecture. Size CPU, memory, disk and backup storage for the expected workload. The four-CPU rehearsal provides a comparison point for load testing.
- [ ] Publish the intended DNS name, set `FLOWPILOT_DOMAIN` and `FLOWPILOT_ORIGIN`, allow the necessary certificate challenge traffic, and confirm that only the Caddy ports are reachable. For an internal installation, distribute the internal CA through the customer's trust process. [Caddy automatic HTTPS](https://caddyserver.com/docs/automatic-https)
- [ ] Confirm the Compose subnet does not overlap the customer's networks. Confirm the proxy address matches FastAPI's forwarding allowlist. Use a dedicated internal data network for PostgreSQL and Redis.
- [ ] Create per-installation secrets in restricted files or mount them from an approved secret store. Record the key backup location separately from the database archive. Check that the mapped runtime UID can read the files. Keep real values out of version control, image builds, tickets and shell history.
- [ ] Set retention, expected workload concurrency, allowed integration origins and private endpoint exceptions. Use dedicated provider credentials with minimum permissions. Validate MySQL or PostgreSQL connector certificates against the customer trust chain before enabling database connectors.
- [ ] Validate Compose, pull and build the reviewed image set, start the stack, and confirm the Alembic head, secure cookie, metrics authentication and completed workflow through HTTPS. Bootstrap the first owner over the intended origin.
- [ ] Verify the customer's scheduled and webhook runs, outbound provider credentials, and reset email if enabled. Test one denied cross-workspace operation with two synthetic tenant identities.
- [ ] Configure secrets for the monitoring scraper, verify alert routing, and record an on-call escalation contact. Test a safe outage signal and recovery in an isolated installation.
- [ ] Create an encrypted off-host backup and check restoration with the matching key. Record sustained disk use, target recovery time, allowable data loss and who can authorize restoration.

## Release acceptance checklist

- [ ] Enumerate immutable image digests and supported architectures. Attach CI run, SBOMs, security scans and package provenance. Approve or remediate outstanding distribution issues.
- [ ] Confirm a green hosted Actions run for the exact approved revision. Verify frontend build and type generation, backend production-only imports, migrations and service-backed regression tests.
- [ ] Verify upgrade and rollback using a representative backup and the corresponding older application images. Confirm migration head, persistent volume behavior and successful signed runs after restore.
- [ ] Verify tenant scope, API keys, session protection, health, logs, worker/Beat dispatch and alert delivery. Record any customer-specific exceptions with an owner and review date.
- [ ] Measure latency and failure rates at the customer's expected concurrency. Record worker capacity, workspace concurrency and provider limits as separate settings.
- [ ] Complete the third-party redistribution review, notices and source-availability package. Approve customer-specific contract terms before delivering software or granting production access.
- [ ] Record approval for the deployment, support handoff and release decision. Treat infrastructure and providers outside the validated scope as separate customer acceptance items.

## Distribution review

The repository describes FlowPilot as commercially licensed and has no top-level license grant for the core. Maintain a versioned inventory for each exact artifact. Include the application backend wheel, Python packages and their bundled native libraries, frontend dependencies and bundled Next.js code, base OS packages, PostgreSQL, Redis and Caddy. Preserve the actual license text and attribution from each shipped version.

| Artifact | Distribution work |
| --- | --- |
| Application and frontend | Verify ownership and contributor rights for the proprietary code. Carry MIT, ISC and BSD notices for the shipped components. Next.js, React, React Flow, TanStack Query and Zustand are MIT in the frontend lockfile. Lucide is ISC. Review fonts, icons, generated assets and transitive components separately. |
| Backend packages | Preserve actual notices, including relevant Apache license and NOTICE obligations. Psycopg and psycopg-binary 3.3.9 declare LGPL-3.0-only. Review the wheel, bundled libraries, corresponding source and recipient replacement rights for the chosen distribution. Certifi declares MPL-2.0. Record its covered source location and preserve the required notices. The Redis Python client is MIT. [Apache License 2.0](https://www.apache.org/licenses/LICENSE-2.0) and [Mozilla MPL FAQ](https://www.mozilla.org/en-US/MPL/2.0/FAQ/) |
| Base images and supporting services | Include upstream OS and binary notices. Identify GPL and LGPL source-availability obligations and any required installation or relinking materials for the exact binaries conveyed. Follow the license associated with each copied package. Record upstream source locations and retain the exact versions used in the release. [GPLv3 distribution terms](https://opensource.org/license/gpl-3.0) |
| Redis server 7.4.12 | Redis identifies its 7.4 line as offered under RSALv2 or SSPLv1. Obtain approval for the selected license and exact delivery model before mirroring or shipping the patched Redis image. Evaluate an operator-provided approved service or a separately qualified BSD-licensed alternative if necessary. Validate broker, result backend, outage recovery and existing AOF compatibility before changing engines. [Redis server license matrix](https://redis.io/legal/licenses/) |
| Optional OCR image | Review Poppler and its linked packages for copyleft notices and corresponding source. Carry Tesseract's Apache license materials and verify the English model terms independently. Inventory the DejaVu font in the backend image and preserve its notices. [Poppler project](https://poppler.freedesktop.org/) and [Tesseract license](https://github.com/tesseract-ocr/tesseract/blob/main/LICENSE) |

Distribution is pending confirmation of these obligations and review of the exact artifact inventory. In particular, a customer pulling a third-party image from upstream and FlowPilot conveying a patched derivative are different distribution models. Have the proposed delivery channel reviewed before sending either a prebuilt bundle or build instructions.

## Product limits for pilot scope

- Data Studio processes bounded record windows. Validate the expected input size, output size, retention and concurrent workload before adopting a production workflow. Review partial-input warnings before using a report.
- PDF text extraction requires selectable text. The optional English OCR service processes up to three selected pages per run. Review extracted financial fields against the original. Tables need a consistent text layout.
- Email extraction accepts bounded EML inputs and supported attachments. Automated inbound delivery needs an operator-managed gateway. Outbound SMTP acceptance confirms relay acceptance. Delivery to the mailbox depends on the relay and downstream policy.
- The engine supports bounded directed acyclic workflows. After a timeout or partial provider response, reconcile downstream side effects before replaying a run.
- The local candidate is Linux amd64. Customer DNS, public TLS, alert delivery, external provider credentials, workload capacity and backup targets have acceptance checks in the installation checklist.

## Proposed commercial licensing model

For approval, offer a nonexclusive, term-limited right to self-host the identified FlowPilot release for the customer's internal use. Specify authorized affiliates, environments, installation count, support level, update policy and pilot evaluation period in an order form. FlowPilot retains ownership of its reusable core, connectors, orchestration engine, templates and general improvements. The customer retains its data, workflow definitions and business-specific inputs. Address ownership or license-back for separately commissioned extensions in the applicable statement of work.

Keep third-party license rights intact. Review confidentiality, access after expiry, customer data export, support responsibilities, transfer and resale restrictions, security notifications and liability before drafting the agreement. The order form and [draft agreement](COMMERCIAL_LICENSE_DRAFT.md) require owner and legal approval before use.
