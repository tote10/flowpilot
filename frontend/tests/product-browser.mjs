import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import fs from "node:fs/promises";
import os from "node:os";
import path from "node:path";

const origin = process.env.FLOWPILOT_TEST_ORIGIN;
const accountPath = process.env.FLOWPILOT_TEST_ACCOUNT;
if (!origin || !accountPath) throw new Error("Set FLOWPILOT_TEST_ORIGIN and FLOWPILOT_TEST_ACCOUNT for an isolated installation.");
const address = new URL(origin);
if (!["localhost", "127.0.0.1", "[::1]"].includes(address.hostname)) throw new Error("The browser rehearsal requires a loopback origin.");
const fixture = JSON.parse(await fs.readFile(accountPath, "utf8"));
const scratch = await fs.mkdtemp(path.join(os.tmpdir(), "flowpilot-ux-"));
const evidence = path.resolve(process.env.FLOWPILOT_SCREENSHOTS ?? path.join(scratch, "screenshots"));
const downloads = path.join(scratch, "downloads");
await Promise.all([fs.mkdir(evidence, { recursive: true }), fs.mkdir(downloads)]);
const port = process.env.FLOWPILOT_CDP_PORT ?? "19383";
const flags = ["--headless", "--disable-background-networking", "--disable-component-update", "--disable-gpu", "--disable-dev-shm-usage", "--no-first-run", "--no-default-browser-check", "--force-device-scale-factor=1", `--user-data-dir=${scratch}/chrome`, `--remote-debugging-port=${port}`];
if (process.env.FLOWPILOT_CHROME_NO_SANDBOX === "1") flags.push("--no-sandbox");
if (process.env.FLOWPILOT_CHROME_LOCAL_CA === "1") flags.push("--ignore-certificate-errors");
const chrome = spawn(process.env.FLOWPILOT_CHROME ?? "google-chrome", [...flags, "about:blank"], { stdio: "ignore" });
let chromeError;
chrome.on("error", (error) => { chromeError = error; });
const browserErrors = [];
const assertionLog = [];
let interactions = 0;
const timeout = 30_000;
async function until(action, description) {
  const deadline = Date.now() + timeout;
  let lastError;
  while (Date.now() < deadline) {
    if (chromeError || chrome.exitCode !== null) throw new Error("Chrome exited", { cause: chromeError });
    try { const value = await action(); if (value) return value; }
    catch (error) { lastError = error; }
    await new Promise((resolve) => setTimeout(resolve, 150));
  }
  throw new Error(`Timed out waiting for ${description}`, { cause: lastError });
}
let socket;
let serial = 0;
const pending = new Map();
function call(method, params = {}) {
  return new Promise((resolve, reject) => {
    const id = ++serial;
    pending.set(id, { resolve, reject });
    socket.send(JSON.stringify({ id, method, params }));
  });
}
async function evaluate(expression, awaitPromise = false) {
  const result = await call("Runtime.evaluate", { expression, awaitPromise, returnByValue: true });
  if (result.exceptionDetails) throw new Error(result.exceptionDetails.exception?.description ?? "Browser evaluation failed");
  return result.result.value;
}
const quote = JSON.stringify;
const textTarget = (selector, text) => `[...document.querySelectorAll(${quote(selector)})].find(el => el.getClientRects().length && el.textContent.trim() === ${quote(text)})`;
const labelTarget = (text) => `[...document.querySelectorAll("label")].find(el => el.textContent.trim().startsWith(${quote(text)}))?.control`;
const seen = (text) => until(() => evaluate(`document.body.innerText.includes(${quote(text)})`), text);
async function click(text, selector = "button, a, summary") {
  interactions += 1;
  await until(() => evaluate(`(() => { const el = ${textTarget(selector, text)}; if (!el || el.disabled) return false; el.click(); return true; })()`), `action ${text}`);
}
async function fill(text, value) {
  await until(() => evaluate(`(() => { const el = ${labelTarget(text)}; if (!el) return false; const proto = el.localName==="textarea" ? HTMLTextAreaElement.prototype : el.localName==="select" ? HTMLSelectElement.prototype : HTMLInputElement.prototype; Object.getOwnPropertyDescriptor(proto,"value").set.call(el,${quote(value)}); el.dispatchEvent(new Event(el.localName==="select"?"change":"input",{bubbles:true})); return true; })()`), `field ${text}`);
}
async function typeSelected(selector, value) {
  interactions += 1;
  await until(() => evaluate(`Boolean(document.querySelector(${quote(selector)}))`), selector);
  await evaluate(`(() => { const el = document.querySelector(${quote(selector)}); el.focus(); el.select(); })()`);
  await call("Input.insertText", { text: value });
}
async function chooseWorkspace(name) {
  await until(() => evaluate(`[...document.querySelectorAll("#workspace-switcher option")].some(el => el.text === ${quote(name)})`), name);
  const target = await evaluate(`[...document.querySelectorAll("#workspace-switcher option")].find(el => el.text === ${quote(name)}).value`);
  await fill("Workspace", target);
}
async function navigate(url) {
  await call("Page.navigate", { url: new URL(url, origin).href });
  await until(() => evaluate(`location.pathname === ${quote(new URL(url, origin).pathname)}`), url);
}
async function key(key, codes, modifiers = 0) {
  for (const type of ["keyDown", "keyUp"]) await call("Input.dispatchKeyEvent", { type, key, ...codes, modifiers });
}
async function viewport(width, height, mobile = false) {
  await call("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 1, mobile, screenWidth: width, screenHeight: height });
  await evaluate("window.scrollTo(0,0)");
}
async function shot(name) {
  const image = await call("Page.captureScreenshot", { format: "png", captureBeyondViewport: false });
  await fs.writeFile(path.join(evidence, `${name}.png`), Buffer.from(image.data, "base64"));
}
function pass(label) { assertionLog.push(label); console.log(`PASS ${label}`); }
async function signIn(email, password) {
  await seen("Sign in");
  await fill("Email", email); await fill("Password", password); await click("Sign in");
  await until(() => evaluate("Boolean(document.querySelector('.product-shell'))"), "signed-in shell");
}
async function signOut() {
  await evaluate("document.querySelector('.account-menu summary').click()");
  await click("Sign out");
  await seen("Sign in");
}
async function runStatus(value) {
  await until(() => evaluate(`Boolean(document.querySelector(".result-panel .product-status-${value}"))`), `execution ${value}`);
}
async function enterWorkspace(name) {
  await fill("Workspace", "new");
  await fill("Workspace name", name);
  await click("Create workspace");
  await until(() => evaluate(`document.querySelector("#workspace-switcher")?.selectedOptions[0]?.text === ${quote(name)}`), "created workspace selected");
  await seen("Workspace overview");
}

try {
  const target = await until(async () => (await (await fetch(`http://127.0.0.1:${port}/json/list`)).json()).find((item) => item.type === "page"), "Chrome debugging socket");
  socket = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((resolve, reject) => { socket.onopen = resolve; socket.onerror = reject; });
  socket.onmessage = ({ data }) => {
    const result = JSON.parse(data);
    if (result.method === "Runtime.exceptionThrown") browserErrors.push(result.params.exceptionDetails.text);
    const waiter = pending.get(result.id);
    if (!waiter) return;
    pending.delete(result.id);
    if (result.error) waiter.reject(new Error(result.error.message)); else waiter.resolve(result.result);
  };
  await call("Page.enable"); await call("Runtime.enable"); await call("DOM.enable");
  await call("Browser.setDownloadBehavior", { behavior: "allow", downloadPath: downloads });
  await viewport(1440, 1000); await navigate("/");
  await seen("Sign in"); await shot("01-sign-in");
  await signIn(fixture.email, fixture.password);
  const tag = Date.now().toString(36);
  const workspaceName = `Harbor Operations ${tag.slice(-4)}`;
  await enterWorkspace(workspaceName);
  await seen("Your first run starts here");
  const ownerWorkspace = await evaluate("document.querySelector('#workspace-switcher').value");
  await click("Team", ".product-nav a");
  const email = `operator-${tag}@example.test`;
  const password = `Synthetic-password-${tag}-2026!`;
  await fill("Email", email); await fill("Role", "viewer"); await click("Invite");
  const invitation = await until(() => evaluate(`${labelTarget("Invitation link")}?.value`), "generated invitation");
  await signOut();
  await navigate(invitation); await seen("Accept workspace invitation"); await fill("Password", password); await click("Accept invitation");
  await until(() => evaluate("Boolean(document.querySelector('.product-shell'))"), "invited account shell");
  await navigate("/"); await seen("Workspace overview");
  assert.equal(await evaluate("document.querySelector('#workspace-switcher').value"), ownerWorkspace);
  assert.equal(await evaluate("Boolean(document.querySelector('.product-nav a[href=\"/credentials\"]'))"), false);
  await enterWorkspace("Harbor Processing");
  const workspace = await evaluate("document.querySelector('#workspace-switcher').value");
  assert.notEqual(workspace, ownerWorkspace);
  pass("Desktop sign-in, invitation-based account creation, viewer permissions and new workspace");

  const guidedStart = interactions;
  await click("Templates", ".product-nav a"); await seen("Template library");
  await until(() => evaluate("document.querySelectorAll('.template-card').length === 15"), "13 catalog templates and two document tasks");
  await shot("02-template-library");
  await typeSelected('input[aria-label="Search templates"]', "customer csv"); await click("Clean a customer CSV", ".template-card h2");
  await seen("Set up this automation");
  await until(() => evaluate("document.querySelector('.upload-area button')?.disabled === false"), "upload limits loaded");
  const { root: { nodeId } } = await call("DOM.getDocument");
  const fileInput = await until(async () => (await call("DOM.querySelector", { nodeId, selector: "input[type=file]" })).nodeId, "template upload input");
  await call("DOM.setFileInputFiles", { nodeId: fileInput, files: [path.resolve("examples/samples/customers.csv")] });
  interactions += 1;
  await seen("Uploaded customers.csv."); await shot("03-guided-csv");
  const runStart = performance.now();
  await click("Run automation"); await runStatus("succeeded");
  const workflowMs = Math.round(performance.now() - runStart);
  await seen("clean-customers.csv"); await shot("04-execution-result");
  await click("Download");
  const csv = await until(async () => {
    const value = await fs.readFile(path.join(downloads, "clean-customers.csv"), "utf8");
    return value.trim() ? value : false;
  }, "downloaded result");
  assert.equal(csv, "email,name\r\nada@example.test,Ada\r\n");
  const csvInteractions = interactions - guidedStart;
  pass(`Guided CSV upload → execution → exact download (${csvInteractions} actions; ${workflowMs} ms from Run to displayed success)`);

  await click("Workflows", ".product-nav a"); await seen("Clean active customer CSV"); await shot("15-workflow-list"); await click("New workflow", "a");
  await typeSelected('input[aria-label="Workflow name"]', "Validate order data");
  await click("Add node"); await typeSelected('input[aria-label="Search nodes"]', "Transform"); await click("Transform", ".node-library button");
  await until(() => evaluate("document.querySelectorAll('.react-flow__node').length === 2"), "two canvas nodes");
  await evaluate("document.querySelector('button[aria-label=\"Undo graph change\"]').click()");
  await until(() => evaluate("document.querySelectorAll('.react-flow__node').length === 1"), "undo node addition");
  await evaluate("document.querySelector('button[aria-label=\"Redo graph change\"]').click()");
  await until(() => evaluate("document.querySelectorAll('.react-flow__node').length === 2"), "redo node addition");
  await evaluate("document.querySelector('.react-flow__node[data-id=trigger]').click()");
  await fill("Connect to", await evaluate("document.querySelector('.react-flow__node:not([data-id=trigger])').dataset.id"));
  await click("Connect");
  await click("Arrange");
  await until(() => evaluate("document.querySelectorAll('.react-flow__edge').length === 1"), "canvas connection");
  await shot("05-workflow-editor");
  await click("Save & publish", "button");
  await until(() => evaluate("/^\\/workflows\\/[a-f0-9-]{36}$/.test(location.pathname)"), "saved workflow route");
  const built = await evaluate("location.pathname.split('/').at(-1)");
  await click("Run"); await click("Start execution");
  await seen("Execution details");
  await until(() => evaluate("Boolean(document.querySelector('.run-details .status-succeeded'))"), "editor execution succeeded");
  pass("Technical workflow creation with node library, undo/redo, accessible connection and saved execution");

  await navigate(`/schedules/${built}`);
  await seen("Edit schedule");
  await fill("Frequency", "cron");
  await fill("Time zone", "America/New_York");
  const acceptDialog = () => void call("Page.handleJavaScriptDialog", { accept: true });
  const savedMessageHandler = socket.onmessage;
  socket.onmessage = (message) => {
    const payload = JSON.parse(message.data);
    if (payload.method === "Page.javascriptDialogOpening") acceptDialog();
    savedMessageHandler(message);
  };
  await click("Publish schedule"); await seen("Upcoming runs"); await seen("Every weekday at 9:00 AM");
  await shot("06-schedules");
  pass("Timezone-aware schedule publication and upcoming-run display");

  await click("Credentials", ".product-nav a"); await click("Add credential");
  await fill("Credential name", "Rehearsal relay");
  await fill("SMTP username", "operator@example.test"); await fill("SMTP password", "Synthetic-relay-password!");
  await click("Save credential"); await seen("Credential saved."); await click("Done"); await seen("Rehearsal relay");
  assert.equal(await evaluate("document.body.innerText.includes('Synthetic-relay-password!')"), false);
  await shot("16-credentials");
  await navigate("/templates/email-notification"); await seen("Set up this automation"); await until(() => evaluate("Array.from(document.querySelectorAll('select option')).some(option => option.text === 'Rehearsal relay')"), "credential selector");
  pass("Credential creation without secret disclosure and template credential discovery");

  await navigate("/templates/extract-document"); await seen("Set up this automation");
  await click("Use sample file"); await until(() => evaluate("document.querySelector('select[required]')?.value"), "selected PDF sample");
  await click("Run automation"); await runStatus("succeeded");
  await navigate("/templates/process-scanned-invoice"); await seen("Set up this automation");
  await click("Use sample file"); await until(() => evaluate("document.querySelector('select[required]')?.value"), "selected scanned sample");
  await click("Run automation"); await runStatus("succeeded");
  pass("PDF extraction and scanned invoice execution with built-in samples");

  await navigate("/templates/generate-pdf"); await fill("Document title", "Customer report"); await fill("Document text", "Échéance à Montréal. Report ready."); await click("Create PDF"); await runStatus("succeeded");
  await seen("document.pdf");
  pass("Guided PDF artifact generation");
  await navigate("/templates/scan-pdf"); await seen("Read scanned PDF text");
  await until(() => evaluate("Array.from(document.querySelectorAll('select option')).some(option => option.text === 'scanned-invoice.pdf')"), "OCR file choice");
  const scannedId = await evaluate("Array.from(document.querySelectorAll('select option')).find(option => option.text === 'scanned-invoice.pdf').value");
  await fill("Choose a workspace file", scannedId); await click("Read page"); await runStatus("succeeded");
  pass("Direct OCR of a chosen scanned file");

  await navigate("/templates/clean-csv"); await seen("Set up this automation");
  const malformed = path.join(scratch, "malformed.csv");
  await fs.writeFile(malformed, 'email,name,status\n"unclosed quote');
  await until(() => evaluate("document.querySelector('.upload-area button')?.disabled === false"), "error-case upload ready");
  const root = (await call("DOM.getDocument")).root.nodeId;
  const upload = await until(async () => (await call("DOM.querySelector", { nodeId: root, selector: "input[type=file]" })).nodeId, "error-case file input");
  await call("DOM.setFileInputFiles", { nodeId: upload, files: [malformed] }); await seen("Uploaded malformed.csv."); await click("Run automation"); await runStatus("failed");
  await seen("Check its input or connection settings"); await shot("07-execution-error");
  pass("Malformed CSV fails with step-level recovery guidance");

  await navigate("/"); await seen("Workspace overview"); await seen("Upcoming schedules"); await shot("08-overview-desktop");
  await click("Files", ".product-nav a"); await seen("Workspace files"); await seen("clean-customers.csv"); await shot("09-files");
  await chooseWorkspace(workspaceName);
  await click("Files", ".product-nav a"); await seen("No files yet");
  assert.equal(await evaluate("document.body.innerText.includes('clean-customers.csv')"), false);
  await chooseWorkspace("Harbor Processing"); await click("Files", ".product-nav a"); await seen("clean-customers.csv");
  pass("Workspace switch clears tenant-specific page data");

  await signOut(); await signIn(fixture.email, fixture.password);
  await chooseWorkspace(workspaceName); await click("Team", ".product-nav a"); await seen(email);
  const roleField = await until(() => evaluate(`document.querySelector(${quote(`select[aria-label="Role for ${email}"]`)})?.value`), "role field");
  assert.equal(roleField, "viewer");
  await evaluate(`(() => { const select = document.querySelector(${quote(`select[aria-label="Role for ${email}"]`)}); select.value = "editor"; select.dispatchEvent(new Event("change", { bubbles: true })); })()`);
  await click("Update role"); await seen("Member role updated.");
  await shot("17-team");
  pass("Workspace owner updates a member's role");
  await navigate("/integrations"); await seen("Integrations"); await seen("Local processing"); await shot("18-integrations");
  await navigate("/settings"); await seen("Audit history");
  await fill("Key name", "Rehearsal reporting key");
  await click("workflows:read", "label.check-field");
  await click("Issue key"); await seen("Copy this key now");
  assert.ok(await evaluate(`${labelTarget("Copy this key now")}?.value.length > 24`));
  await click("Hide key");
  assert.equal(await evaluate(`Boolean(${labelTarget("Copy this key now")})`), false);
  await click("Revoke"); await until(() => evaluate("!Array.from(document.querySelectorAll('.member-list strong')).some(item => item.textContent === 'Rehearsal reporting key')"), "revoked API key");
  await shot("19-settings");
  pass("Scoped API key issued once and revoked from Settings");

  await navigate("/");
  await viewport(1366, 768); await seen("Workspace overview"); assert.equal(await evaluate("document.documentElement.scrollWidth <= innerWidth"), true);
  await shot("13-overview-laptop");
  await viewport(820, 1180); assert.equal(await evaluate("document.documentElement.scrollWidth <= innerWidth"), true);
  await shot("14-overview-tablet");
  await viewport(390, 844, true);
  await until(() => evaluate("Boolean(document.querySelector('button[aria-label=\"Open navigation\"]'))"), "mobile menu");
  await evaluate("document.querySelector('button[aria-label=\"Open navigation\"]').click()");
  await click("Templates", ".product-nav a"); await seen("Template library");
  assert.equal(await evaluate("document.documentElement.scrollWidth <= innerWidth"), true); await shot("10-templates-mobile");
  await click("Clean a customer CSV", ".template-card h2"); await seen("Set up this automation");
  await click("Use sample file"); await until(() => evaluate("document.querySelector('select[required]')?.value"), "mobile sample selected");
  assert.equal(await evaluate("document.documentElement.scrollWidth <= innerWidth"), true); await shot("11-guided-mobile");
  await click("Run automation"); await runStatus("succeeded"); await seen("clean-customers.csv");
  pass("Laptop, tablet and phone widths without document overflow; phone runs a template");

  await viewport(1440, 1000); await navigate("/"); await seen("Workspace overview");
  await key("Tab", { code: "Tab", windowsVirtualKeyCode: 9 });
  assert.equal(await evaluate("document.activeElement.textContent"), "Skip to content");
  await key("Enter", { code: "Enter", windowsVirtualKeyCode: 13 });
  assert.equal(await evaluate("document.activeElement.id"), "workspace-main");
  await key("k", { code: "KeyK", windowsVirtualKeyCode: 75 }, 2); await until(() => evaluate("Boolean(document.querySelector('dialog input[aria-label=\"Find a page\"]'))"), "command input");
  assert.equal(await evaluate("document.activeElement.getAttribute('aria-label')"), "Find a page");
  await call("Input.insertText", { text: "Files" });
  await key("Enter", { code: "Enter", windowsVirtualKeyCode: 13 });
  await seen("Workspace files");
  pass("Keyboard-only skip link, command dialog, page search and navigation");
  await call("Network.enable");
  await call("Network.setCacheDisabled", { cacheDisabled: true });
  await navigate("/"); await seen("Workspace overview");
  const overviewPerformance = await evaluate(`new Promise(resolve => {
    let lcp = null;
    let layoutShift = 0;
    const paint = new PerformanceObserver(list => { const last = list.getEntries().at(-1); if (last) lcp = Math.round(last.startTime); });
    const shift = new PerformanceObserver(list => { layoutShift += list.getEntries().filter(entry => !entry.hadRecentInput).reduce((total, entry) => total + entry.value, 0); });
    paint.observe({type:"largest-contentful-paint",buffered:true});
    shift.observe({type:"layout-shift",buffered:true});
    setTimeout(() => {
      const nav = performance.getEntriesByType("navigation")[0];
      const resources = performance.getEntriesByType("resource");
      resolve({domInteractiveMs:Math.round(nav.domInteractive),loadMs:Math.round(nav.loadEventEnd),observedLcpMs:lcp,observedLayoutShift:layoutShift,sameOriginScriptTransferBytes:resources.filter(r=>r.initiatorType==="script").reduce((total,r)=>total+r.transferSize,0)});
      paint.disconnect(); shift.disconnect();
    },400);
  })`, true);
  await call("Network.setCacheDisabled", { cacheDisabled: false });
  await evaluate("document.querySelector('button[aria-label=\"Use dark theme\"]').click()");
  await until(() => evaluate("document.documentElement.dataset.theme === 'dark'"), "dark theme");
  await shot("12-overview-dark");
  await evaluate("document.querySelector('button[aria-label=\"Use light theme\"]').click()");

  await fs.writeFile(path.join(evidence, "performance.json"), JSON.stringify({ workflowMs, csvInteractions, overviewPerformance }, null, 2));

  if (process.env.FLOWPILOT_AXE_PATH) {
    const axe = await fs.readFile(process.env.FLOWPILOT_AXE_PATH, "utf8");
    const audits = [];
    for (const route of ["/", "/templates", "/files", "/executions", "/team", "/credentials", "/settings"]) {
      await navigate(route); await until(() => evaluate("Boolean(document.querySelector('.product-heading h1')) && !document.querySelector('.load-state')"), route);
      await evaluate(axe);
      const violations = await evaluate("axe.run({runOnly:{type:'tag',values:['wcag2a','wcag2aa','wcag21a','wcag21aa','wcag22aa']}}).then(r=>r.violations.map(v=>({id:v.id,impact:v.impact,nodes:v.nodes.map(n=>n.target)})))", true);
      audits.push({ route, violations });
    }
    await fs.writeFile(path.join(evidence, "accessibility.json"), JSON.stringify(audits, null, 2));
    assert.deepEqual(audits.flatMap((row) => row.violations), []);
    pass("Axe WCAG A/AA checks on seven authenticated routes");
  }

  assert.deepEqual(browserErrors, []);
  await fs.writeFile(path.join(evidence, "browser-results.json"), JSON.stringify({ journeys: assertionLog, workflowMs, csvInteractions, overviewPerformance }, null, 2));
  console.log("Evidence saved to", evidence);
} catch (error) {
  if (socket?.readyState === WebSocket.OPEN) {
    await shot("rehearsal-failure").catch(() => {});
    console.error("Page at failure", await evaluate("({path:location.pathname, heading:document.querySelector('h1,h2')?.textContent})").catch(() => undefined));
  }
  throw error;
} finally {
  socket?.close();
  chrome.kill();
}
