"use client";

import { useQuery } from "@tanstack/react-query";
import { useId, useState } from "react";
import { type Json } from "../workflows/api";
import { catalogApi, productApi, type Schema } from "./api";
import { Failure, human } from "./ui";

function record(value: Json | undefined): Record<string, Json> {
  return value && typeof value === "object" && !Array.isArray(value) ? value : {};
}

export type ReferenceSource = { id: string; label: string; connector?: string };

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
        <ValueField name={key} schema={schema} value={values[key]} required={connector.config_schema.required?.includes(key)} expressions={id} update={(value) => parameter(key, value)} />
        <label className="field mapping-selector">Use a value from an earlier step for {human(key).toLowerCase()}<select value={typeof values[key] === "string" && choices.some((option) => option.value === values[key]) ? String(values[key]) : ""} onChange={(event) => parameter(key, event.target.value || undefined)}><option value="">Enter a value directly</option>{choices.map((choice) => <option key={choice.value} value={choice.value}>{choice.label}</option>)}</select></label>
        {["file_id", "logo_file_id"].includes(key) && <label className="field">Select a stored file<select value={typeof values[key] === "string" && files.data?.some((file) => file.id === values[key]) ? values[key] : ""} onChange={(event) => { if (event.target.value) parameter(key, event.target.value); }}><option value="">Choose a file</option>{files.data?.map((file) => <option value={file.id} key={file.id}>{file.filename}</option>)}</select></label>}
      </div>)}
      <label className="field">Retries<select value={String(config.retries ?? 0)} onChange={(event) => update({ retries: Number(event.target.value) })}>{[0, 1, 2, 3].map((value) => <option key={value}>{value}</option>)}</select></label>
    </>}
    <button type="button" className="button secondary" aria-expanded={advanced || invalid} onClick={() => setAdvanced(!advanced)}>{advanced ? "Hide advanced JSON" : "Edit advanced JSON"}</button>
    {(advanced || invalid) && <label className="field">Configuration JSON<textarea rows={9} value={source} onChange={(event) => onChange(event.target.value)} spellCheck={false} /></label>}
  </>;
}

function ValueField({ name, schema, value, required, expressions, update }: { name: string; schema: Schema; value: Json | undefined; required?: boolean; expressions: string; update: (value: Json | undefined) => void }) {
  const base = schema.type ? schema : schema.anyOf?.find((item) => item.type && item.type !== "null") ?? schema;
  const [raw, setRaw] = useState<string | null>(null);
  const complex = base.type === "array" || base.type === "object" || !base.type;
  const isReference = typeof value === "string" && value.startsWith("{{");
  const label = <>{human(name)}{required ? " *" : ""}</>;
  if (base.enum?.length && !isReference) return <label className="field">{label}<select value={value === undefined ? "" : JSON.stringify(value)} onChange={(event) => update(event.target.value ? JSON.parse(event.target.value) : undefined)}><option value="">Use default</option>{base.enum.map((item) => <option key={JSON.stringify(item)} value={JSON.stringify(item)}>{String(item)}</option>)}</select></label>;
  if (base.type === "boolean" && !isReference) return <label className="field">{label}<select value={typeof value === "boolean" ? String(value) : ""} onChange={(event) => update(event.target.value ? event.target.value === "true" : undefined)}><option value="">Use default</option><option value="true">Yes</option><option value="false">No</option></select></label>;
  if (base.type === "array" && base.items?.type === "string" && !isReference) return <label className="field">{label}<textarea rows={3} placeholder="One value per line" defaultValue={Array.isArray(value) ? value.join("\n") : ""} onBlur={(event) => update(event.target.value.split("\n").map((line) => line.trim()).filter(Boolean))} /></label>;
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
