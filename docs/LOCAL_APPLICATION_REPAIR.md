# Local application repair

## What the live installation was serving

The browser on `http://localhost:3000` used the host FastAPI process on `http://localhost:8000/api/v1`. The older process was still running from the checkout even though the files on disk had been updated. Its OpenAPI schema omitted the dashboard, template, file, workspace execution and schedule collections. Requests to those paths returned 404. Its generic workflow route accepted the path segment `summaries` and attempted to parse it as a workflow UUID after authentication. The current router registers the dashboard before workflow detail routes.

The actual configuration pointed to the existing PostgreSQL container through loopback port 5433 and Redis through port 6379. The existing session and workspace header contract still applied. The browser CORS preflight for the raw upload method allowed the localhost origin, credentials and the workspace and CSRF headers. The database reported `20261209_limits`, two revisions behind the app.

## Live repairs

- Created and checked a PostgreSQL custom-format backup before migrating. The protected backup is at `/tmp/flowpilot-local-repair-0z0g23bs/before-upgrade.dump`. The post-upgrade check found all pre-upgrade user, workspace and workflow IDs. There were zero pre-upgrade credential rows.
- Stopped and restarted the old API, worker and scheduler. Applied Alembic through `20261211_file_chunks` and ran `alembic check` with zero schema drift. The restarted OpenAPI schema contains every missing route.
- The browser also found that credential creation needed an installation key. Initialized a new local key only after confirming the existing key was absent and there were no encrypted credentials or signed webhook secrets. Configured the installed DejaVu font for Unicode PDF generation. Keep a protected copy of the local encryption key with your installation recovery material.
- Restarted the frontend bound to loopback. The user-service units are `flowpilot-local-ui`, `flowpilot-local-api`, `flowpilot-local-worker` and `flowpilot-local-beat`. The existing PostgreSQL and Redis services and their volumes remain in use.
- Added regressions for the registered authenticated collections, the stale API's missing-route and UUID error responses, the browser upload chooser and the actual network status of the affected collections.

## Interface refinement

Overview now puts real totals above a compact activity view with a failed-run filter, upcoming schedules and a dismissible first-run prompt. The shell uses a narrower navigation column, restrained surfaces and separate light and dark palettes. Management tables are denser. The template library uses a connected-step preview and a divided directory layout. Files show format icons, storage usage, expiration and authenticated downloads. File drops explain whether the configured limits are still loading.

Integrations are grouped into service areas with task-oriented names, descriptions, expandable requirements and evidence labels. Credentials explain encryption and replacement. Team uses a dedicated invitation dialog. Settings uses account, API key and audit sections with plain-language permission labels. Help covers first runs, published versions, file limits, connector configuration and failure recovery. API errors show a readable primary message and expandable technical detail when applicable.

## Local inspection

Open [localhost:3000](http://localhost:3000) and sign in with your existing account. To test with your own scratch workspace, choose **New workspace** in the workspace switcher. Open **Team → Invite member**, enter the invitee's email and role, create the invitation and copy its link. The link grants only the selected workspace role.

For a quick product check, open **Templates → Clean a customer CSV**, choose **Use sample file**, then **Run automation**. Download `clean-customers.csv`. The sample produces the header `email,name` and one row, `ada@example.test,Ada`.

```sh
systemctl --user status flowpilot-local-ui flowpilot-local-api \
  flowpilot-local-worker flowpilot-local-beat
curl -fsS http://localhost:8000/api/v1/health/ready
```

The optional OCR worker endpoint and external providers require installation configuration. Existing execution history exposes recorded outputs, errors and attempts. File records have type, size and expiration metadata, while processing state belongs to the execution.

## Verification on localhost:3000

The Chrome review used the same local PostgreSQL, Redis, API, worker and scheduler that the application uses. It authenticated through the standard login flow with a newly provisioned scratch account. Workspace creation, invitation acceptance and subsequent role changes used the browser. The browser never used the existing personal account.

- All eight affected endpoint families were observed in browser traffic against `http://localhost:8000`. Read requests returned HTTP 200, and raw uploads returned HTTP 201. The browser also fetched all 13 real template definitions.
- The Browse files control emitted a native file-chooser event in Chrome. A sample CSV uploaded, executed and downloaded with byte-exact output after six browser interactions. A separate dropped CSV appeared in the workspace, could be found by search and also downloaded byte-exactly.
- Tested creation and editing of a workflow, draft save and publication, visual graph undo and redo, version history, execution, schedule selection and publication, credential storage, workspace switching, invitations, role changes, API key issuance and revocation, and Help. PDF text extraction, invoice extraction, document generation and malformed-file recovery used real stored files and the local worker.
- Checked Chrome at 1440 × 1000, 1366 × 768, 820 × 1180 and 390 × 844. The phone-size browser completed the CSV run. Keyboard navigation, the skip link and quick navigation passed. Axe returned zero findings on seven authenticated routes. The screenshots below include both themes and empty, populated and error states.
- The backend suite passed 89 tests. The frontend suite passed five tests, ESLint, Next route generation, TypeScript and the production build. The automated browser and keyboard checks cover the recorded paths. They leave independent accessibility, cross-browser review and unexercised controls open. OCR was disabled in the live installation. External providers and actual delivery of password-recovery email were outside this run.

[Browser results](local-review/browser-results.json) · [HTTP response evidence](local-review/network-status.json) · [Accessibility scan](local-review/accessibility.json) · [Local performance sample](local-review/performance.json)

### Browser screenshots

| Area | Views |
| --- | --- |
| Workspace | [Populated dashboard](local-review/08-overview-desktop.png), [empty workspace](local-review/20-overview-empty.png), [dark dashboard](local-review/12-overview-dark.png), [laptop](local-review/13-overview-laptop.png), [tablet](local-review/14-overview-tablet.png) |
| Automation | [Workflow directory](local-review/15-workflow-list.png), [editor](local-review/05-workflow-editor.png), [schedule](local-review/06-schedules.png), [completed execution](local-review/04-execution-result.png), [failed execution](local-review/07-execution-error.png) |
| Documents | [Template library](local-review/02-template-library.png), [guided setup](local-review/03-guided-csv.png), [Files](local-review/09-files.png), [mobile library](local-review/10-templates-mobile.png), [mobile setup](local-review/11-guided-mobile.png) |
| Administration | [Sign in](local-review/01-sign-in.png), [integrations](local-review/18-integrations.png), [credentials](local-review/16-credentials.png), [team](local-review/17-team.png), [settings](local-review/19-settings.png), [help](local-review/21-help.png) |

The [upload-progress capture](local-review/22-upload-progress.png) shows an intermediate 3% event from a throttled browser upload. The real API stored the file and it appeared in Files. [Progress and response evidence](local-review/upload-progress.json)

In the recorded localhost sample, the CSV displayed success 2.50 seconds after submission. The overview recorded 252 ms observed LCP and 168,948 bytes of same-origin script transfers. The figures are local observations.

The frontend runs the reviewed production build at port 3000. After changing frontend code, build it again with `npm run build` in `frontend/`, and restart `flowpilot-local-ui` using the user service manager.
