import { Copy, Link2, Trash2 } from "lucide-react";
import { useState } from "react";
import { IntegrationFields, upstreamIds, type ReferenceSource } from "../product/schema-fields";
import type { Branch, Json } from "./api";
import { nodeOptions, type BoardNode, type BoardEdge } from "./graph";

export function NodeInspector({
  node, nodes, edges, workspaceId, canListCredentials, onChange, onConnect, onRemove, onDuplicate,
}: {
  node: BoardNode;
  nodes: BoardNode[];
  edges: BoardEdge[];
  workspaceId: string;
  canListCredentials: boolean;
  onChange: (data: BoardNode["data"]) => void;
  onConnect: (target: string, branch: Branch) => void;
  onRemove: () => void;
  onDuplicate: () => void;
}) {
  const [target, setTarget] = useState("");
  const [branch, setBranch] = useState<Exclude<Branch, null>>("true");
  const { kind, label, fields } = node.data;
  const { icon: Icon, label: typeLabel } = nodeOptions[kind];
  const upstream = upstreamIds(node.id, edges);
  const references = nodes.filter((candidate) => upstream.has(candidate.id) && candidate.data.kind !== "trigger").map((candidate) => {
    let connector: string | undefined;
    if (candidate.data.kind === "integration") {
      try {
        const config: unknown = JSON.parse(candidate.data.fields.advanced ?? "{}");
        if (config && typeof config === "object" && "connector" in config && typeof config.connector === "string") connector = config.connector;
      } catch { /* Incomplete configuration remains editable. */ }
    }
    let capturesError = candidate.data.fields.on_error === "output";
    if (candidate.data.kind === "integration") {
      try { capturesError = JSON.parse(candidate.data.fields.advanced ?? "{}")?.on_error === "output"; }
      catch { /* Incomplete configuration remains editable. */ }
    }
    return { id: candidate.id, label: candidate.data.label, connector, capturesError };
  });
  const targets = nodes.filter((other) => other.id !== node.id && other.data.kind !== "trigger");

  function setField(key: keyof BoardNode["data"]["fields"], value: string) {
    onChange({ kind, label, fields: { ...fields, [key]: value } });
  }

  return (
    <>
      <div className={`inspector-title node-${kind}`}><span className="node-icon"><Icon size={18} /></span><div><h2>{typeLabel}</h2><code>{node.id}</code></div></div>
      <label className="field">Node name<input maxLength={120} value={label} onChange={(event) => onChange({ kind, fields, label: event.target.value })} /></label>
      {kind === "trigger" && <p className="muted">Passes input from a manual run, webhook, or schedule to the workflow.</p>}
      {kind === "transform" && (
        <ValueInput references={references} name="Output value" value={fields.value ?? ""} onChange={(value) => setField("value", value)} />
      )}
      {kind === "condition" && (
        <>
          <ValueInput references={references} name="Left value" value={fields.left ?? ""} onChange={(value) => setField("left", value)} />
          <label className="field">Operator<select value={fields.operator ?? "eq"} onChange={(event) => setField("operator", event.target.value)}>
            <option value="eq">Equals</option><option value="ne">Does not equal</option>
            <option value="gt">Greater than</option><option value="ge">At least</option>
            <option value="lt">Less than</option><option value="le">At most</option>
          </select></label>
          <ValueInput references={references} name="Right value" value={fields.right ?? ""} onChange={(value) => setField("right", value)} />
        </>
      )}
      {kind === "http" && (
        <>
          <label className="field">Method<select value={fields.method ?? "GET"} onChange={(event) => setField("method", event.target.value)}>
            {["GET", "POST", "PUT", "PATCH", "DELETE"].map((method) => <option key={method}>{method}</option>)}
          </select></label>
          <label className="field">Request URL<input type="url" value={fields.url ?? ""} onChange={(event) => setField("url", event.target.value)} placeholder="https://api.example.com/items" /></label>
          <details open={fields.body ? true : undefined}><summary>Optional request body</summary><label className="field">Request body JSON<textarea rows={4} value={fields.body ?? ""} onChange={(event) => setField("body", event.target.value)} spellCheck={false} /></label></details>
          <label className="field">Retries<select value={fields.retries ?? "0"} onChange={(event) => setField("retries", event.target.value)}>{["0", "1", "2", "3"].map((count) => <option key={count}>{count}</option>)}</select></label>
          <label className="field">On error<select value={fields.on_error ?? "stop"} onChange={(event) => setField("on_error", event.target.value)}><option value="stop">Stop the workflow</option><option value="output">Expose result for a recovery branch</option></select></label>
          {fields.on_error === "output" && <p className="hint">Connect a condition that checks this step’s ok output. Successful data is in value.</p>}
        </>
      )}
      {kind === "integration" && <IntegrationFields workspace={workspaceId} canListCredentials={canListCredentials} source={fields.advanced ?? "{}"} onChange={(value) => setField("advanced", value)} references={references} />}
      {(kind === "for_each" || kind === "subworkflow") && <AdvancedNodeFields kind={kind} source={fields.advanced ?? "{}"} onChange={(value) => setField("advanced", value)} />}
      {kind !== "trigger" && <p className="hint">Reference values in JSON with <code>{'"{{input.key}}"'}</code> or <code>{'"{{node-id.key}}"'}</code>.</p>}
      {!!targets.length && (
        <div className="inspector-section">
          {kind === "condition" && (
            <label className="field">Branch<select value={branch} onChange={(event) => setBranch(event.target.value as typeof branch)}><option value="true">True</option><option value="false">False</option></select></label>
          )}
          <label className="field">Connect to<select value={target} onChange={(event) => setTarget(event.target.value)}>
            <option value="">Select a node</option>
            {targets.map((destination) => <option key={destination.id} value={destination.id}>{destination.data.label}</option>)}
          </select></label>
          <button type="button" className="button secondary" disabled={!targets.some((node) => node.id === target)} onClick={() => onConnect(target, kind === "condition" ? branch : null)}><Link2 size={15} /> Connect</button>
        </div>
      )}
      {kind !== "trigger" && <div className="inline-actions"><button type="button" className="button secondary" onClick={onDuplicate}><Copy size={15} /> Duplicate node</button><button type="button" className="button danger" onClick={onRemove}><Trash2 size={15} /> Delete node</button></div>}
    </>
  );
}

