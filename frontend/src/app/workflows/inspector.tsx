import { Link2, Trash2 } from "lucide-react";
import { useState } from "react";
import type { Branch } from "./api";
import { isAdvanced, nodeOptions, type BoardNode } from "./graph";

export function NodeInspector({
  node, nodes, onChange, onConnect, onRemove,
}: {
  node: BoardNode;
  nodes: BoardNode[];
  onChange: (data: BoardNode["data"]) => void;
  onConnect: (target: string, branch: Branch) => void;
  onRemove: () => void;
}) {
  const [target, setTarget] = useState("");
  const [branch, setBranch] = useState<Exclude<Branch, null>>("true");
  const { kind, label, fields } = node.data;
  const { icon: Icon, label: typeLabel } = nodeOptions[kind];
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
        <label className="field">Output JSON<textarea rows={6} value={fields.value ?? ""} onChange={(event) => setField("value", event.target.value)} spellCheck={false} /></label>
      )}
      {kind === "condition" && (
        <>
          <label className="field">Left operand (JSON)<textarea rows={2} value={fields.left ?? ""} onChange={(event) => setField("left", event.target.value)} spellCheck={false} /></label>
          <label className="field">Operator<select value={fields.operator ?? "eq"} onChange={(event) => setField("operator", event.target.value)}>
            <option value="eq">Equals</option><option value="ne">Does not equal</option>
            <option value="gt">Greater than</option><option value="ge">At least</option>
            <option value="lt">Less than</option><option value="le">At most</option>
          </select></label>
          <label className="field">Right operand (JSON)<textarea rows={2} value={fields.right ?? ""} onChange={(event) => setField("right", event.target.value)} spellCheck={false} /></label>
        </>
      )}
      {kind === "http" && (
        <>
          <label className="field">Method<select value={fields.method ?? "GET"} onChange={(event) => setField("method", event.target.value)}>
            {["GET", "POST", "PUT", "PATCH", "DELETE"].map((method) => <option key={method}>{method}</option>)}
          </select></label>
          <label className="field">Request URL<input type="url" value={fields.url ?? ""} onChange={(event) => setField("url", event.target.value)} placeholder="https://api.example.com/items" /></label>
          <label className="field">Request body (optional JSON)<textarea rows={4} value={fields.body ?? ""} onChange={(event) => setField("body", event.target.value)} spellCheck={false} /></label>
          <label className="field">Retries<select value={fields.retries ?? "0"} onChange={(event) => setField("retries", event.target.value)}>{["0", "1", "2", "3"].map((count) => <option key={count}>{count}</option>)}</select></label>
        </>
      )}
      {isAdvanced(kind) && (
        <label className="field">Configuration JSON<textarea rows={9} value={fields.advanced ?? ""} onChange={(event) => setField("advanced", event.target.value)} spellCheck={false} /></label>
      )}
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
      {kind !== "trigger" && <button type="button" className="button danger" onClick={onRemove}><Trash2 size={15} /> Delete node</button>}
    </>
  );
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
        <label className="field">Timeout (seconds)<input type="number" min="1" max="60" step="1" value={runtime.timeout} onChange={(event) => onRuntimeChange({ timeout: event.target.value })} /></label>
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
