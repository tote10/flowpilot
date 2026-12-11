"use client";

import { useQuery } from "@tanstack/react-query";
import { useId, useState } from "react";
import { type Json } from "../workflows/api";
import { catalogApi, productApi, type Schema } from "./api";
import { Failure, human } from "./ui";

function record(value: Json | undefined): Record<string, Json> {
  return value && typeof value === "object" && !Array.isArray(value) ? value : {};
}

export type ReferenceSource = { id: string; label: string; connector?: string; capturesError?: boolean };

export function upstreamIds(node: string, edges: { source: string; target: string }[]): Set<string> {
  const visited = new Set<string>();
  const pending = [node];
  while (pending.length) {
    const target = pending.pop()!;
    for (const edge of edges) if (edge.target === target && !visited.has(edge.source)) {
      visited.add(edge.source);
      pending.push(edge.source);
    }
  }
  visited.delete(node);
  return visited;
}

export function IntegrationFields({ workspace, canListCredentials, source, onChange, references }: { workspace: string; canListCredentials: boolean; source: string; onChange: (source: string) => void; references: ReferenceSource[] }) {
  const catalog = useQuery({ queryKey: ["connectors"], queryFn: catalogApi.connectors, staleTime: 300_000 });
  const api = productApi(workspace);
  const [advanced, setAdvanced] = useState(false);
  const id = useId();
  let config: Record<string, Json> = {};
  let invalid = false;
  try { config = record(JSON.parse(source)); } catch { invalid = true; }
  const connector = catalog.data?.find((item) => item.key === config.connector);
  const credentials = useQuery({ queryKey: ["connector-credentials", workspace, connector?.credential_kind], queryFn: () => api.credentials(connector?.credential_kind ?? undefined), enabled: !!connector?.credential_kind && canListCredentials });
  const files = useQuery({ queryKey: ["files", workspace], queryFn: api.files, enabled: !!(connector?.config_schema.properties?.file_id || connector?.config_schema.properties?.logo_file_id) });
  const choices = [{ value: "{{input}}", label: "Workflow input" }, ...references.flatMap((reference) => {
    const source = catalog.data?.find((item) => item.key === reference.connector);
    const fields = Object.keys(source?.output_schema.properties ?? {});
    if (reference.capturesError) return ["ok", "value", "error", ...fields.map((field) => `value.${field}`)].map((field) => ({ value: `{{${reference.id}.${field}}}`, label: `${reference.label} · ${human(field)}` }));
    return [
      { value: `{{${reference.id}}}`, label: `${reference.label} · all output` },
      ...fields.filter((field) => /^[a-zA-Z_][a-zA-Z0-9_-]*$/.test(field)).map((field) => ({ value: `{{${reference.id}.${field}}}`, label: `${reference.label} · ${human(field)}` })),
    ];
  })];
  const values = record(config.params);
  function update(patch: Record<string, Json>) { onChange(JSON.stringify({ ...config, ...patch }, null, 2)); }
  function parameter(key: string, value: Json | undefined) {
    const next = { ...values };
    if (value === undefined) delete next[key]; else next[key] = value;
    update({ params: next });
  }
  return <>
    <label className="field">Integration action<select value={typeof config.connector === "string" ? config.connector : ""} onChange={(event) => {
      if (event.target.value && window.confirm("Change the integration action? Its current configuration will be replaced.")) onChange(JSON.stringify({ connector: event.target.value, params: {}, retries: 0 }, null, 2));
    }}><option value="">Choose an action</option>{catalog.data?.map((item) => <option key={item.key} value={item.key}>{human(item.key)}</option>)}</select></label>
    <Failure error={catalog.error || credentials.error || files.error} />
    {connector && !invalid && <>
      {connector.credential_kind && (canListCredentials ? <label className="field">Credential<select value={typeof config.credential_id === "string" ? config.credential_id : ""} onChange={(event) => update({ credential_id: event.target.value || null })}><option value="">Choose a credential</option>{typeof config.credential_id === "string" && config.credential_id && !credentials.data?.some((item) => item.id === config.credential_id) && <option value={config.credential_id}>Current credential</option>}{credentials.data?.map((item) => <option value={item.id} key={item.id}>{item.name}</option>)}</select></label> : <p className="hint">An administrator can select a {human(connector.credential_kind)} credential. Existing credentials are retained.</p>)}
      <datalist id={id}>{choices.map(({ value, label }) => <option key={value} value={value}>{label}</option>)}</datalist>
      {Object.entries(connector.config_schema.properties ?? {}).map(([key, schema]) => <div key={key}>
        <ValueField name={key} definitions={connector.config_schema.$defs} schema={schema} value={values[key]} required={connector.config_schema.required?.includes(key)} expressions={id} update={(value) => parameter(key, value)} />
        <label className="field mapping-selector">Use a value from an earlier step for {human(key).toLowerCase()}<select value={typeof values[key] === "string" && choices.some((option) => option.value === values[key]) ? String(values[key]) : ""} onChange={(event) => parameter(key, event.target.value || undefined)}><option value="">Enter a value directly</option>{choices.map((choice) => <option key={choice.value} value={choice.value}>{choice.label}</option>)}</select></label>
        {["file_id", "logo_file_id"].includes(key) && <label className="field">Select a stored file<select value={typeof values[key] === "string" && files.data?.some((file) => file.id === values[key]) ? values[key] : ""} onChange={(event) => { if (event.target.value) parameter(key, event.target.value); }}><option value="">Choose a file</option>{files.data?.map((file) => <option value={file.id} key={file.id}>{file.filename}</option>)}</select></label>}
      </div>)}
      <label className="field">Retries<select value={String(config.retries ?? 0)} onChange={(event) => update({ retries: Number(event.target.value) })}>{[0, 1, 2, 3].map((value) => <option key={value}>{value}</option>)}</select></label>
      <label className="field">On error<select value={String(config.on_error ?? "stop")} onChange={(event) => update({ on_error: event.target.value })}><option value="stop">Stop the workflow</option><option value="output">Expose result for a recovery branch</option></select></label>
      {config.on_error === "output" && <p className="hint">Connect a condition that checks this step’s ok output. Successful data is in value.</p>}
    </>}
    <button type="button" className="button secondary" aria-expanded={advanced || invalid} onClick={() => setAdvanced(!advanced)}>{advanced ? "Hide advanced JSON" : "Edit advanced JSON"}</button>
    {(advanced || invalid) && <label className="field">Configuration JSON<textarea rows={9} value={source} onChange={(event) => onChange(event.target.value)} spellCheck={false} /></label>}
  </>;
}

