"use client";

import "@xyflow/react/dist/style.css";
import {
  Background, BackgroundVariant, Controls, ReactFlow, useEdgesState, useNodesState, type Connection,
} from "@xyflow/react";
import { useQueryClient } from "@tanstack/react-query";
import { Activity, ChevronRight, Play, Plus, Save, Settings2, Trash2, Waypoints, X } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { workflowApi, type NodeKind, type Workflow, type WorkflowDraft, type WorkflowNode } from "./api";
import {
  advancedKinds, connectionError, exampleInput, fromBoardEdge, fromBoardNode, jsonValue, nodeOptions, nodeTypes,
  toBoardEdge, toBoardNode, type BoardEdge, type BoardNode,
} from "./graph";
import { ExecutionHistory } from "./history";
import { NodeInspector, WorkflowInspector, type RuntimeSettings } from "./inspector";

function snapshot(name: string, runtime: RuntimeSettings, nodes: BoardNode[], edges: BoardEdge[]) {
  return JSON.stringify({
    name, runtime,
    nodes: nodes.map(({ id, data, position }) => ({ id, data, position })),
    edges: edges.map(fromBoardEdge),
  });
}

const actionNodes = ["transform", "condition", "http"] as const;
const actionDefaults: Record<Exclude<NodeKind, "trigger">, WorkflowNode["config"]> = {
  transform: { value: "{{input}}" },
  condition: { left: "{{input}}", operator: "eq", right: null },
  http: { url: "", method: "GET", retries: 0 },
  integration: { connector: "csv.read", params: { content: "{{input.content}}" }, retries: 0 },
  for_each: { items: "{{input.items}}", value: "{{item}}", limit: 100 },
  subworkflow: { workflow_id: "", version: 1, output_node: "", input: "{{input}}" },
};

