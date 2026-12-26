import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import test from "node:test";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import ts from "typescript";

const require = createRequire(import.meta.url);
function load(relative, resolve = require) {
  const source = readFileSync(new URL(relative, import.meta.url), "utf8");
  const compiled = ts.transpileModule(source, { fileName: relative, compilerOptions: { jsx: ts.JsxEmit.ReactJSX, module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const result = { exports: {} };
  new Function("module", "exports", "require", compiled)(result, result.exports, resolve);
  return result.exports;
}
const api = load("../src/app/workflows/api.ts");
const historyUi = load("../src/app/workflows/history.tsx", (name) => name === "./api" ? api : require(name));
const { formatExecutionTimestamp } = historyUi;
const ui = { exports: load("../src/app/product/ui.tsx", (name) => name === "../workflows/api" ? api : require(name)) };
const { Failure, Pages, State, Status, dateTime, elapsed, formatBytes, readLocalPreference, writeLocalPreference } = ui.exports;
const { takeSseFrames } = api;
const render = (component, props) => renderToStaticMarkup(React.createElement(component, props));

test("status labels retain meaning without color", () => {
  const markup = render(Status, { value: "failed" });
  assert.match(markup, /aria-hidden="true"/);
  assert.match(markup, />failed<\/span>/);
});

test("empty and error states communicate recovery", () => {
  assert.match(render(State, { title: "No files", description: "Upload a file", icon: React.createElement("i") }), /No files.*Upload a file/);
  assert.equal(render(Failure, { error: null }), "");
  assert.match(render(Failure, { error: new Error("Connection interrupted"), retry: () => {} }), /role="alert".*Connection interrupted.*Try again/);
});

test("paging controls describe boundaries to keyboard users", () => {
  const paging = render(Pages, { offset: 0, limit: 15, more: true, setOffset: () => {} });
  assert.match(paging, /aria-label="Pagination"/);
  assert.match(paging, /<button[^>]*disabled[^>]*>.*Previous/);
  assert.match(paging, /Page 1/);
  assert.equal(render(Pages, { offset: 0, limit: 15, more: false, setOffset: () => {} }), "");
});

test("dashboard file and execution units distinguish missing data and small values", () => {
  assert.equal(formatBytes(10 * 1024 ** 2), "10 MiB");
  assert.equal(formatBytes(1500), "1.5 KiB");
  assert.equal(elapsed(null, null), "—");
  assert.equal(elapsed("not-a-timestamp", "2026-12-11T09:00:00.000Z"), "—");
  assert.equal(elapsed("2026-12-11T09:00:00.000Z", "invalid"), "—");
  assert.equal(elapsed("2026-12-11T09:00:00.000Z", "2026-12-11T09:00:00.400Z"), "400 ms");
  assert.equal(elapsed("2026-12-11T09:00:00.000Z", "2026-12-11T09:01:41.000Z"), "1m 41s");
});


test("old API collection responses are diagnosed without masking missing records", async (context) => {
  const response = context.mock.method(globalThis, "fetch", async () => Response.json({ detail: "Not Found" }, { status: 404 }));
  for (const path of ["/workspaces/workspace-id/stats", "/templates", "/files", "/files/limits", "/executions?limit=15", "/schedules"]) {
    await assert.rejects(api.request(path), { contractMismatch: true });
  }
  await assert.rejects(api.request("/files/missing"), { contractMismatch: false });
  response.mock.mockImplementation(async () => Response.json({ detail: [{ loc: ["path", "workflow_id"], msg: "Input should be a valid UUID, invalid character: found 's' at 0", type: "uuid_parsing" }] }, { status: 422 }));
  await assert.rejects(api.request("/workflows/summaries"), (error) => {
    const markup = render(Failure, { error });
    assert.equal(error.contractMismatch, true);
    assert.match(markup, /needs a newer FlowPilot API/);
    assert.match(markup, /<details>.*Technical details.*valid UUID/);
    return true;
  });
});


test("execution event streams accept CRLF, split chunks, comments, and multiline data", () => {
  const first = takeSseFrames("event: execution\r");
  assert.deepEqual(first.events, []);
  assert.equal(first.remainder, "event: execution\r");

  const second = takeSseFrames(first.remainder + '\ndata: {"id":\r\ndata: "run-1"}\r\n\r\n: heartbeat\r\n\r\nevent: reconnect\r\ndata: {}\r\n\r\n');
  assert.deepEqual(second.events, [
    { type: "execution", data: '{"id":\n"run-1"}' },
    { type: "reconnect", data: "{}" },
  ]);
  assert.equal(second.remainder, "");
  assert.deepEqual(JSON.parse(second.events[0].data), { id: "run-1" });
});

test("execution event parser retains incomplete frames and ignores comments", () => {
  const partial = takeSseFrames(": heartbeat\n\nevent: execution\ndata: {");
  assert.deepEqual(partial.events, []);
  assert.equal(partial.remainder, "event: execution\ndata: {");

  const complete = takeSseFrames(partial.remainder + '"id":"run-2"}\n\n');
  assert.deepEqual(complete.events, [{ type: "execution", data: '{"id":"run-2"}' }]);
});

test("mobile navigation returns keyboard focus to its trigger when dismissed", () => {
  const source = readFileSync(new URL("../src/app/workflows/workspace.tsx", import.meta.url), "utf8");
  assert.match(source, /mobileToggleRef = useRef<HTMLButtonElement>\(null\)/);
  assert.match(source, /mobileCloseRef = useRef<HTMLButtonElement>\(null\)/);
  assert.match(source, /mobileCloseRef\.current\?\.focus\(\)/);
  assert.match(source, /event\.key === "Escape"[\s\S]*?mobileToggleRef\.current\?\.focus\(\)/);
  assert.match(source, /aria-expanded=\{mobileNav\}[\s\S]*?aria-controls="workspace-navigation"/);
});

test("mobile navigation is a modal drawer with a focus boundary and backdrop", () => {
  const shell = readFileSync(new URL("../src/app/workflows/workspace.tsx", import.meta.url), "utf8");
  const styles = readFileSync(new URL("../src/app/product/product.css", import.meta.url), "utf8");
  assert.match(shell, /aria-modal=\{mobileNav \? true : undefined\}/);
  assert.match(shell, /event\.key !== "Tab"[\s\S]*?event\.shiftKey && document\.activeElement === first[\s\S]*?last\.focus\(\)/);
  assert.ok(shell.includes('getClientRects().length > 0 && element.getAttribute("aria-hidden") !== "true"'));
  assert.match(shell, /document\.body\.style\.overflow = "hidden"/);
  assert.match(shell, /matchMedia\("\(min-width: 851px\)"\)[\s\S]*?setMobileNav\(false\)/);
  assert.match(shell, /document\.querySelector<HTMLAnchorElement>\("\.product-sidebar \.sidebar-brand a"\)\?\.focus\(\)/);
  assert.match(shell, /!mobileNav && \(event\.metaKey \|\| event\.ctrlKey\)/);
  assert.match(shell, /setMobileNav\(false\); setDialog\("create"\)/);
  assert.match(shell, /setMobileNav\(false\); onAcceptInvite\(\)/);
  assert.match(shell, /className="nav-backdrop"/);
  assert.match(shell, /className="nav-backdrop" tabIndex=\{-1\} aria-label="Close navigation"/);
  assert.match(styles, /\.nav-open \.product-sidebar \{ display: flex; \}/);
  assert.match(styles, /\.nav-backdrop \{ display: block; position: fixed;/);
});


test("execution history timestamps handle missing and malformed API values", () => {
  assert.equal(formatExecutionTimestamp(null), "—");
  assert.equal(formatExecutionTimestamp(""), "—");
  assert.equal(formatExecutionTimestamp("not-a-timestamp"), "—");
  assert.doesNotMatch(formatExecutionTimestamp("2026-12-24T10:00:00.000Z"), /Invalid Date/);
});

test("dashboard timestamps fall back safely for missing or malformed values", () => {
  assert.equal(dateTime(null), "—");
  assert.equal(dateTime(""), "—");
  assert.equal(dateTime("not-a-timestamp"), "—");
  assert.doesNotMatch(dateTime("2026-12-24T10:00:00.000Z"), /Invalid Date/);
});


test("getting-started preference tolerates blocked browser storage", () => {
  const descriptor = Object.getOwnPropertyDescriptor(globalThis, "window");
  try {
    Object.defineProperty(globalThis, "window", {
      configurable: true,
      value: Object.defineProperty({}, "localStorage", {
        get() { throw new Error("Storage access denied"); },
      }),
    });
    assert.equal(readLocalPreference("flowpilot-checklist-workspace"), null);
    assert.doesNotThrow(() => writeLocalPreference("flowpilot-checklist-workspace", "hidden"));
  } finally {
    if (descriptor) Object.defineProperty(globalThis, "window", descriptor);
    else delete globalThis.window;
  }
});
