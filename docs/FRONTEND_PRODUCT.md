# FlowPilot product experience

FlowPilot organizes the workspace around four customer journeys. These are design personas based on product requirements. They require validation with customers.

| Persona | Goal | Friction | Journey |
| --- | --- | --- | --- |
| Business owner | See whether recurring work is getting done | Unclear activity and unfamiliar technical controls | Overview → templates → first result → schedule → recent executions |
| Office employee or accountant | Clean spreadsheets and process documents | JSON, unclear formats and hard-to-find output | Templates or Files → sample or upload → guided setup → run → artifact |
| Automation developer | Build, publish and diagnose an automation | Large graphs, unclear variable scope and hidden version state | Workflows → canvas → guided fields or advanced configuration → publish → execution |
| Administrator | Give people the right access and keep secrets under control | Hidden permissions, accidental disclosure and ambiguous provider setup | Workspace switcher → Team, Credentials and Settings → invitations, role changes and audit |

The workspace overview answers what ran and what needs attention. Workflows, Templates, Files, Executions and Schedules are the everyday working areas. Integrations, Credentials, Team and Settings form the management area. Setup uses user-facing names and preserves the editor for advanced changes.

## Design system

The product uses a compact, persistent workspace shell with a dark ink sidebar, a violet interaction color and neutral surfaces. The connection-path mark appears on sign-in and in the workspace. Statuses use text and a marker in addition to color. The overview reserves its strongest surface for the template entry point and keeps operational status in the following rows. Template previews represent the sequence from input to output. UI icons are Lucide and the application uses a system font stack.