export function WorkflowEditor({
  workspaceId, readOnly, workflow, initial, example, onSaved, onDeleted, onDirty,
}: {
  workspaceId: string;
  readOnly: boolean;
  workflow: Workflow | undefined;
  initial: WorkflowDraft;
  example: boolean;
  onSaved: (workflow: Workflow) => void;
  onDeleted: (id: string) => void;
  onDirty: (dirty: boolean) => void;
}) {
  const queryClient = useQueryClient();
  const api = workflowApi(workspaceId);
  const [name, setName] = useState(initial.name);
  const [runtime, setRuntime] = useState<RuntimeSettings>({
    interval: initial.schedule_seconds?.toString() ?? "",
    cron: initial.cron ?? "",
    timezone: initial.timezone ?? "UTC",
    timeout: initial.timeout_seconds?.toString() ?? "60",
    parallelism: initial.definition.parallelism?.toString() ?? "1",
  });
  const [nodes, setNodes, onNodesChange] = useNodesState(initial.definition.nodes.map(toBoardNode));
  const [edges, setEdges, onEdgesChange] = useEdgesState(initial.definition.edges.map(toBoardEdge));
  const [saved, setSaved] = useState(() => snapshot(name, runtime, nodes, edges));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [runDialog, setRunDialog] = useState(false);
  const [manualInput, setManualInput] = useState(example || initial.definition.nodes.some((node) => node.id === "priority") ? exampleInput : "{}");
  const [tab, setTab] = useState<"builder" | "runs">("builder");
  const [executionId, setExecutionId] = useState<string | null>(null);
  const [webhookActive, setWebhookActive] = useState(workflow?.webhook_enabled ?? false);
  const [webhookToken, setWebhookToken] = useState<string | null>(null);

  const current = snapshot(name, runtime, nodes, edges);
  const dirty = current !== saved;
  const selectedNode = nodes.find((node) => node.selected);
  const selectedEdge = edges.find((edge) => edge.selected);
  useEffect(() => {
    onDirty(dirty);
    if (!dirty) return;
    const beforeUnload = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", beforeUnload);
    return () => window.removeEventListener("beforeunload", beforeUnload);
  }, [dirty, onDirty]);

  async function perform(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await action();
    } catch (error) {
      setError(error instanceof Error ? error.message : "The action failed.");
    } finally {
      setBusy(false);
    }
  }

  async function save(draftOnly = false) {
    await perform(async () => {
      if (!name.trim()) throw new Error("Enter a workflow name.");
      const interval = runtime.interval === "" ? null : Number(runtime.interval);
      if (interval !== null && (!Number.isInteger(interval) || interval < 60 || interval > 2592000)) {
        throw new Error("The schedule must be a whole number of seconds between 60 and 2,592,000.");
      }
      const timeout = Number(runtime.timeout);
      if (!Number.isInteger(timeout) || timeout < 1 || timeout > 60) {
        throw new Error("The execution timeout must be a whole number from 1 to 60 seconds.");
      }
      const draft: WorkflowDraft = {
        name: name.trim(),
        schedule_seconds: interval,
        cron: runtime.cron.trim() || null,
        timezone: runtime.cron.trim() ? runtime.timezone.trim() || "UTC" : null,
        timeout_seconds: timeout,
        definition: { nodes: nodes.map(fromBoardNode), edges: edges.map(fromBoardEdge), parallelism: Number(runtime.parallelism) },
      };
      const result = draftOnly && workflow ? await api.saveDraft(workflow.id, draft) : await api.save(workflow?.id, draft);
      setSaved(snapshot(result.name, runtime, nodes, edges));
      setName(result.name);
      onSaved(result);
    });
  }

  async function run(event: FormEvent) {
    event.preventDefault();
    if (!workflow || dirty || readOnly) return;
    await perform(async () => {
      const execution = await api.run(workflow.id, jsonValue(manualInput, "Run input"));
      queryClient.setQueryData(["execution", workspaceId, execution.id], execution);
      void queryClient.invalidateQueries({ queryKey: ["executions", workspaceId, workflow.id] });
      setRunDialog(false);
      setExecutionId(execution.id);
      setTab("runs");
    });
  }

  function showSettings() {
    setNodes((current) => current.map((node) => ({ ...node, selected: false })));
    setEdges((current) => current.map((edge) => ({ ...edge, selected: false })));
  }

  function addNode(kind: Exclude<NodeKind, "trigger">) {
    const suffix = crypto.getRandomValues(new Uint32Array(1))[0].toString(36);
    const base = selectedNode?.position ?? { x: 40, y: 140 };
    const position = { x: base.x + 250, y: base.y + 125 };
    while (nodes.some((node) => Math.abs(node.position.x - position.x) < 190 && Math.abs(node.position.y - position.y) < 70)) {
      position.y += 95;
    }
    const config = actionDefaults[kind];
    const node = toBoardNode({ id: `${kind}-${suffix}`, type: kind, label: nodeOptions[kind].label, position, config });
    setNodes((current) => [...current.map((node) => ({ ...node, selected: false })), { ...node, selected: true }]);
    setEdges((current) => current.map((edge) => ({ ...edge, selected: false })));
  }

  function connect(connection: Connection) {
    const message = connectionError(nodes, edges, connection);
    if (message) {
      setError(message);
      return;
    }
    setError("");
    const branch = connection.sourceHandle === "true" || connection.sourceHandle === "false" ? connection.sourceHandle : null;
    setEdges((current) => [...current, toBoardEdge({ source: connection.source, target: connection.target, branch })]);
  }

  return (
    <section className="workspace">
      <header className="workspace-header">
        <div className="workflow-heading">
          <div className="breadcrumb">Workflows <ChevronRight size={14} /> {workflow ? "Workflow" : "Draft"}</div>
          <input aria-label="Workflow name" className="workflow-name" value={name} maxLength={120} disabled={busy} readOnly={readOnly} onChange={(event) => setName(event.target.value)} />
        </div>
        <div className="workspace-actions">
          {dirty && <span className="unsaved">Unsaved changes</span>}
          {readOnly ? <span className="status">Read only</span> : <>
            <button className="button secondary" disabled={busy || (!!workflow && !dirty)} onClick={() => void save()}><Save size={16} /> Save</button>
            {workflow && dirty && <button className="button secondary" disabled={busy} onClick={() => void save(true)}>Save draft</button>}
          {workflow && !dirty && workflow.draft_version !== workflow.published_version && (
            <button className="button secondary" disabled={busy} onClick={() => void perform(async () => onSaved(await api.publish(workflow.id)))}>Publish draft</button>
          )}
          <button className="button primary" disabled={busy || !workflow || dirty} title={!workflow || dirty ? "Save changes before running the workflow" : undefined} onClick={() => { setError(""); setRunDialog(true); }}><Play size={15} /> Run</button>
          </>}
        </div>
      </header>
      <nav className="workspace-tabs" aria-label="Workflow views">
        <button className={tab === "builder" ? "active" : ""} aria-current={tab === "builder" ? "page" : undefined} onClick={() => setTab("builder")}><Waypoints size={16} /> Builder</button>
        <button className={tab === "runs" ? "active" : ""} aria-current={tab === "runs" ? "page" : undefined} disabled={!workflow} onClick={() => { setExecutionId(null); setTab("runs"); }}><Activity size={16} /> Executions</button>
      </nav>
      {error && !runDialog && <div className="notice failure workspace-error" role="alert"><span>{error}</span><button className="icon-button" aria-label="Dismiss error" onClick={() => setError("")}><X size={17} /></button></div>}
      {tab === "builder" ? (
        <div className="builder">
          <div className="board">
            {!readOnly && <div className="board-toolbar">
              {actionNodes.map((kind) => {
                const { icon: Icon, label } = nodeOptions[kind];
                return <button key={kind} className="button secondary" aria-label={`Add ${label}`} disabled={busy} onClick={() => addNode(kind)}><Icon size={15} /> {label}<Plus size={13} className="add-icon" /></button>;
              })}
              <select className="button secondary" aria-label="Add advanced node" value="" disabled={busy} onChange={(event) => {
                const kind = advancedKinds.find((value) => value === event.target.value);
                if (kind) addNode(kind);
              }}>
                <option value="">More nodes</option>
                {advancedKinds.map((kind) => <option key={kind} value={kind}>{nodeOptions[kind].label}</option>)}
              </select>
            </div>}
            <ReactFlow
              nodes={nodes}
              edges={edges}
              nodeTypes={nodeTypes}
              onNodesChange={onNodesChange}
              onEdgesChange={onEdgesChange}
              onConnect={connect}
              nodesDraggable={!busy && !readOnly}
              nodesConnectable={!busy && !readOnly}
              edgesReconnectable={false}
              deleteKeyCode={busy || readOnly ? null : ["Backspace", "Delete"]}
              minZoom={0.2}
              maxZoom={1.8}
              fitView
              fitViewOptions={{ padding: { x: "7%", y: 55 }, maxZoom: 1.1 }}
            >
              <Background color="#cbd2d4" gap={21} size={1.3} variant={BackgroundVariant.Dots} />
              <Controls showInteractive={false} />
            </ReactFlow>
            <div className="board-footer">{nodes.length} {nodes.length === 1 ? "node" : "nodes"} · {edges.length} {edges.length === 1 ? "connection" : "connections"}</div>
          </div>
          <aside className="inspector" aria-label="Workflow inspector">
            <button className="button quiet settings-button" onClick={showSettings}><Settings2 size={16} /> Workflow settings</button>
            <fieldset disabled={busy || readOnly}>
              {selectedNode ? (
                <NodeInspector
                  key={selectedNode.id}
                  node={selectedNode}
                  nodes={nodes}
                  onChange={(data) => setNodes((current) => current.map((node) => node.id === selectedNode.id ? {
                    ...node, data, ariaLabel: `${data.label} (${nodeOptions[data.kind].label})`,
                  } : node))}
                  onConnect={(target, branch) => connect({ source: selectedNode.id, target, sourceHandle: branch, targetHandle: null })}
                  onRemove={() => {
                    setNodes((current) => current.filter((node) => node.id !== selectedNode.id));
                    setEdges((current) => current.filter((edge) => edge.source !== selectedNode.id && edge.target !== selectedNode.id));
                  }}
                />
              ) : selectedEdge ? (
                <>
                  <h2>Connection</h2>
                  <p className="muted">{nodes.find((node) => node.id === selectedEdge.source)?.data.label} → {nodes.find((node) => node.id === selectedEdge.target)?.data.label}</p>
                  {selectedEdge.data?.branch && <p>Branch: {selectedEdge.data.branch}</p>}
                  <button className="button danger" onClick={() => setEdges((current) => current.filter((edge) => edge.id !== selectedEdge.id))}><Trash2 size={15} /> Delete connection</button>
                </>
              ) : (
                <WorkflowInspector
                  runtime={runtime}
                  onRuntimeChange={(patch) => setRuntime((current) => ({ ...current, ...patch }))}
                  webhookUrl={workflow ? api.webhookUrl(workflow.id) : null}
                  webhookActive={webhookActive}
                  webhookToken={webhookToken}
                  onWebhook={() => {
                    if (!workflow || (webhookActive && !window.confirm("Rotate the webhook token? The previous token will stop working."))) return;
                    void perform(async () => {
                      const { token } = await api.enableWebhook(workflow.id);
                      setWebhookToken(token);
                      setWebhookActive(true);
                      onSaved({ ...workflow, webhook_enabled: true });
                    });
                  }}
                  onDisableWebhook={() => {
                    if (!workflow || !window.confirm("Disable this workflow’s webhook?")) return;
                    void perform(async () => {
                      await api.disableWebhook(workflow.id);
                      setWebhookToken(null);
                      setWebhookActive(false);
                      onSaved({ ...workflow, webhook_enabled: false });
                    });
                  }}
                  onDelete={() => {
                    if (!workflow || !window.confirm(`Delete “${workflow.name}”?`)) return;
                    void perform(async () => { await api.remove(workflow.id); onDeleted(workflow.id); });
                  }}
                />
              )}
            </fieldset>
          </aside>
        </div>
      ) : workflow && (
        <ExecutionHistory readOnly={readOnly} workspaceId={workspaceId} workflowId={workflow.id} executionId={executionId} onSelect={setExecutionId} />
      )}
      {runDialog && (
        <RunDialog
          busy={busy}
          value={manualInput}
          error={error}
          onChange={setManualInput}
          onClose={() => { if (!busy) { setRunDialog(false); setError(""); } }}
          onRun={run}
        />
      )}
    </section>
  );
}

function RunDialog({ busy, value, error, onChange, onClose, onRun }: {
  busy: boolean;
  value: string;
  error: string;
  onChange: (value: string) => void;
  onClose: () => void;
  onRun: (event: FormEvent) => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => { dialog.current?.showModal(); }, []);
  return (
    <dialog ref={dialog} className="run-dialog" aria-labelledby="run-title" onCancel={(event) => { event.preventDefault(); onClose(); }}>
      <form onSubmit={onRun}>
        <div className="dialog-header"><h2 id="run-title">Run workflow</h2><button type="button" className="icon-button" aria-label="Close run dialog" disabled={busy} onClick={onClose}><X size={20} /></button></div>
        <label className="field">JSON input<textarea rows={8} value={value} disabled={busy} onChange={(event) => onChange(event.target.value)} spellCheck={false} /></label>
        {error && <p className="notice failure" role="alert">{error}</p>}
        <div className="dialog-actions">
          <button type="button" className="button secondary" disabled={busy} onClick={onClose}>Cancel</button>
          <button type="submit" className="button primary" disabled={busy}><Play size={15} /> {busy ? "Starting…" : "Start execution"}</button>
        </div>
      </form>
    </dialog>
  );
}
