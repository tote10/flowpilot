import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import fs from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const repoRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const origin = process.env.FLOWPILOT_TEST_ORIGIN;
const accountPath = process.env.FLOWPILOT_TEST_ACCOUNT;
if (!origin || !accountPath) throw new Error("Set FLOWPILOT_TEST_ORIGIN and FLOWPILOT_TEST_ACCOUNT for an isolated installation.");
const apiOrigin = process.env.FLOWPILOT_API_ORIGIN ?? new URL(origin).origin.replace(/:3000$/, ":8000");
const address = new URL(origin);
if (!["localhost", "127.0.0.1", "[::1]"].includes(address.hostname)) throw new Error("The browser rehearsal requires a loopback origin.");
const fixture = JSON.parse(await fs.readFile(accountPath, "utf8"));
const catalogSize = JSON.parse(await fs.readFile(new URL("../../examples/template-catalog.json", import.meta.url), "utf8")).length;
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
const collectionResponses = new Map();
const pendingApiRequests = new Map();
const networkFailures = [];
let pickerOpened;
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
const textTarget = (selector, text) => `[...(Array.from(document.querySelectorAll("dialog[open]")).at(-1) ?? document).querySelectorAll(${quote(selector)})].find(el => el.getClientRects().length && el.textContent.trim() === ${quote(text)})`;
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
    if (result.method === "Page.fileChooserOpened") pickerOpened = result.params.backendNodeId;
    if (result.method === "Network.requestWillBeSent") {
      const url = new URL(result.params.request.url);
      if (url.pathname.startsWith("/api/v1/")) {
        pendingApiRequests.set(result.params.requestId, `${result.params.request.method} ${url.pathname}`);
      }
    }
    if (result.method === "Network.loadingFinished") pendingApiRequests.delete(result.params.requestId);
    if (result.method === "Network.loadingFailed") {
      const request = pendingApiRequests.get(result.params.requestId);
      if (request) networkFailures.push([request, result.params.errorText]);
      pendingApiRequests.delete(result.params.requestId);
    }
    if (result.method === "Network.responseReceived") {
      const url = new URL(result.params.response.url);
      if (/^\/api\/v1\/(?:workflows\/summaries|templates|files(?:\/limits|\/raw)?|executions|schedules|workspaces\/[^/]+\/stats)$/.test(url.pathname)) {
        const route = url.pathname.replace(/(workspaces\/)[^/]+/, "$1{id}");
        const key = `${url.origin}${route}`;
        collectionResponses.set(key, [...new Set([...(collectionResponses.get(key) ?? []), result.params.response.status])]);
      }
    }
    if (result.method === "Runtime.exceptionThrown") browserErrors.push(result.params.exceptionDetails.text);
    const waiter = pending.get(result.id);
    if (!waiter) return;
    pending.delete(result.id);
    if (result.error) waiter.reject(new Error(result.error.message)); else waiter.resolve(result.result);
  };
  await call("Page.enable"); await call("Runtime.enable"); await call("DOM.enable"); await call("Network.enable");
  await call("Browser.setDownloadBehavior", { behavior: "allow", downloadPath: downloads });
  await viewport(1440, 1000); await navigate("/");
  await seen("Sign in"); await shot("01-sign-in");
  await signIn(fixture.email, fixture.password);
  if (process.env.FLOWPILOT_STUDIO_ONLY === "1") {
    await enterWorkspace(`Data studio ${Date.now().toString(36).slice(-5)}`);
    await click("Data studio", ".product-nav a");
    await seen("Input dataset");
    await until(() => evaluate("document.querySelector('.upload-area button')?.disabled === false"), "data upload ready");
    const cleanupInput = await fs.readFile(new URL("../../examples/samples/first-customer-cleanup.csv", import.meta.url), "utf8");
    await evaluate(`(() => {
      const dataTransfer = new DataTransfer();
      dataTransfer.items.add(new File([${quote(cleanupInput)}], "first-customer-cleanup.csv"));
      document.querySelector(".upload-area").dispatchEvent(new DragEvent("drop", { bubbles: true, cancelable: true, dataTransfer }));
    })()`);
    await seen("8 records · 4 columns"); await seen("Input sample preview"); await shot("first-customer-input");
    const addStudioStep = async (operation) => {
      await click("Add step");
      if (operation !== "filter") await fill("Operation", operation);
    };
    await addStudioStep("normalize"); await fill("Column", "Customer Email"); await fill("Text operation", "trim");
    await addStudioStep("normalize"); await fill("Column", "Customer Email"); await fill("Text operation", "lower");
    await addStudioStep("normalize"); await fill("Column", "Full name (preferred)"); await fill("Text operation", "trim");
    await addStudioStep("normalize"); await fill("Column", "Status"); await fill("Text operation", "trim");
    await addStudioStep("normalize"); await fill("Column", "Status"); await fill("Text operation", "lower");
    await addStudioStep("filter"); await fill("Column", "Status"); await fill("Compare as", "text"); await fill("Comparison", "eq"); await fill("Value", "active");
    await addStudioStep("filter"); await fill("Column", "Customer Email"); await fill("Compare as", "text"); await fill("Comparison", "ne"); await fill("Value", "");
    await addStudioStep("deduplicate"); await fill("Column 1", "Customer Email");
    await addStudioStep("select"); await click("Add column"); await fill("Column 2", "Full name (preferred)");
    await click("Preview result"); await seen("Processed sample preview"); await seen("Showing 4 of 4 sample results."); await seen("Sample preview processes up to 500 records from each input range and shows at most 10 processed results."); await seen("This sample used 8 input records and produced 4 results."); await shot("first-customer-preview");
    await fill("Export format", "csv"); await fill("Output filename", "first-customer-cleaned"); await fill("Reusable workflow name", "First-customer CSV cleanup");
    await click("Run and export"); await runStatus("succeeded"); await seen("first-customer-cleaned.csv");
    await click("Download");
    const cleaned = await until(async () => fs.readFile(path.join(downloads, "first-customer-cleaned.csv"), "utf8"), "first-customer CSV download");
    const cleanupExpected = (await fs.readFile(new URL("../../examples/samples/first-customer-cleanup.expected.csv", import.meta.url), "utf8")).replace(/\r?\n/g, "\r\n");
    assert.equal(cleaned, cleanupExpected);
    await shot("first-customer-result");
    pass("Customer cleanup upload, dynamic columns, preview, filters, text trimming, key deduplication, column selection and exact CSV export");
    await navigate("/workflows"); await seen("First-customer CSV cleanup");
    await click("First-customer CSV cleanup", "a strong"); await seen("First-customer CSV cleanup");
    await click("Run"); await seen("Run workflow");
    await until(() => evaluate(`Boolean(Array.from(${labelTarget("Input file")}?.options ?? []).find(option => option.text === "first-customer-cleanup.csv"))`), "saved workflow file choices");
    const cleanupFileId = await evaluate(`Array.from(${labelTarget("Input file")}?.options ?? []).find(option => option.text === "first-customer-cleanup.csv")?.value`);
    await fill("Input file", cleanupFileId); await click("Start execution"); await seen("Execution details");
    await until(() => evaluate("document.querySelector('.run-summary')?.textContent.toLowerCase().includes('succeeded')"), "saved workflow execution succeeded");
    pass("Saved cleanup workflow can be reopened and rerun with a workspace CSV");

    await click("Data studio", ".product-nav a"); await seen("Input dataset");
    await until(() => evaluate("document.querySelector('.upload-area button')?.disabled === false"), "data upload ready after saved workflow rerun");
    await evaluate(`(() => {
      const dataTransfer = new DataTransfer();
      dataTransfer.items.add(new File(["rack,magnitude,note\\nÅ,2,keep\\nB,1,skip\\n"], "studio-sample.csv"));
      document.querySelector(".upload-area").dispatchEvent(new DragEvent("drop", { bubbles: true, cancelable: true, dataTransfer }));
    })()`);
    await until(() => evaluate("document.querySelector('select option:checked')?.text === 'studio-sample.csv' || Array.from(document.querySelectorAll('select option:checked')).some(x => x.text === 'studio-sample.csv')"), "studio file selection");
    await seen("2 records · 3 columns"); await seen("Input sample preview");
    await click("Add step");
    await fill("Column", "magnitude");
    await fill("Compare as", "number");
    await fill("Comparison", "ge");
    await fill("Value", "2");
    await click("Add step"); await fill("Operation", "calculate");
    await fill("Left column", "magnitude"); await fill("Right column", "magnitude");
    await fill("New column name", "doubled");
    await click("Add step"); await fill("Operation", "sort"); await fill("Column", "doubled");
    assert.ok(await evaluate("Array.from(document.querySelector('input[placeholder=\"Find a column\"]').list.options).some(option => option.value === 'doubled')"));
    await evaluate("document.querySelector('button[aria-label=\"Move step 3 up\"]').click()"); await seen("Column “doubled” is unavailable at this step.");
    await click("Undo");
    await evaluate("document.querySelector('button[aria-label=\"Remove step 2\"]').click()"); await seen("Column “doubled” is unavailable at this step.");
    await click("Undo");
    await click("Preview result"); await seen("Showing 1 of 1 sample results."); await seen("This sample used 2 input records and produced 1 result.");
    await fill("Export format", "json");
    await shot("studio-preview");
    await click("Run and export"); await runStatus("succeeded"); await seen("processed-data.json");
    await click("Download");
    const artifact = await until(async () => fs.readFile(path.join(downloads, "processed-data.json"), "utf8"), "JSON download");
    assert.deepEqual(JSON.parse(artifact), [{ rack: "Å", magnitude: "2", note: "keep", doubled: 4 }]);
    pass("Type-aware filtering, calculated-column schema, reorder and undo, exact Unicode JSON export");

    await click("Data studio", ".product-nav a"); await seen("Input dataset");
    const smallId = await until(() => evaluate("Array.from(document.querySelectorAll('option')).find(option => option.text === 'studio-sample.csv')?.value"), "original dataset option");
    await fill("Workspace file", smallId); await seen("2 records · 3 columns");
    await click("Add step"); await fill("Column", "note");
    assert.deepEqual(await evaluate("Array.from(document.querySelector('input[placeholder=\"Find a column\"]').list.options, item => item.value)"), ["rack", "magnitude", "note"]);
    await click("Upload a dataset", "summary");
    await evaluate(`(() => {
      const rows = ["employee_id,team,months"];
      for (let index = 0; index < 100000; index++) {
        rows.push(String(index).padStart(7, "0") + "," + (index % 2 ? "Équipe A" : "Team B") + "," + index);
      }
      const dataTransfer = new DataTransfer();
      dataTransfer.items.add(new File([rows.join("\\n")], "studio-employees.csv"));
      document.querySelector(".upload-area").dispatchEvent(new DragEvent("drop", { bubbles: true, cancelable: true, dataTransfer }));
    })()`);
    await seen("100,000 records · 3 columns"); await seen("Column “note” is unavailable at this step.");
    await viewport(390, 844, true);
    assert.equal(await evaluate("document.documentElement.scrollWidth <= innerWidth"), true);
    await viewport(1440, 1000);
    const frameMs = await evaluate("new Promise(resolve => { const start = performance.now(); requestAnimationFrame(() => requestAnimationFrame(() => resolve(performance.now() - start))); })", true);
    assert.deepEqual(await evaluate("Array.from(document.querySelector('input[placeholder=\"Find a column\"]').list.options, item => item.value)"), ["employee_id", "team", "months"]);
    await fill("Column", "team");
    const suggestions = await evaluate("Array.from(Array.from(document.querySelectorAll('label')).find(label => label.textContent.startsWith('Value')).control.list.options, item => item.value)");
    assert.deepEqual(new Set(suggestions), new Set(["Équipe A", "Team B"]));
    await fill("Value", "Équipe A");
    await click("Preview result"); await seen("Showing 10 of 250 sample results."); await seen("This sample used 500 input records and produced 250 results.");
    await seen("Processing all 100,000 records.");
    await fill("Output filename", "employees-filtered");
    const started = Date.now();
    await click("Run and export"); await runStatus("succeeded"); await seen("50,000 exported records");
    const elapsedMs = Date.now() - started;
    await click("Download");
    const complete = await until(async () => fs.readFile(path.join(downloads, "employees-filtered.csv"), "utf8"), "full employee CSV");
    const expected = ["employee_id,team,months"];
    for (let index = 1; index < 100000; index += 2) expected.push(`${String(index).padStart(7, "0")},Équipe A,${index}`);
    assert.equal(complete, expected.join("\r\n") + "\r\n");
    pass(`Schema switching, distinct suggestions and exact 100,000-record run in ${elapsedMs} ms`);
    await shot("studio-large-result");
    await fs.writeFile(path.join(evidence, "studio-large.json"), JSON.stringify({ input: 100000, output: 50000, elapsedMs, frameMs, exact: true }, null, 2));

    if (process.env.FLOWPILOT_STUDIO_WORKBOOK) {
      await click("Data studio", ".product-nav a"); await seen("Input dataset");
      await until(() => evaluate("document.querySelector('.upload-area button')?.disabled === false"), "workbook upload ready");
      const workbook = (await fs.readFile(process.env.FLOWPILOT_STUDIO_WORKBOOK)).toString("base64");
      await evaluate(`(() => {
        const dataTransfer = new DataTransfer();
        dataTransfer.items.add(new File([Uint8Array.from(atob(${quote(workbook)}), character => character.charCodeAt(0))], "studio-worksheets.xlsx"));
        document.querySelector(".upload-area").dispatchEvent(new DragEvent("drop", { bubbles: true, cancelable: true, dataTransfer }));
      })()`);
      await seen("The selected dataset has no headings or records");
      await until(() => evaluate(`Array.from(${labelTarget("Worksheet")}?.options ?? []).some(option => option.value === "Orders")`), "worksheet choices after empty sheet");
      await fill("Worksheet", "Orders"); await seen("1 record · 2 columns"); await seen("Camille");
      pass("Workbook worksheet selection recovers from an empty first sheet");
    }

    await navigate("/templates/generate-pdf"); await fill("Document title", "Sample report");
    await fill("Document text", "Marker: Zürich");
    await click("Create PDF"); await runStatus("succeeded"); await seen("document.pdf");
    await shot("structured-pdf-result");
    await navigate("/templates/document-tools"); await seen("Document tools");
    const documentId = await until(() => evaluate("Array.from(document.querySelectorAll('select option')).find(option => option.text === 'document.pdf')?.value"), "generated file in document tools");
    await fill("PDF file", documentId);
    await click("Add extraction field");
    await fill("Output name", "location"); await fill("Start after", "Marker:");
    await click("Process documents"); await runStatus("succeeded"); await seen("Zürich");
    await shot("document-fields-result");
    pass("Structured PDF rendering and literal field extraction use stored files and the real worker");
    await navigate("/templates/configure-email");
    await seen("Email setup");
    await seen("SMTP credential");
    assert.equal(await evaluate("Array.from(document.querySelectorAll('button')).find(button => button.textContent.trim() === 'Run email workflow')?.disabled"), true);
    pass("Email setup requires a credential and explicit recipient confirmation");
    const recoveryId = await evaluate(`(async () => {
      const base = ${quote(apiOrigin)} + "/api/v1";
      const workspace = document.querySelector("#workspace-switcher").value;
      const headers = {"Content-Type":"application/json","X-FlowPilot-CSRF":"1","X-Workspace-Id":workspace};
      const options = {method:"POST", credentials:"include", headers};
      const item = (id,type,config) => ({id,type,config,label:id,position:{x:0,y:0}});
      const link = (source,target,branch=null) => ({source,target,branch});
      const flow = {name:"Handle a connector failure", definition:{
        nodes:[
          item("start","trigger",{}),
          item("attempt","integration",{connector:"csv.read",params:{content:"not base64"},on_error:"output"}),
          item("check","condition",{left:"{{attempt.ok}}",operator:"eq",right:true}),
          item("recover","transform",{value:"{{attempt.error}}"})
        ],
        edges:[link("start","attempt"),link("attempt","check"),link("check","recover","false")],
      }};
      const created = await fetch(base+"/workflows",{...options,body:JSON.stringify(flow)});
      if (!created.ok) throw Error("Recovery fixture workflow was rejected");
      const workflow = await created.json();
      const response = await fetch(base+"/workflows/"+workflow.id+"/run",{...options,body:"{}"});
      if (!response.ok) throw Error("Recovery fixture execution was rejected");
      return (await response.json()).id;
    })()`, true);
    await navigate(`/executions/${recoveryId}`);
    await runStatus("succeeded");
    await until(() => evaluate("Boolean(document.querySelector('.product-status-handled'))"), "handled step");
    await evaluate("document.querySelector('.product-status-handled').closest('details').open = true");
    await seen("File content must be valid base64");
    pass("A local connector failure is recorded as handled and follows the recovery branch");
    assert.deepEqual(browserErrors, []);
    await fs.writeFile(path.join(evidence, "next-phase-browser.json"), JSON.stringify({ journeys: assertionLog, responses: Object.fromEntries(collectionResponses) }, null, 2));
  } else if (process.env.FLOWPILOT_UPLOAD_PROGRESS_ONLY === "1") {
    await enterWorkspace(`Upload progress ${Date.now().toString(36).slice(-4)}`);
    await click("Files", ".product-nav a"); await seen("Workspace files");
    await until(() => evaluate("document.querySelector('.upload-area button')?.disabled === false"), "upload control ready");
    await call("Network.emulateNetworkConditions", { offline: false, latency: 35, downloadThroughput: -1, uploadThroughput: 256 * 1024 });
    try {
      await evaluate(`(() => {
        const dataTransfer = new DataTransfer();
        dataTransfer.items.add(new File(["a,b\\n" + "1,2\\n".repeat(262144)], "upload-progress.csv"));
        document.querySelector(".upload-area").dispatchEvent(new DragEvent("drop", { bubbles: true, cancelable: true, dataTransfer }));
      })()`);
      const progress = await until(() => evaluate("(() => { const value = document.querySelector('progress')?.value;return value > 0 && value < 100 ? value : false; })()"), "intermediate XHR upload progress");
      await shot("22-upload-progress");
      await seen("Uploaded upload-progress.csv.");
      await until(() => evaluate("Boolean(document.querySelector('.product-table tbody tr'))"), "stored file in workspace listing");
      await fs.writeFile(path.join(evidence, "upload-progress.json"), JSON.stringify({ progress, response: Object.fromEntries(collectionResponses) }, null, 2));
      pass(`Throttled local upload emitted real progress at ${progress}% and persisted in Files`);
    } finally {
      await call("Network.emulateNetworkConditions", { offline: false, latency: 0, downloadThroughput: -1, uploadThroughput: -1 });
    }
  } else {
  const tag = Date.now().toString(36);
  const workspaceName = `Harbor Operations ${tag.slice(-4)}`;
  const processingWorkspace = `Harbor Processing ${tag.slice(-4)}`;
  await enterWorkspace(workspaceName);
  await seen("Run your first automation"); await shot("20-overview-empty");
  const ownerWorkspace = await evaluate("document.querySelector('#workspace-switcher').value");
  await click("Team", ".product-nav a");
  const email = `operator-${tag}@example.test`;
  const password = `Synthetic-password-${tag}-2026!`;
  await click("Invite member"); await fill("Email", email); await fill("Role", "viewer"); await click("Invite");
  const invitation = await until(() => evaluate(`${labelTarget("Invitation link")}?.value`), "generated invitation");
  await signOut();
  await navigate(invitation); await seen("Accept workspace invitation"); await fill("Password", password); await click("Accept invitation");
  await until(() => evaluate("Boolean(document.querySelector('.product-shell'))"), "invited account shell");
  await navigate("/"); await seen("Workspace overview");
  assert.equal(await evaluate("document.querySelector('#workspace-switcher').value"), ownerWorkspace);
  assert.equal(await evaluate("Boolean(document.querySelector('.product-nav a[href=\"/credentials\"]'))"), false);
  await enterWorkspace(processingWorkspace);
  const workspace = await evaluate("document.querySelector('#workspace-switcher').value");
  assert.notEqual(workspace, ownerWorkspace);
  pass("Desktop sign-in, invitation-based account creation, viewer permissions and new workspace");

  const guidedStart = interactions;
  await click("Templates", ".product-nav a"); await seen("Template library");
  await until(() => evaluate(`document.querySelectorAll('.template-card').length === ${catalogSize + 2}`), "catalog templates and two document tasks");
  await shot("02-template-library");
  if (process.env.FLOWPILOT_VERIFY_LOCAL_DETAILS === "1") {
  const templatesOk = await evaluate(`(async () => {
    const api = ${quote(apiOrigin)} + "/api/v1";
    const catalog = await fetch(api + "/templates", {credentials:"include"}).then(r => r.json());
    const results = await Promise.all(catalog.map(async item => {
      const response = await fetch(api + "/templates/" + item.id, {credentials:"include"});
      return response.ok && !!(await response.json()).workflow;
    }));
    return catalog.length === ${catalogSize} && results.every(Boolean);
  })()`, true);
  assert.equal(templatesOk, true);
  pass("All live template detail endpoints return a real workflow");
  }
  await typeSelected('input[aria-label="Search templates"]', "customer csv"); await click("Clean a customer CSV", ".template-card h2");
  await seen("Set up this automation");
  await until(() => evaluate("document.querySelector('.upload-area button')?.disabled === false"), "upload limits loaded");
  await call("Page.setInterceptFileChooserDialog", { enabled: true });
  await evaluate("document.querySelector('.upload-area button').scrollIntoView({block:'center'})");
  const picker = await evaluate("(() => {const r=document.querySelector('.upload-area button').getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2};})()");
  await call("Input.dispatchMouseEvent", { ...picker, type: "mousePressed", button: "left", clickCount: 1 });
  await call("Input.dispatchMouseEvent", { ...picker, type: "mouseReleased", button: "left", clickCount: 1 });
  const backendNodeId = await until(() => pickerOpened, "native file chooser event");
  await call("DOM.setFileInputFiles", { backendNodeId, files: [path.join(repoRoot, "examples/samples/customers.csv")] });
  await call("Page.setInterceptFileChooserDialog", { enabled: false });
  interactions += 1;
  await seen("Uploaded customers.csv."); await seen("Detected 3 columns and 3 records"); await seen("retaining the first record"); await shot("03-guided-csv");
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

  const customCsv = path.join(scratch, "custom-key-customers.csv");
  await fs.writeFile(customCsv, "client_code,display name,lifecycle\nA-1,First active, active \nB-2,Bob,active\nA-1, Last active ,active\nC-3,Inactive,inactive\n");
  const customInput = await until(async () => {
    const root = (await call("DOM.getDocument")).root.nodeId;
    return (await call("DOM.querySelector", { nodeId: root, selector: ".upload-area input[type=file]" })).nodeId;
  }, "custom CSV file input");
  await call("DOM.setFileInputFiles", { nodeId: customInput, files: [customCsv] });
  await seen("Uploaded custom-key-customers.csv."); await seen("Detected 3 columns and 4 records");
  await fill("Customer matching key", "client_code"); await fill("Keep which matching record?", "last");
  await evaluate(`(() => { const label = [...document.querySelectorAll("label.check-field")].find(item => item.textContent.includes("Filter rows using a column and value")); label.querySelector("input").click(); })()`);
  await fill("Filter column", "lifecycle"); await fill("Filter value", "active");
  assert.equal(await evaluate("document.querySelector('button.primary')?.disabled"), false);
  await click("Run automation"); await runStatus("succeeded"); await seen("clean-customers.csv");
  await click("Download");
  const customDownload = await until(async () => (await fs.readdir(downloads)).filter((name) => name.startsWith("clean-customers")).sort().at(-1), "custom-key CSV download");
  assert.equal(await fs.readFile(path.join(downloads, customDownload), "utf8"), "client_code,display name\r\nB-2,Bob\r\nA-1,Last active\r\n");
  pass("Detected non-email key, configurable status filter and keep-last dedup export exact rows");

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
  await typeSelected('input[aria-label="Workflow name"]', "Validate customer orders");
  await click("Save draft");
  await click("Publish draft");
  await click("Version history");
  await seen("Version 2");
  await click("Version history");
  await click("Run"); await click("Start execution");
  await seen("Execution details");
  await until(() => evaluate("Boolean(document.querySelector('.run-details .status-succeeded'))"), "editor execution succeeded");
  pass("Technical workflow creation with node library, undo/redo, accessible connection and saved execution");

  await click("Schedules", ".product-nav a");
  await click("Add schedule");
  await typeSelected('input[aria-label="Find a workflow to schedule"]', "Validate customer orders");
  await click("Validate customer orders", ".activity-row strong");
  await until(() => evaluate(`location.pathname.endsWith(${quote(built)})`), "schedule route for chosen workflow");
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
  await navigate("/templates/process-invoice"); await seen("Set up this automation");
  await click("Use sample file"); await until(() => evaluate("document.querySelector('select[required]')?.value"), "selected invoice sample");
  await click("Run automation"); await runStatus("succeeded");
  pass("PDF text and invoice extraction with built-in samples");

  await navigate("/templates/invoice-summary"); await seen("Set up this automation");
  await click("Use sample file"); await until(() => evaluate("document.querySelector('select[required]')?.value"), "selected invoice summary sample");
  await click("Run automation"); await runStatus("succeeded"); await seen("invoice-summary.pdf");
  pass("Sample invoice produces a downloadable PDF summary");

  await navigate("/templates/extract-email"); await seen("Set up this automation");
  await click("Use sample file"); await until(() => evaluate("document.querySelector('select[required]')?.value"), "selected EML sample");
  await click("Run automation"); await runStatus("succeeded");
  await evaluate(`Array.from(document.querySelectorAll("details")).find(step => step.querySelector("pre")?.textContent.includes('"subject"')).open = true`);
  await seen("Customer export"); await seen("customers.csv");
  pass("Email file extraction shows the subject and stored attachment");

  if (process.env.FLOWPILOT_SKIP_OCR !== "1") {
    await navigate("/templates/process-scanned-invoice"); await seen("Set up this automation");
    await click("Use sample file"); await until(() => evaluate("document.querySelector('select[required]')?.value"), "selected scanned sample");
    await click("Run automation"); await runStatus("succeeded");
    await navigate("/templates/scan-pdf"); await seen("Read scanned PDF text");
    await until(() => evaluate("Array.from(document.querySelectorAll('select option')).some(option => option.text === 'scanned-invoice.pdf')"), "OCR file choice");
    const scannedId = await evaluate("Array.from(document.querySelectorAll('select option')).find(option => option.text === 'scanned-invoice.pdf').value");
    await fill("Choose a workspace file", scannedId); await click("Read page"); await runStatus("succeeded");
    pass("Scanned invoice and direct OCR extraction");
  }

  await navigate("/templates/generate-pdf"); await fill("Document title", "Customer report"); await fill("Document text", "Report for Zoë and João. Total €25."); await click("Create PDF"); await runStatus("succeeded");
  await seen("document.pdf");
  pass("Guided PDF artifact generation");
  await navigate("/templates/clean-csv"); await seen("Set up this automation");
  const malformed = path.join(scratch, "malformed.csv");
  await fs.writeFile(malformed, 'email,name,status\n"unclosed quote');
  await until(() => evaluate("document.querySelector('.upload-area button')?.disabled === false"), "error-case upload ready");
  const root = (await call("DOM.getDocument")).root.nodeId;
  const upload = await until(async () => (await call("DOM.querySelector", { nodeId: root, selector: ".upload-area input[type=file]" })).nodeId, "error-case file input");
  await call("DOM.setFileInputFiles", { nodeId: upload, files: [malformed] }); await seen("Uploaded malformed.csv.");
  await seen("FlowPilot could not use these values");
  assert.equal(await evaluate("document.querySelector('button.primary')?.disabled"), true);
  await shot("07-csv-profile-error");
  pass("Malformed CSV is blocked during profile inspection with an actionable error");

  await navigate("/"); await seen("Workspace overview"); await seen("Upcoming schedules"); await shot("08-overview-desktop");
  await click("Files", ".product-nav a"); await seen("Workspace files"); await seen("clean-customers.csv"); await shot("09-files");
  await until(() => evaluate("document.querySelector('.upload-area button')?.disabled === false"), "file drop ready");
  await evaluate(`(() => {const dataTransfer=new DataTransfer(); dataTransfer.items.add(new File(["a,b\\n1,2\\n"],"drag-drop.csv")); document.querySelector(".upload-area").dispatchEvent(new DragEvent("drop",{bubbles:true,cancelable:true,dataTransfer}));})()`);
  await seen("Uploaded drag-drop.csv.");
  await typeSelected('input[aria-label="Search files"]', "drag-drop");
  await seen("drag-drop.csv");
  await until(() => evaluate("document.querySelectorAll('.product-table tbody tr').length === 1"), "filtered file row");
  await click("Download");
  assert.equal(await until(async () => (await fs.readFile(path.join(downloads, "drag-drop.csv"), "utf8")) || false, "downloaded dropped file"), "a,b\n1,2\n");
  await typeSelected('input[aria-label="Search files"]', "");
  pass("Files drop, search and byte-exact download in the active workspace");
  await chooseWorkspace(workspaceName);
  await click("Files", ".product-nav a"); await seen("No files yet");
  assert.equal(await evaluate("document.body.innerText.includes('clean-customers.csv')"), false);
  await chooseWorkspace(processingWorkspace); await click("Files", ".product-nav a"); await seen("clean-customers.csv");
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
  await navigate("/settings"); await click("Audit history"); await seen("Workspace changes and security activity"); await click("API keys");
  await fill("Key name", "Rehearsal reporting key");
  await click("View workflows", "label.check-field");
  await click("Issue key"); await seen("Copy this key now");
  assert.ok(await evaluate(`${labelTarget("Copy this key now")}?.value.length > 24`));
  await click("Hide key");
  assert.equal(await evaluate(`Boolean(${labelTarget("Copy this key now")})`), false);
  await click("Revoke"); await until(() => evaluate("!Array.from(document.querySelectorAll('.member-list strong')).some(item => item.textContent === 'Rehearsal reporting key')"), "revoked API key");
  await shot("19-settings");
  await click("Help & documentation");
  await seen("Understand workflows and schedules");
  await click("Troubleshoot a failed run", "summary");
  await seen("Review executions");
  await shot("21-help");
  await evaluate("document.querySelector('dialog[open] [aria-label=\"Close dialog\"]').click()");
  pass("Scoped API key issued once and revoked from Settings");

  await navigate("/");
  await viewport(1366, 768); await seen("Workspace overview"); assert.equal(await evaluate("document.documentElement.scrollWidth <= innerWidth"), true);
  await shot("13-overview-laptop");
  await viewport(820, 1180); assert.equal(await evaluate("document.documentElement.scrollWidth <= innerWidth"), true);
  await shot("14-overview-tablet");
  await viewport(390, 844, true);
  await until(() => evaluate("Boolean(document.querySelector('button[aria-label=\"Open navigation\"]'))"), "mobile menu");
  await evaluate("document.querySelector('button[aria-label=\"Open navigation\"]').click()");
  await until(() => evaluate("document.activeElement.getAttribute('aria-label') === 'Close workspace menu'"), "mobile drawer initial focus");
  assert.equal(await evaluate("document.body.style.overflow"), "hidden");
  await evaluate("document.querySelector('.nav-backdrop').click()");
  assert.equal(await evaluate("document.activeElement.getAttribute('aria-label')"), "Open navigation");
  await until(() => evaluate("document.body.style.overflow !== \"hidden\""), "mobile scroll unlock");
  await evaluate("document.querySelector('button[aria-label=\"Open navigation\"]').click()");
  await until(() => evaluate("document.activeElement.getAttribute('aria-label') === 'Close workspace menu'"), "mobile drawer reopens for keyboard test");
  await evaluate("(() => { const menu = document.querySelector('#workspace-navigation .account-menu'); menu.open = true; menu.querySelector('.account-popover button:last-of-type').focus(); })()");
  await key("Tab", { code: "Tab", windowsVirtualKeyCode: 9 });
  assert.equal(await evaluate("document.activeElement === document.querySelector('#workspace-navigation a')"), true);
  await key("Escape", { code: "Escape", windowsVirtualKeyCode: 27 });
  assert.equal(await evaluate("document.activeElement.getAttribute('aria-label')"), "Open navigation");
  await evaluate("document.querySelector('button[aria-label=\"Open navigation\"]').click()");
  await until(() => evaluate("document.activeElement.getAttribute('aria-label') === 'Close workspace menu'"), "mobile drawer opens before desktop resize");
  await viewport(1440, 1000);
  await until(() => evaluate("!document.querySelector('#workspace-navigation').hasAttribute('aria-modal')"), "drawer closes at desktop width");
  await until(() => evaluate("document.activeElement === document.querySelector('#workspace-navigation a')"), "desktop focus restoration");
  await until(() => evaluate("document.body.style.overflow !== 'hidden'"), "desktop scroll unlock");
  await viewport(390, 844, true);
  await evaluate("document.querySelector('button[aria-label=\"Open navigation\"]').click()");
  await until(() => evaluate("document.activeElement.getAttribute('aria-label') === 'Close workspace menu'"), "mobile drawer opens before navigation");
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
  for (const route of ["workflows/summaries", "templates", "files", "files/limits", "files/raw", "executions", "schedules", "workspaces/{id}/stats"]) {
    const matches = [...collectionResponses].filter(([path]) => path.endsWith(`/api/v1/${route}`));
    assert.ok(matches.length, `Browser never reached ${route}`);
    assert.ok(matches.every(([, statuses]) => statuses.every((status) => [200, 201].includes(status))), JSON.stringify(matches));
  }
  await fs.writeFile(path.join(evidence, "network-status.json"), JSON.stringify(Object.fromEntries(collectionResponses), null, 2));
  await fs.writeFile(path.join(evidence, "browser-results.json"), JSON.stringify({ journeys: assertionLog, workflowMs, csvInteractions, overviewPerformance }, null, 2));
  console.log("Evidence saved to", evidence);
  }
} catch (error) {
  if (socket?.readyState === WebSocket.OPEN) {
    await shot("rehearsal-failure").catch(() => {});
    console.error("Page at failure", await evaluate("({path:location.pathname, heading:document.querySelector('h1,h2')?.textContent})").catch(() => undefined));
    if (networkFailures.length) console.error("Recent API transport failures", networkFailures.slice(-8));
  }
  throw error;
} finally {
  socket?.close();
  chrome.kill();
}
