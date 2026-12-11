import { Handle, MarkerType, Position, type Connection, type Edge, type Node, type NodeProps } from "@xyflow/react";
import { Braces, GitFork, Globe, Layers, Workflow, Wrench, Zap } from "lucide-react";
import type { Branch, Json, NodeKind, WorkflowDraft, WorkflowEdge, WorkflowNode } from "./api";

export const nodeOptions = {
  trigger: { label: "Trigger", icon: Zap },
  transform: { label: "Transform", icon: Braces },
  condition: { label: "Condition", icon: GitFork },
  http: { label: "HTTP request", icon: Globe },
  integration: { label: "Integration", icon: Wrench },
  for_each: { label: "For each", icon: Layers },
  subworkflow: { label: "Subworkflow", icon: Workflow },
} satisfies Record<NodeKind, { label: string; icon: typeof Zap }>;

type ConfigFields = Partial<Record<"value" | "left" | "right" | "operator" | "url" | "method" | "body" | "retries" | "on_error" | "advanced", string>>;
export type BoardNode = Node<{ kind: NodeKind; label: string; fields: ConfigFields; executionStatus?: "succeeded" | "failed" | "skipped" | "handled" }, "workflow">;
export type BoardEdge = Edge<{ branch: Branch }>;

export function jsonValue(source: string, label: string): Json {
  try {
    return JSON.parse(source) as Json;
  } catch {
    throw new Error(`${label} must be valid JSON.`);
  }
}

export const exampleInput = '{\n  "customer": "Acme",\n  "priority": "high"\n}';

export const exampleWorkflow: WorkflowDraft = {
  name: "New workflow",
  schedule_seconds: null,
  definition: {
    nodes: [
      { id: "trigger", type: "trigger", label: "Trigger", position: { x: 40, y: 140 }, config: {} },
      { id: "priority", type: "condition", label: "Check priority", position: { x: 315, y: 140 }, config: { left: "{{input.priority}}", operator: "eq", right: "high" } },
      { id: "urgent", type: "transform", label: "Escalate", position: { x: 620, y: 45 }, config: { value: { customer: "{{input.customer}}", route: "urgent" } } },
      { id: "standard", type: "transform", label: "Standard queue", position: { x: 620, y: 240 }, config: { value: { customer: "{{input.customer}}", route: "standard" } } },
    ],
    edges: [
      { source: "trigger", target: "priority", branch: null },
      { source: "priority", target: "urgent", branch: "true" },
      { source: "priority", target: "standard", branch: "false" },
    ],
  },
};

export const blankWorkflow: WorkflowDraft = {
  name: "New workflow",
  schedule_seconds: null,
  definition: { nodes: exampleWorkflow.definition.nodes.slice(0, 1), edges: [] },
};

export const advancedKinds = ["integration", "for_each", "subworkflow"] as const;
export function isAdvanced(kind: NodeKind): boolean {
  return kind === "integration" || kind === "for_each" || kind === "subworkflow";
}

export function toBoardNode(node: WorkflowNode): BoardNode {
  const fields: ConfigFields = {};
  for (const key of ["value", "left", "right", "body"] as const) {
    if (Object.hasOwn(node.config, key)) fields[key] = JSON.stringify(node.config[key], null, 2);
  }
  for (const key of ["url", "method", "operator", "retries", "on_error"] as const) {
    if (Object.hasOwn(node.config, key)) fields[key] = String(node.config[key]);
  }
  if (isAdvanced(node.type)) fields.advanced = JSON.stringify(node.config, null, 2);
  return {
    id: node.id,
    type: "workflow",
    position: node.position,
    deletable: node.type !== "trigger",
    data: { kind: node.type, label: node.label, fields },
    ariaLabel: `${node.label} (${nodeOptions[node.type].label})`,
  };
}