function ValueInput({ name, value, onChange, references }: { name: string; value: string; references?: ReferenceSource[]; onChange: (value: string) => void }) {
  let parsed: Json | undefined;
  try { parsed = JSON.parse(value) as Json; } catch { /* Show incomplete values in the JSON editor. */ }
  const inferred = typeof parsed === "string" ? parsed.startsWith("{{") ? "reference" : "text" : typeof parsed === "number" ? "number" : typeof parsed === "boolean" ? "boolean" : parsed === null ? "empty" : "json";
  const [selected, setSelected] = useState<string>();
  const mode = selected ?? inferred;
  const defaults = { text: '""', reference: '"{{input}}"', number: "0", boolean: "false", empty: "null", json: "{}" };
  return <div className="node-value">
    <label className="field">{name} type<select value={mode} onChange={(event) => { const next = event.target.value as keyof typeof defaults; setSelected(next); onChange(defaults[next]); }}><option value="reference">Reference</option><option value="text">Text</option><option value="number">Number</option><option value="boolean">Yes or no</option><option value="empty">Empty</option><option value="json">JSON object or list</option></select></label>
    {mode === "reference" && references && <label className="field">Choose a source<select value="" onChange={(event) => { if (event.target.value) onChange(JSON.stringify(event.target.value)); }}><option value="">Select an available value</option><option value="{{input}}">Workflow input</option>{references.flatMap((item) => item.capturesError
      ? ["ok", "value", "error"].map((field) => <option key={`${item.id}.${field}`} value={`{{${item.id}.${field}}}`}>{item.label} · {field}</option>)
      : [<option key={item.id} value={`{{${item.id}}}`}>{item.label} · all output</option>])}</select></label>}
    {mode === "json" ? <label className="field">{name} JSON<textarea rows={5} value={value} onChange={(event) => onChange(event.target.value)} spellCheck={false} /></label>
      : mode === "boolean" ? <label className="field">{name}<select value={String(parsed === true)} onChange={(event) => onChange(event.target.value)}><option value="true">Yes</option><option value="false">No</option></select></label>
      : mode === "number" ? <label className="field">{name}<input type="number" step="any" value={value} onChange={(event) => onChange(event.target.value)} /></label>
      : mode !== "empty" && <label className="field">{name}<input value={typeof parsed === "string" ? parsed : ""} placeholder={mode === "reference" ? "{{input.key}}" : undefined} onChange={(event) => onChange(JSON.stringify(event.target.value))} /></label>}
  </div>;
}

