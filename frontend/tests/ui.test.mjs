import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import test from "node:test";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import ts from "typescript";

const require = createRequire(import.meta.url);
const source = readFileSync(new URL("../src/app/product/ui.tsx", import.meta.url), "utf8");
const compiled = ts.transpileModule(source, { compilerOptions: { jsx: ts.JsxEmit.ReactJSX, module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const ui = { exports: {} };
new Function("module", "exports", "require", compiled)(ui, ui.exports, require);
const { Failure, Pages, State, Status, elapsed, formatBytes } = ui.exports;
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
  assert.equal(elapsed("2026-12-11T09:00:00.000Z", "2026-12-11T09:00:00.400Z"), "400 ms");
  assert.equal(elapsed("2026-12-11T09:00:00.000Z", "2026-12-11T09:01:41.000Z"), "1m 41s");
});