export function fromBoardNode(node: BoardNode): WorkflowNode {
  const { fields, kind, label } = node.data;
  let config: WorkflowNode["config"] = {};
  if (kind === "transform") config = { value: jsonValue(fields.value ?? "", `${label} value`) };
  if (kind === "condition") config = {
    left: jsonValue(fields.left ?? "", `${label} left operand`),
    right: jsonValue(fields.right ?? "", `${label} right operand`),
    operator: fields.operator ?? "eq",
  };
  if (kind === "http") {
    config = { method: fields.method ?? "GET", url: fields.url?.trim() ?? "", retries: Number(fields.retries ?? 0) };
    if (fields.on_error === "output") config.on_error = fields.on_error;
    if (fields.body?.trim()) config.body = jsonValue(fields.body, `${label} request body`);
  }
  if (isAdvanced(kind)) {
    const value = jsonValue(fields.advanced ?? "", `${label} configuration`);
    if (value === null || typeof value !== "object" || Array.isArray(value)) {
      throw new Error(`${label} configuration must be a JSON object.`);
    }
    config = value;
  }
  if (!label.trim()) throw new Error("Each node needs a name.");
  return { id: node.id, type: kind, position: node.position, label: label.trim(), config };
}

export function toBoardEdge(edge: WorkflowEdge): BoardEdge {
  const color = edge.branch === "true" ? "#23845e" : edge.branch === "false" ? "#b2653a" : "#717b89";
  return {
    id: JSON.stringify([edge.source, edge.target, edge.branch]),
    source: edge.source,
    target: edge.target,
    sourceHandle: edge.branch,
    label: edge.branch ?? undefined,
    labelShowBg: true,
    labelBgPadding: [6, 3],
    labelBgBorderRadius: 5,
    labelBgStyle: { fill: "#fff" },
    labelStyle: { fill: color, fontWeight: 700, fontSize: 11 },
    data: { branch: edge.branch },
    type: "smoothstep",
    markerEnd: { type: MarkerType.ArrowClosed, color },
    style: { stroke: color, strokeWidth: 2 },
  };
}

export function fromBoardEdge(edge: BoardEdge): WorkflowEdge {
  return { source: edge.source, target: edge.target, branch: edge.data?.branch ?? null };
}

export function connectionError(nodes: BoardNode[], edges: BoardEdge[], connection: Connection) {
  const source = nodes.find((node) => node.id === connection.source);
  const target = nodes.find((node) => node.id === connection.target);
  if (!source || !target || source.id === target.id || target.data.kind === "trigger") {
    return "Choose two different nodes. The trigger has no input.";
  }
  if (edges.some((edge) => edge.source === source.id && edge.target === target.id && (edge.sourceHandle ?? null) === connection.sourceHandle)) {
    return "That connection already exists.";
  }

  const reachable = new Set([target.id]);
  const pending = [target.id];
  while (pending.length) {
    const current = pending.pop();
    for (const edge of edges) {
      if (edge.source === current && !reachable.has(edge.target)) {
        reachable.add(edge.target);
        pending.push(edge.target);
      }
    }
  }
  return reachable.has(source.id) ? "Workflows cannot contain cycles." : null;
}

export function WorkflowCard({ data, selected }: NodeProps<BoardNode>) {
  const { icon: Icon, label } = nodeOptions[data.kind];
  return (
    <div className={`workflow-card node-${data.kind}${selected ? " is-selected" : ""}${data.executionStatus ? ` node-execution-${data.executionStatus}` : ""}`}>
      {data.kind !== "trigger" && <Handle type="target" position={Position.Left} aria-label="Input" />}
      <span className="node-icon"><Icon size={19} strokeWidth={2} /></span>
      <div><strong>{data.label || label}</strong><small>{data.executionStatus ? `${label} · ${data.executionStatus}` : label}</small></div>
      {data.kind === "condition" ? (
        <>
          <Handle type="source" position={Position.Right} id="true" className="handle-true" aria-label="True output" />
          <Handle type="source" position={Position.Right} id="false" className="handle-false" aria-label="False output" />
        </>
      ) : <Handle type="source" position={Position.Right} aria-label="Output" />}
    </div>
  );
}

export const nodeTypes = { workflow: WorkflowCard };