function resolved(schema: Schema, definitions: Record<string, Schema>): Schema {
  const key = schema.$ref?.startsWith("#/$defs/") ? schema.$ref.slice(8) : undefined;
  if (key && definitions[key]) return definitions[key];
  return schema;
}

function shape(schema: Schema, definitions: Record<string, Schema>): Schema {
  const direct = resolved(schema, definitions);
  return direct.anyOf?.map((item) => resolved(item, definitions)).find((item) => item.type && item.type !== "null") ?? direct;
}

function defaultValue(schema: Schema, definitions: Record<string, Schema>, depth = 0): Json {
  if (depth >= 5) return null;
  const model = shape(schema, definitions);
  if (model.const !== undefined) return model.const;
  if (model.default !== undefined && model.default !== null) return model.default;
  if (model.oneOf?.length) return defaultValue(model.oneOf[0], definitions, depth + 1);
  if (model.enum?.length) return model.enum[0];
  if (model.type === "array") return [];
  if (model.type === "object") return Object.fromEntries(
    Object.entries(model.properties ?? {}).filter(([name, field]) => model.required?.includes(name) || field.const !== undefined).map(([name, field]) => [name, defaultValue(field, definitions, depth + 1)])
  );
  if (model.type === "boolean") return false;
  if (["number", "integer"].includes(model.type ?? "")) return model.minimum ?? 0;
  return "";
}

