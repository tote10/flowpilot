"use client";

import "@xyflow/react/dist/style.css";
import {
  Background, BackgroundVariant, Controls, MiniMap, ReactFlow, useEdgesState, useNodesState, type Connection, type ReactFlowInstance,
} from "@xyflow/react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Activity, ChevronRight, LayoutGrid, Play, Plus, Redo2, Save, Search, Settings2, Trash2, Undo2, Waypoints, X } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { workflowApi, type NodeKind, type Workflow, type WorkflowDraft, type WorkflowNode } from "./api";
import {
  advancedKinds, connectionError, exampleInput, fromBoardEdge, fromBoardNode, jsonValue, nodeOptions, nodeTypes,
  toBoardEdge, toBoardNode, type BoardEdge, type BoardNode,
} from "./graph";
import { productApi } from "../product/api";
import { ExecutionHistory } from "./history";
import { NodeInspector, WorkflowInspector, type RuntimeSettings } from "./inspector";

function snapshot(name: string, runtime: RuntimeSettings, nodes: BoardNode[], edges: BoardEdge[]) {
  return JSON.stringify({
    name, runtime,
    nodes: nodes.map(({ id, data: { kind, label, fields }, position }) => ({ id, data: { kind, label, fields }, position })),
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

function inputFileKeys(value: unknown): string[] {
  if (!value || typeof value !== "object" || Array.isArray(value)) return [];
  return Object.entries(value as Record<string, unknown>).flatMap(([key, child]) => {
    const match = (key === "file_id" || key.endsWith("_file_id")) && typeof child === "string"
      ? /^\{\{input\.([a-zA-Z0-9_-]+)\}\}$/.exec(child)
      : null;
    return [...(match ? [match[1]] : []), ...inputFileKeys(child)];
  });
}

export function WorkflowEditor({
  workspaceId, readOnly, canListCredentials, workflow, initial, example, onSaved, onDeleted, onDirty,
}: {
  workspaceId: string;
  readOnly: boolean;
  canListCredentials: boolean;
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
  const [library, setLibrary] = useState(false);
  const [highlight, setHighlight] = useState(false);
  const recent = useQuery({
    queryKey: ["editor-highlight", workspaceId, workflow?.id],
    queryFn: () => api.executions(workflow!.id, 1, 0),
    enabled: !!workflow && highlight,
    refetchInterval: highlight ? 5000 : false,
  });
  const recentSteps = recent.data?.[0]?.steps;
  const displayedNodes = highlight && recentSteps?.length ? nodes.map((node) => ({
    ...node,
    data: { ...node.data, executionStatus: recentSteps.flatMap((step) => step.status !== "running" && step.node_id === node.id ? [step.status] : [])[0] },
  })) : nodes;
  const [nodeSearch, setNodeSearch] = useState("");
  const [history, setHistory] = useState<{ undo: { nodes: BoardNode[]; edges: BoardEdge[] }[]; redo: { nodes: BoardNode[]; edges: BoardEdge[] }[] }>({ undo: [], redo: [] });
  const flow = useRef<ReactFlowInstance<BoardNode, BoardEdge> | null>(null);
  const choices = [...actionNodes, ...advancedKinds].filter((kind) => nodeOptions[kind].label.toLowerCase().includes(nodeSearch.trim().toLowerCase()));

  function checkpoint() {
    setHistory((prior) => ({ undo: [...prior.undo.slice(-29), { nodes, edges }], redo: [] }));
  }

  function restore(direction: "undo" | "redo") {
    const entry = history[direction].at(-1);
    if (!entry || busy || readOnly) return;
    const opposite = direction === "undo" ? "redo" : "undo";
    setHistory({ ...history, [direction]: history[direction].slice(0, -1), [opposite]: [...history[opposite], { nodes, edges }] });
    setNodes(entry.nodes); setEdges(entry.edges);
  }

  function arrange() {
    checkpoint();
    const ranks = new Map(nodes.map((node) => [node.id, 0]));
    for (let pass = 0; pass < nodes.length; pass++) {
      for (const edge of edges) ranks.set(edge.target, Math.max(ranks.get(edge.target) ?? 0, (ranks.get(edge.source) ?? 0) + 1));
    }
    const slots = new Map<number, number>();
    setNodes(nodes.map((node) => {
      const rank = ranks.get(node.id) ?? 0;
      const row = slots.get(rank) ?? 0;
      slots.set(rank, row + 1);
      return { ...node, position: { x: 55 + rank * 265, y: 80 + row * 117 } };
    }));
    window.requestAnimationFrame(() => void flow.current?.fitView({ padding: 0.22, maxZoom: 1.12 }));
  }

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
      if (!Number.isInteger(timeout) || timeout < 1 || timeout > 180) {
        throw new Error("The execution timeout must be a whole number from 1 to 180 seconds.");
      }
      const draft: WorkflowDraft = {
        name: name.trim(),
        schedule_seconds: interval,
        cron: runtime.cron.trim() || null,
        timezone: runtime.cron.trim() ? runtime.timezone.trim() || "UTC" : null,
        timeout_seconds: timeout,
        definition: { nodes: nodes.map((node) => {
          try { return fromBoardNode(node); }
          catch (failure) {
            setNodes((current) => current.map((item) => ({ ...item, selected: item.id === node.id })));
            setEdges((current) => current.map((item) => ({ ...item, selected: false })));
            throw failure;
          }
        }), edges: edges.map(fromBoardEdge), parallelism: Number(runtime.parallelism) },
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

  function addNode(kind: Exclude<NodeKind, "trigger">, target?: { x: number; y: number }, copy?: BoardNode) {
    checkpoint();
    const suffix = crypto.getRandomValues(new Uint32Array(1))[0].toString(36);
    const base = selectedNode?.position ?? { x: 40, y: 140 };
    const position = target ?? { x: base.x + 250, y: base.y + 125 };
    while (nodes.some((node) => Math.abs(node.position.x - position.x) < 190 && Math.abs(node.position.y - position.y) < 70)) {
      position.y += 95;
    }
    const config = actionDefaults[kind];
    const node = toBoardNode({ id: `${kind}-${suffix}`, type: kind, label: copy ? `${copy.data.label.slice(0, 111)} copy` : nodeOptions[kind].label, position, config });
    if (copy) node.data.fields = { ...copy.data.fields };
    setLibrary(false);
    setNodes((current) => [...current.map((node) => ({ ...node, selected: false })), { ...node, selected: true }]);
    setEdges((current) => current.map((edge) => ({ ...edge, selected: false })));
  }

  function connect(connection: Connection) {
    const message = connectionError(nodes, edges, connection);
    if (message) {
      setError(message);
      return;
    }
    checkpoint();
    setError("");
    const branch = connection.sourceHandle === "true" || connection.sourceHandle === "false" ? connection.sourceHandle : null;
    setEdges((current) => [...current, toBoardEdge({ source: connection.source, target: connection.target, branch })]);
  }

  return (
    <section className="workspace" onKeyDown={(event) => {
      if (event.target instanceof HTMLElement && event.target.closest("input, textarea, select, [contenteditable]")) return;
      if ((event.ctrlKey || event.metaKey) && ["z", "y"].includes(event.key.toLowerCase())) {
        event.preventDefault(); restore(event.shiftKey || event.key.toLowerCase() === "y" ? "redo" : "undo");
      }
      if (event.key === "Escape") setLibrary(false);
    }}>
      <header className="workspace-header">
        <div className="workflow-heading">
          <div className="breadcrumb">Workflows <ChevronRight size={14} /> {workflow ? "Workflow" : "Draft"}</div>
          <input aria-label="Workflow name" className="workflow-name" value={name} maxLength={120} disabled={busy} readOnly={readOnly} onChange={(event) => setName(event.target.value)} />
        </div>
        <div className="workspace-actions">
          {dirty && <span className="unsaved">Unsaved changes</span>}
          {readOnly ? <span className="status">Read only</span> : <>
            <button className="button secondary" disabled={busy || (!!workflow && !dirty)} onClick={() => void save()}><Save size={16} /> Save & publish</button>
            {workflow && dirty && <button className="button secondary" disabled={busy} onClick={() => void save(true)}>Save draft</button>}
          {workflow && !dirty && workflow.draft_version !== workflow.published_version && (
            <button className="button secondary" disabled={busy} onClick={() => void perform(async () => onSaved(await api.publish(workflow.id, workflow.draft_version)))}>Publish draft</button>
          )}
          <button className="button primary" disabled={busy || !workflow || dirty} title={!workflow || dirty ? "Save changes before running the workflow" : undefined} onClick={() => { setError(""); setRunDialog(true); }}><Play size={15} /> Run</button>
          </>}
        </div>
      </header>
      <nav className="workspace-tabs" aria-label="Workflow views">
        <button className={tab === "builder" ? "active" : ""} aria-current={tab === "builder" ? "page" : undefined} onClick={() => setTab("builder")}><Waypoints size={16} /> Builder</button>
        {tab === "builder" && workflow && <button className={highlight ? "active" : ""} aria-pressed={highlight} onClick={() => setHighlight(!highlight)}><Activity size={16} /> Last run</button>}
        <button className={tab === "runs" ? "active" : ""} aria-current={tab === "runs" ? "page" : undefined} disabled={!workflow} onClick={() => { setExecutionId(null); setTab("runs"); }}><Activity size={16} /> Executions</button>
      </nav>
      {error && !runDialog && <div className="notice failure workspace-error" role="alert"><span>{error}</span><button className="icon-button" aria-label="Dismiss error" onClick={() => setError("")}><X size={17} /></button></div>}
      {highlight && tab === "builder" && <p className="canvas-run-status" role="status">{recent.isPending ? "Loading the last execution…" : recent.isError ? recent.error.message : recent.data?.[0] ? `Last execution: ${recent.data[0].status}` : "No executions recorded yet."}</p>}
      {tab === "builder" ? (
        <div className="builder">
          <div className="board" onDragOver={(event) => { if (!readOnly && event.dataTransfer.types.includes("application/flowpilot-node")) { event.preventDefault(); event.dataTransfer.dropEffect = "copy"; } }} onDrop={(event) => {
            const kind = [...actionNodes, ...advancedKinds].find((item) => item === event.dataTransfer.getData("application/flowpilot-node"));
            if (!readOnly && !busy && kind && flow.current) { event.preventDefault(); addNode(kind, flow.current.screenToFlowPosition({ x: event.clientX, y: event.clientY })); }
          }}>
            {!readOnly && <div className="board-toolbar">
              <button className="button primary" aria-expanded={library} disabled={busy} onClick={() => { setLibrary(!library); setNodeSearch(""); }}><Plus size={16} /> Add node</button>
              <button className="button secondary" aria-label="Undo graph change" title="Undo graph change" disabled={!history.undo.length || busy} onClick={() => restore("undo")}><Undo2 size={16} /></button>
              <button className="button secondary" aria-label="Redo graph change" title="Redo graph change" disabled={!history.redo.length || busy} onClick={() => restore("redo")}><Redo2 size={16} /></button>
              <button className="button secondary" disabled={busy} onClick={arrange}><LayoutGrid size={16} /> Arrange</button>
              {library && <div className="node-library">
                <label className="search-field"><Search size={16} /><input autoFocus aria-label="Search nodes" value={nodeSearch} onChange={(event) => setNodeSearch(event.target.value)} placeholder="Find a node…" /></label>
                {["Logic", "Connections"].map((group) => {
                  const items = choices.filter((kind) => (["http", "integration", "subworkflow"].includes(kind) ? "Connections" : "Logic") === group);
                  return items.length > 0 && <div key={group}><h3>{group}</h3>{items.map((kind) => { const { icon: Icon, label } = nodeOptions[kind]; return <button type="button" className="node-library-item" key={kind} draggable onDragStart={(event) => event.dataTransfer.setData("application/flowpilot-node", kind)} onClick={() => addNode(kind)}><Icon size={17} /> {label}<Plus size={14} /></button>; })}</div>;
                })}
                {choices.length === 0 && <p>No matching nodes.</p>}
              </div>}
            </div>}
            <ReactFlow
              nodes={displayedNodes}
              edges={edges}
              nodeTypes={nodeTypes}
              onInit={(instance) => { flow.current = instance; }}
              onNodeDragStart={checkpoint}
              onNodesChange={onNodesChange}
              onEdgesChange={onEdgesChange}
              onBeforeDelete={async () => { checkpoint(); return !readOnly && !busy; }}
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
              <MiniMap pannable zoomable nodeColor="#6b9b81" className="editor-minimap" />
            </ReactFlow>
            <div className="board-footer">{nodes.length} {nodes.length === 1 ? "node" : "nodes"} · {edges.length} {edges.length === 1 ? "connection" : "connections"}</div>
          </div>
          <aside className="inspector" aria-label="Workflow inspector">
            <button className="button quiet settings-button" onClick={showSettings}><Settings2 size={16} /> Workflow settings</button>
            <fieldset disabled={busy || readOnly}>
              {selectedNode ? (
                <><NodeInspector
                  key={selectedNode.id}
                  node={selectedNode}
                  nodes={nodes}
                  edges={edges}
                  workspaceId={workspaceId}
                  canListCredentials={canListCredentials}
                  onDuplicate={() => { if (selectedNode.data.kind !== "trigger") addNode(selectedNode.data.kind, undefined, selectedNode); }}
                  onChange={(data) => setNodes((current) => current.map((node) => node.id === selectedNode.id ? {
                    ...node, data, ariaLabel: `${data.label} (${nodeOptions[data.kind].label})`,
                  } : node))}
                  onConnect={(target, branch) => connect({ source: selectedNode.id, target, sourceHandle: branch, targetHandle: null })}
                  onRemove={() => {
                    checkpoint();
                    setNodes((current) => current.filter((node) => node.id !== selectedNode.id));
                    setEdges((current) => current.filter((edge) => edge.source !== selectedNode.id && edge.target !== selectedNode.id));
                  }}
                />
                {highlight && recentSteps?.filter((step) => step.node_id === selectedNode.id).map((step) => <details className="node-last-output" key={step.node_id}><summary>Last output · {step.status}</summary>{step.error && <p>{step.error}</p>}<pre>{JSON.stringify(step.output, null, 2)}</pre></details>)}
                </>
              ) : selectedEdge ? (
                <>
                  <h2>Connection</h2>
                  <p className="muted">{nodes.find((node) => node.id === selectedEdge.source)?.data.label} → {nodes.find((node) => node.id === selectedEdge.target)?.data.label}</p>
                  {selectedEdge.data?.branch && <p>Branch: {selectedEdge.data.branch}</p>}
                  <button className="button danger" onClick={() => { checkpoint(); setEdges((current) => current.filter((edge) => edge.id !== selectedEdge.id)); }}><Trash2 size={15} /> Delete connection</button>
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
          workspaceId={workspaceId}
          fileInputs={workflow ? [...new Set(workflow.definition.nodes.flatMap((node) => inputFileKeys(node.config.params)))] : []}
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

function RunDialog({ busy, workspaceId, fileInputs, value, error, onChange, onClose, onRun }: {
  busy: boolean;
  workspaceId: string;
  fileInputs: string[];
  value: string;
  error: string;
  onChange: (value: string) => void;
  onClose: () => void;
  onRun: (event: FormEvent) => void;
}) {
  const files = useQuery({ queryKey: ["files", workspaceId], queryFn: productApi(workspaceId).files, enabled: !!fileInputs.length });
  let input: Record<string, unknown> = {};
  try {
    const parsed: unknown = JSON.parse(value);
    if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) input = parsed as Record<string, unknown>;
  } catch { /* The advanced input field can repair incomplete JSON. */ }
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => { dialog.current?.showModal(); }, []);
  return (
    <dialog ref={dialog} className="run-dialog" aria-labelledby="run-title" onCancel={(event) => { event.preventDefault(); onClose(); }}>
      <form onSubmit={onRun}>
        <div className="dialog-header"><h2 id="run-title">Run workflow</h2><button type="button" className="icon-button" aria-label="Close run dialog" disabled={busy} onClick={onClose}><X size={20} /></button></div>
        {fileInputs.length > 0 && <>
          {fileInputs.map((key) => <label className="field" key={key}>{key === "file_id" ? "Input file" : key.replaceAll("_", " ")}<select required value={typeof input[key] === "string" ? input[key] : ""} disabled={busy} onChange={(event) => onChange(JSON.stringify({ ...input, [key]: event.target.value }, null, 2))}><option value="">Choose a workspace file</option>{files.data?.map((file) => <option key={file.id} value={file.id}>{file.filename}</option>)}</select></label>)}
          {files.error && <p className="notice failure" role="alert">{files.error.message}</p>}
        </>}
        <details open={!fileInputs.length || undefined}><summary>Advanced workflow input</summary><label className="field">JSON input<textarea rows={8} value={value} disabled={busy} onChange={(event) => onChange(event.target.value)} spellCheck={false} /></label></details>
        {error && <p className="notice failure" role="alert">{error}</p>}
        <div className="dialog-actions">
          <button type="button" className="button secondary" disabled={busy} onClick={onClose}>Cancel</button>
          <button type="submit" className="button primary" disabled={busy}><Play size={15} /> {busy ? "Starting…" : "Start execution"}</button>
        </div>
      </form>
    </dialog>
  );
}