function AdvancedNodeFields({ kind, source, onChange }: { kind: "for_each" | "subworkflow"; source: string; onChange: (value: string) => void }) {
  let values: Record<string, Json> | undefined;
  try { values = JSON.parse(source) as Record<string, Json>; } catch { /* Keep malformed JSON editable. */ }
  const update = (key: string, value: Json) => onChange(JSON.stringify({ ...values, [key]: value }, null, 2));
  return <>
    {values && (kind === "for_each" ? <>
      <ValueInput name="Items" value={JSON.stringify(values.items ?? "{{input.items}}")} onChange={(value) => { try { update("items", JSON.parse(value) as Json); } catch { /* The advanced editor accepts incomplete JSON. */ } }} />
      <ValueInput name="Item result" value={JSON.stringify(values.value ?? "{{item}}")} onChange={(value) => { try { update("value", JSON.parse(value) as Json); } catch { /* The advanced editor accepts incomplete JSON. */ } }} />
      <label className="field">Maximum items<input type="number" min={1} max={100} value={String(values.limit ?? 100)} onChange={(event) => update("limit", Number(event.target.value))} /></label>
    </> : <>
      <label className="field">Workflow ID<input value={String(values.workflow_id ?? "")} onChange={(event) => update("workflow_id", event.target.value)} /></label>
      <label className="field">Published version<input type="number" min={1} value={String(values.version ?? 1)} onChange={(event) => update("version", Number(event.target.value))} /></label>
      <label className="field">Output node ID<input value={String(values.output_node ?? "")} onChange={(event) => update("output_node", event.target.value)} /></label>
      <p className="hint">The selected published version stays pinned when the called workflow changes.</p>
    </>)}
    <details open={!values || undefined}><summary>Advanced configuration</summary><label className="field">Configuration JSON<textarea rows={9} value={source} onChange={(event) => onChange(event.target.value)} spellCheck={false} /></label></details>
  </>;
}

export type RuntimeSettings = {
  interval: string;
  cron: string;
  timezone: string;
  timeout: string;
  parallelism: string;
};

export function WorkflowInspector({
  runtime, onRuntimeChange, webhookUrl, webhookActive, webhookToken, onWebhook, onDisableWebhook, onDelete,
}: {
  runtime: RuntimeSettings;
  onRuntimeChange: (patch: Partial<RuntimeSettings>) => void;
  webhookUrl: string | null;
  webhookActive: boolean;
  webhookToken: string | null;
  onWebhook: () => void;
  onDisableWebhook: () => void;
  onDelete: () => void;
}) {
  return (
    <>
      <h2>Workflow settings</h2>
      <div className="inspector-section">
        <h3>Schedule</h3>
        <label className="field">Interval (seconds)<input type="number" min="60" step="1" value={runtime.interval} disabled={!!runtime.cron} onChange={(event) => onRuntimeChange({ interval: event.target.value })} placeholder="Disabled" /></label>
        <label className="field">Cron expression<input value={runtime.cron} disabled={!!runtime.interval} onChange={(event) => onRuntimeChange({ cron: event.target.value })} placeholder="0 9 * * 1-5" /></label>
        <label className="field">Time zone<input value={runtime.timezone} disabled={!runtime.cron} onChange={(event) => onRuntimeChange({ timezone: event.target.value })} placeholder="UTC" /></label>
        <p className="hint">Scheduled input includes the scheduled timestamp.</p>
      </div>
      <div className="inspector-section">
        <h3>Execution</h3>
        <label className="field">Timeout (seconds)<input type="number" min="1" max="180" step="1" value={runtime.timeout} onChange={(event) => onRuntimeChange({ timeout: event.target.value })} /></label>
        <label className="field">Parallel nodes<select value={runtime.parallelism} onChange={(event) => onRuntimeChange({ parallelism: event.target.value })}>
          {[1, 2, 3, 4].map((count) => <option key={count} value={count}>{count}</option>)}
        </select></label>
      </div>
      <div className="inspector-section">
        <h3>Webhook</h3>
        {!webhookUrl && <p className="hint">Save the workflow to enable its webhook.</p>}
        {webhookUrl && (
          <>
            {webhookActive && <><label className="field">Webhook URL<input readOnly value={webhookUrl} onFocus={(event) => event.target.select()} /></label><p className="hint">Send a JSON POST with the <code>X-Webhook-Token</code> header.</p></>}
            {webhookToken && <><label className="field">Webhook token<input readOnly value={webhookToken} onFocus={(event) => event.target.select()} /></label><p className="hint">Copy the token now. FlowPilot only shows it when generated.</p></>}
            <div className="inline-actions">
              <button type="button" className="button secondary" onClick={onWebhook}>{webhookActive ? "Rotate token" : "Enable webhook"}</button>
              {webhookActive && <button type="button" className="button danger" onClick={onDisableWebhook}>Disable</button>}
            </div>
          </>
        )}
      </div>
      {webhookUrl && <button className="button danger" onClick={onDelete}><Trash2 size={15} /> Delete workflow</button>}
    </>
  );
}