- Theme tokens define the ink, surface, border, accent and focus colors in [product.css](../frontend/src/app/product/product.css). Dark mode changes the same semantic tokens. Account-level activity and tenant data stay independent of the theme setting.
- Page titles scale between 25 and 35 px. Interface controls and tabular content use compact sizing with 11–14 px supporting type. Repeated elements share 7–13 px corners, subtle borders and restrained shadows. Page gutters scale from 16 to 36 px.
- Primary buttons start or publish work. Secondary actions support browsing, downloads and inspection. Destructive actions have a distinct treatment and confirmation. Field errors, loading messages and status updates remain visible next to the affected control or content.
- Named dialogs use the browser dialog element. The product includes a skip link, named controls, focus-visible styling, a keyboard alternative to drag interactions, tabular headings, semantic alerts and reduced-motion handling. WCAG 2.2 AA is the target for further manual review. [WCAG 2.2](https://www.w3.org/TR/WCAG22/)
- At tablet and phone widths, the sidebar opens on demand, columns collapse, tables keep their own horizontal scroll, and the editor places the inspector after the canvas on phones.

The shared components include `Heading`, `ButtonLink`, `State`, `Failure`, `Load`, `Status`, `Pages`, `Download`, `UploadArea`, `WorkspaceDialog`, `IntegrationFields` and the workspace shell. Query keys for workspace data include the workspace identifier. Editor code loads separately from the workflow directory and schedule pages.

## Routes and interaction

| Route | Customer experience |
| --- | --- |
| `/` | Sign-in, first-time setup, invitation and reset flows. Signed-in overview with real totals, outcome chart, recent executions, schedule list and a skippable first-run guide. |
| `/workflows`, `/workflows/new`, `/workflows/{id}` | Server search, state filter and pagination, stable sorting, most recent run status, duplication and version history. The editor has a searchable action library, dragging, keyboard-accessible connections, graph undo and redo, arrangement, minimap, draft and publication controls, and last-run highlighting. |
| `/templates`, `/templates/{id}` | Thirteen catalog templates plus guided PDF generation and direct scanned-text recognition. Browse by category, select or upload inputs, use samples, set targets and choose supported credentials. |
| `/files` | Binary upload with progress and drop or browse controls. Filter the bounded workspace file list by name or format, inspect metadata, download and delete. |
| `/executions`, `/executions/{id}` | Filter by status and workflow, see timestamps and duration, download artifacts, inspect recorded steps, cancel or replay with side-effect confirmation. SSE and polling support active results. |
| `/schedules`, `/schedules/new`, `/schedules/{id}` | Publish an interval or time-zone-aware cron schedule, or publish manual-only settings. Stale draft checks prevent a schedule form from silently publishing a version changed elsewhere. |
| `/integrations`, `/credentials` | Connector catalog with configuration and availability evidence. Workspace administrators can add and delete credentials without retrieving stored secrets. |
| `/team`, `/settings` | Membership, invitations, role management, password recovery entry point, scoped API keys and audit history. |

## Startup

For development, use Node 24 and follow the [local backend setup](../backend/README.md) to start PostgreSQL, Redis, the API, Celery and Beat. Then run from the repository root.

```sh
cd frontend
npm ci
npm run dev
```

Visit `http://localhost:3000`. The development UI defaults to `http://localhost:8000/api/v1`. If you change origins, configure the backend allowlist and use the same hostname for the frontend and API.

For a same-origin HTTPS rehearsal, prepare the installation secrets in a scratch checkout using the [operations guide](OPERATIONS.md#install). Choose a dedicated Compose project, use a local CA and bind the proxy to loopback. For example, save this override outside the repository as `/tmp/flowpilot-local.yml`.

```yaml
services:
  proxy:
    ports: !override ["127.0.0.1:28080:80", "127.0.0.1:28443:443"]
```

```sh
FLOWPILOT_ORIGIN=https://localhost:28443 docker compose -p flowpilot-ui-rehearsal \
  -f compose.production.yaml -f /tmp/flowpilot-local.yml up --build --wait
```

Use `https://localhost:28443` and trust the installation's Caddy CA locally. Choose **First-time setup** and use the installation bootstrap token, then create a workspace. For live OCR, include the optional profile and its private transport settings from [the OCR instructions](PRODUCT_FUNCTIONALITY.md#enable-local-ocr).

Run frontend checks with `npm test`, `npm run lint`, `npm exec next typegen`, `npm exec tsc -- --noEmit` and `npm run build` from `frontend/`. The Node 24 browser script needs Chrome, an isolated HTTPS installation, its previously created synthetic owner account in a private JSON file, and the OCR profile to pass the OCR journeys. It creates synthetic workspaces, invitations, credentials and workflows. Run from the repository root.

```sh
FLOWPILOT_TEST_ORIGIN=https://localhost:28443 \
FLOWPILOT_TEST_ACCOUNT=/path/to/private/rehearsal-account.json \
FLOWPILOT_SCREENSHOTS=/tmp/flowpilot-browser-evidence \
node frontend/tests/product-browser.mjs
```

Supply `FLOWPILOT_AXE_PATH` pointing to an existing `axe.min.js` to enable the automated accessibility scan. The browser script uses the local Chrome DevTools Protocol and refuses non-loopback target origins.

## Interaction design decisions

- Visibility of system status comes from named loading states, validation near the relevant control, a real status on every execution and a download action attached to each artifact. The workspace and page breadcrumb stay visible while users switch tasks.
- Recognition replaces recall in template samples, grouped node discovery, named credentials and selectable workflow files. The standard forms carry the necessary setup. Step details, webhook controls and JSON belong in the advanced flow.
- Proximity groups configuration controls with related help. Common actions sit beside the objects they affect. Repeated controls retain the same appearance and language across Files, Templates and Executions.
- Live actions require confirmation when they can repeat external effects, remove access or publish workflow changes. Keyboard-accessible alternatives cover file browsing, node creation and connecting steps. Pointer targets on small screens have room around frequently used controls.

## Limits and pilot scope

- Account creation follows the installation bootstrap and invitation model. Email recovery requires a configured SMTP relay. Connector cards describe the available actions and evidence for them. Live third-party accounts and a live password-reset email were outside the browser rehearsal.
- The engine records trigger input, step outputs, statuses, attempts and errors. The execution summary shows elapsed duration. Individual step inputs and timing are unavailable in the existing execution contract. The workflow list uses names and publication metadata. It has no separate persisted description field.
- The editor can save changes to existing workflows as drafts and publish them explicitly. The first save of a new workflow follows the existing create-and-publish API. Undo and redo cover graph actions within the open editor session. App navigation and page unload have unsaved-change protection. Browser back and forward within the single-page session need additional testing.
- The schedule view describes common cron presets and displays the expression and time zone for custom schedules. The file list filters the workspace's bounded catalog and uses local pagination. Larger datasets require the backend's bounded reader windows.
- Customer research, assistive-technology sessions and non-Chromium browser acceptance remain open. A local browser run is sufficient to start a controlled usability pilot on the verified workflows. General production distribution still depends on the [release acceptance gates](RELEASE_ACCEPTANCE.md).

## Verification evidence

| Check | Result |
| --- | --- |
| Frontend engineering | Four component and formatting tests, ESLint, Next route type generation, TypeScript, and the production Docker build passed. |
| Backend regression | All 88 tests passed against the isolated PostgreSQL and Redis test services. The additive API coverage checks full-list sorting, latest execution metadata and stale draft protection. One existing Starlette test-client warning remains. |
| Browser | The rebuilt frontend and backend ran with local HTTPS, PostgreSQL, Redis, Celery, Beat and OCR. Tested invitation-based account creation, workspace creation, CSV cleaning and byte-exact download, workflow creation, graph undo and redo, execution, credential setup, schedule publication, document generation and OCR, malformed-file recovery, roles, scoped API keys and workspace isolation. |
| Responsive and keyboard | Checked 1440 × 1000 desktop, 1366 × 768 laptop, 820 × 1180 tablet, and 390 × 844 phone viewports. A phone-size browser completed the CSV journey. Keyboard checks passed for the skip link, command search, dialog focus and page navigation. |
| Accessibility | Axe reported zero violations on the seven recorded authenticated routes after the navigation labels were corrected. Keyboard inspection separately caught and corrected a dialog focus issue. The checks cover the recorded Chrome routes and interactions. |
| Usability | The guided CSV journey took six browser actions from opening Templates to downloading the result. The test verified the actual CSV bytes. The malformed CSV route identified the failed step and offered a way back to the workflow. |
| Performance | This loopback overview sample recorded 103 ms DOM interactive, 245 ms load, 480 ms observed LCP, 0.037 observed layout shift and 169,001 bytes of same-origin script transfer. The recorded CSV run displayed success after 4.55 s. Observed timing varied across rehearsals and these samples provide no production percentile. |

The [browser run record](screenshots/browser-results.json), [axe results](screenshots/accessibility.json) and [performance sample](screenshots/performance.json) contain the observed results. Visual review covered the sign-in, dashboard, dark theme, editor, and phone setup layouts. The revised editor arrangement lays out connected steps horizontally, and the phone file control stacks its action beneath its text.

### Screenshots

- [Sign in](screenshots/01-sign-in.png), [desktop overview](screenshots/08-overview-desktop.png), [dark overview](screenshots/12-overview-dark.png), [laptop](screenshots/13-overview-laptop.png), [tablet](screenshots/14-overview-tablet.png)
- [Template library](screenshots/02-template-library.png), [guided CSV setup](screenshots/03-guided-csv.png), [mobile library](screenshots/10-templates-mobile.png), [mobile setup](screenshots/11-guided-mobile.png)
- [Workflow directory](screenshots/15-workflow-list.png), [workflow editor](screenshots/05-workflow-editor.png), [successful result](screenshots/04-execution-result.png), [execution error](screenshots/07-execution-error.png), [Files](screenshots/09-files.png)
- [Schedules](screenshots/06-schedules.png), [Integrations](screenshots/18-integrations.png), [Credentials](screenshots/16-credentials.png), [Team](screenshots/17-team.png), [Settings](screenshots/19-settings.png)
