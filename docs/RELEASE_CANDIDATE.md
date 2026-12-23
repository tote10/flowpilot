# Release candidate verification

The December 14, 2026 rehearsal used a fresh Linux amd64 Compose project, synthetic accounts and files, and a loopback HTTPS endpoint. Its application changes are in `3837b11`, `03ae301` and `17fe25a`. See the [release acceptance checklist](RELEASE_ACCEPTANCE.md) for open distribution and customer gates.

| Check | Result |
| --- | --- |
| Backend | 107 passed, including the migrated PostgreSQL, Redis and Celery integration tests. Ruff lint and format, offline migration SQL and Alembic schema consistency passed. One existing Starlette test-client deprecation warning. |
| Frontend | 5 unit tests passed. ESLint, Next.js route type generation, TypeScript and the production Docker build passed. |
| Chrome | 18 full-product journeys and 4 configurable automation journeys passed. They covered onboarding, workspace roles, Data Studio filtering and byte-exact Unicode export, workflows and schedule publication, PDF processing, English OCR, report generation, EML extraction, handled failures and responsive layouts. A prior run saw one transient transport error at sign-in. The full rerun passed and the harness records API transport errors on failure. |
| Credential and tenant checks | Verified HttpOnly and Secure session cookies, cross-workspace denial for stored files, credential responses without secrets, viewer restrictions and scoped API key issuance and revocation. Restored a synthetic PostgreSQL backup into a separate database at `20261211_file_chunks` and verified file chunks and credential decryption with the matching key. |
| Outbound mail | Authenticated against a local TLS relay and verified the captured attachment byte for byte. The capture relay had no forwarding implementation. |
| Artifact verification | Compose started with the optional OCR profile. The six-image archive checksum passed and all loaded platform image IDs matched across two reloads. |
| Advisories | The December 14 image scan recorded zero high or critical OS findings for that exact image set; it must be repeated for new image digests. On December 23, npm audit passed and the hash-locked Python audit passed with one explicitly documented temporary exception for Pillow CVE-2026-137940, for which no fixed PyPI release was available at review time. pypdf was upgraded to 7.4.2 to address CVE-2026-150312. See [backend image security review](BACKEND_IMAGE_SECURITY.md#python-dependency-advisory-follow-up--december-23-2026). |

The local evidence directory contains the archive, checksum, Compose image override, loaded image IDs, build IDs, package inventories and OS scan results. Keep this image set for reproducing the rehearsal. The archive SHA-256 is `d6de620b9649676251efde4970bfb67eb3e766b6e99c014da75b7146fbb10b7f`. Use the [approved-image install procedure](OPERATIONS.md#install-from-approved-release-images) after distribution approval.

Customer shipment requires hosted CI on the release revision, rights and notices for the exact conveyed artifacts, and approval of the commercial agreement. Customer site acceptance includes the intended DNS, TLS, monitoring, provider credentials, workload and recovery checks. Use the [demo walkthrough](../examples/DEMO.md) for the acceptance inputs and outputs.