function StructuredInput({ name, schema, value, definitions, update, depth = 0 }: { name: string; schema: Schema; value: Json | undefined; definitions: Record<string, Schema>; update: (value: Json) => void; depth?: number }) {
  const model = shape(schema, definitions);
  if (depth >= 5 || typeof value === "string" && value.startsWith("{{")) return <label className="field">{name}<input value={typeof value === "string" ? value : JSON.stringify(value ?? "")} onChange={(event) => update(event.target.value)} /></label>;
  if (model.oneOf?.length) {
    const options = model.oneOf.map((item) => resolved(item, definitions));
    const current = record(value);
    const active = Math.max(0, options.findIndex((option) => Object.entries(option.properties ?? {}).some(([key, field]) => field.const !== undefined && current[key] === field.const)));
    return <fieldset className="studio-condition"><legend>{name}</legend>
      <label className="field">Configuration type<select value={active} onChange={(event) => update(defaultValue(options[Number(event.target.value)], definitions))}>{options.map((option, index) => <option key={index} value={index}>{option.title ?? `Option ${index + 1}`}</option>)}</select></label>
      <StructuredInput name="Options" schema={options[active]} value={value} definitions={definitions} update={update} depth={depth + 1} />
    </fieldset>;
  }
  if (model.type === "object" && model.properties) {
    const values = record(value);
    return <fieldset className="studio-condition"><legend>{name}</legend>{Object.entries(model.properties).filter(([, field]) => field.const === undefined).map(([key, field]) => <StructuredInput key={key} name={human(key)} schema={field} value={values[key]} definitions={definitions} update={(next) => update({ ...values, [key]: next })} depth={depth + 1} />)}</fieldset>;
  }
  if (model.type === "array" && model.items) {
    const items = Array.isArray(value) ? value : [];
    const itemSchema = model.items;
    return <fieldset className="studio-condition"><legend>{name}</legend>{items.map((item, index) => <div className="studio-condition-row" key={index}><StructuredInput name={`Item ${index + 1}`} schema={itemSchema} value={item} definitions={definitions} depth={depth + 1} update={(next) => update(items.map((entry, position) => position === index ? next : entry))} /><button type="button" className="button secondary" onClick={() => update(items.filter((_, position) => index !== position))}>Remove item {index + 1}</button></div>)}
      <button type="button" className="button secondary" disabled={items.length >= Math.min(model.maxItems ?? 100, 100)} onClick={() => update([...items, defaultValue(itemSchema, definitions)])}>Add item</button>
    </fieldset>;
  }
  if (model.enum?.length) return <label className="field">{name}<select value={JSON.stringify(value ?? model.default ?? model.enum[0])} onChange={(event) => update(JSON.parse(event.target.value) as Json)}>{model.enum.map((item) => <option key={JSON.stringify(item)} value={JSON.stringify(item)}>{String(item)}</option>)}</select></label>;
  if (model.type === "boolean") return <label className="check-field"><input type="checkbox" checked={Boolean(value ?? model.default)} onChange={(event) => update(event.target.checked)} /> {name}</label>;
  const numeric = model.type === "integer" || model.type === "number";
  return <label className="field">{name}<input type={numeric ? "number" : "text"} value={String(value ?? "")} onChange={(event) => update(numeric && event.target.value !== "" ? Number(event.target.value) : event.target.value)} /></label>;
}

function ValueField({ name, schema, value, required, expressions, definitions = {}, update }: { name: string; schema: Schema; definitions?: Record<string, Schema>; value: Json | undefined; required?: boolean; expressions: string; update: (value: Json | undefined) => void }) {
  const base = shape(schema, definitions);
  const [raw, setRaw] = useState<string | null>(null);
  const complex = base.type === "array" || base.type === "object" || !base.type;
  const isReference = typeof value === "string" && value.startsWith("{{");
  const label = <>{human(name)}{required ? " *" : ""}</>;
  if (base.enum?.length && !isReference) return <label className="field">{label}<select value={value === undefined ? "" : JSON.stringify(value)} onChange={(event) => update(event.target.value ? JSON.parse(event.target.value) : undefined)}><option value="">Use default</option>{base.enum.map((item) => <option key={JSON.stringify(item)} value={JSON.stringify(item)}>{String(item)}</option>)}</select></label>;
  if (base.type === "boolean" && !isReference) return <label className="field">{label}<select value={typeof value === "boolean" ? String(value) : ""} onChange={(event) => update(event.target.value ? event.target.value === "true" : undefined)}><option value="">Use default</option><option value="true">Yes</option><option value="false">No</option></select></label>;
  if (base.type === "array" && base.items?.type === "string" && !isReference) return <label className="field">{label}<textarea rows={3} placeholder="One value per line" defaultValue={Array.isArray(value) ? value.join("\n") : ""} onBlur={(event) => update(event.target.value.split("\n").map((line) => line.trim()).filter(Boolean))} /></label>;
  if (!isReference && (base.type === "array" && base.items || base.type === "object" && base.properties || base.oneOf?.length)) return <details><summary>Configure {human(name).toLowerCase()}</summary><StructuredInput name={human(name)} schema={base} value={value} definitions={definitions} update={update} /></details>;
  if (complex) return <label className="field">{label}<input list={expressions} placeholder="Reference or JSON value" value={raw ?? (isReference ? value : value === undefined ? "" : JSON.stringify(value))} aria-invalid={raw !== null} onChange={(event) => {
    const text = event.target.value;
    if (!text || /^\{\{.+\}\}$/.test(text)) { setRaw(null); update(text || undefined); return; }
    try { update(JSON.parse(text) as Json); setRaw(null); return; } catch { setRaw(text); }
  }} />{raw !== null && <small>Enter valid JSON or a complete reference.</small>}</label>;
  return <label className="field">{label}<input list={expressions} value={value === undefined || value === null ? "" : String(value)} placeholder={required ? "Required" : schema.default === undefined || schema.default === null ? undefined : String(schema.default)} onChange={(event) => {
    const text = event.target.value;
    const number = Number(text);
    update(!text ? undefined : ["number", "integer"].includes(base.type ?? "") && Number.isFinite(number) ? number : text);
  }} />{schema.description && <small>{schema.description}</small>}</label>;
}
