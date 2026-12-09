export type Json = null | boolean | number | string | Json[] | { [key: string]: Json };
export type NodeKind = "trigger" | "transform" | "condition" | "http" | "integration" | "for_each" | "subworkflow";
export type Branch = "true" | "false" | null;

export interface WorkflowNode {
  id: string;
  type: NodeKind;
  label: string;
  position: { x: number; y: number };
  config: Record<string, Json>;
}

export interface WorkflowEdge {
  source: string;
  target: string;
  branch: Branch;
}

export interface WorkflowDraft {
  name: string;
  definition: { nodes: WorkflowNode[]; edges: WorkflowEdge[]; parallelism?: number };
  schedule_seconds: number | null;
  cron?: string | null;
  timezone?: string | null;
  timeout_seconds?: number;
}

export interface Workflow extends WorkflowDraft {
  id: string;
  webhook_enabled: boolean;
  draft_version?: number;
  published_version?: number | null;
  created_at: string;
  updated_at: string;
}

export interface Execution {
  id: string;
  workflow_id: string;
  trigger: "manual" | "webhook" | "schedule" | "replay";
  status: "queued" | "running" | "succeeded" | "failed" | "cancelled";
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  input: Json;
  steps: {
    node_id: string;
    status: "succeeded" | "failed" | "skipped";
    attempts: number;
    output: Json;
    error: string | null;
  }[];
  error: string | null;
}

export interface Account { id: string; email: string }
export type Role = "owner" | "admin" | "editor" | "viewer";
export type InviteRole = Exclude<Role, "owner">;
export interface Workspace { id: string; name: string; role: Role }
export interface Member extends Account { role: Role }
export interface Invitation { id: string; token: string; expires_at: string }

const baseUrl = (process.env.NEXT_PUBLIC_FLOWPILOT_API_URL || "http://localhost:8000/api/v1")
  .replace(/\/$/, "");

export class ApiError extends Error {
  constructor(readonly status: number, message: string) { super(message); }
}

async function request<T>(path: string, method = "GET", payload?: unknown, extraHeaders?: HeadersInit): Promise<T> {
  let response: Response;
  const headers = new Headers(extraHeaders);
  if (payload !== undefined) headers.set("Content-Type", "application/json");
  if (method !== "GET") headers.set("X-FlowPilot-CSRF", "1");
  try {
    response = await fetch(`${baseUrl}${path}`, {
      method,
      cache: "no-store",
      credentials: "include",
      referrerPolicy: "no-referrer",
      headers,
      body: payload !== undefined ? JSON.stringify(payload) : undefined,
    });
  } catch {
    throw new Error("Could not reach the FlowPilot API. Check that the backend is running.");
  }

  if (!response.ok) {
    if (response.status === 401 && !path.startsWith("/auth/")) {
      window.dispatchEvent(new Event("flowpilot-session-expired"));
    }
    const failure = await response.json().catch(() => null);
    const detail: unknown = failure?.detail;
    if (typeof detail === "string") throw new ApiError(response.status, detail);
    if (Array.isArray(detail)) {
      const messages = detail.flatMap((item) => {
        if (typeof item?.msg !== "string") return [];
        const location = Array.isArray(item?.loc) ? item.loc.slice(1).join(".") : "";
        return location ? `${location}: ${item.msg}` : item.msg;
      });
      if (messages.length) throw new ApiError(response.status, messages.join("\n"));
    }
    throw new ApiError(response.status, `The FlowPilot API returned HTTP ${response.status}.`);
  }

  const content = await response.text();
  return content ? JSON.parse(content) : undefined as T;
}

const workflowPath = (id: string) => `/workflows/${encodeURIComponent(id)}`;
const workspacePath = (id: string) => `/workspaces/${encodeURIComponent(id)}`;

export const accountApi = {
  account: async () => {
    try { return await request<Account>("/auth/me"); }
    catch (error) { if (error instanceof ApiError && error.status === 401) return null; throw error; }
  },
  login: (email: string, password: string) => request<Account>("/auth/login", "POST", { email, password }),
  bootstrap: (email: string, password: string, token: string) =>
    request<Account>("/auth/bootstrap", "POST", { email, password }, { "X-Bootstrap-Token": token }),
  logout: () => request<void>("/auth/logout", "POST"),
  requestReset: (email: string) => request<void>("/auth/password-reset/request", "POST", { email }),
  resetPassword: (token: string, password: string) => request<void>("/auth/password-reset/confirm", "POST", { token, password }),
  acceptInvitation: (token: string, password?: string) => request<Account>("/auth/invitations/accept", "POST", { token, password }),
  workspaces: () => request<Workspace[]>("/workspaces"),
  createWorkspace: (name: string) => request<Workspace>("/workspaces", "POST", { name }),
  members: (id: string) => request<Member[]>(`${workspacePath(id)}/members`),
  invite: (id: string, email: string, role: InviteRole) =>
    request<Invitation>(`${workspacePath(id)}/invitations`, "POST", { email, role }),
  changeRole: (id: string, member: string, role: InviteRole) =>
    request<Member>(`${workspacePath(id)}/members/${encodeURIComponent(member)}`, "PATCH", { role }),
  removeMember: (id: string, member: string) =>
    request<void>(`${workspacePath(id)}/members/${encodeURIComponent(member)}`, "DELETE"),
};

export function workflowApi(workspaceId: string) {
  const send = <T>(path: string, method = "GET", body?: unknown) =>
    request<T>(path, method, body, { "X-Workspace-Id": workspaceId });
  return {
    workflows: () => send<Workflow[]>("/workflows"),
    save: (id: string | undefined, draft: WorkflowDraft) =>
      id ? send<Workflow>(workflowPath(id), "PUT", draft) : send<Workflow>("/workflows", "POST", draft),
    saveDraft: (id: string, draft: WorkflowDraft) => send<Workflow>(`${workflowPath(id)}/draft`, "PUT", draft),
    publish: (id: string) => send<Workflow>(`${workflowPath(id)}/publish`, "POST"),
    remove: (id: string) => send<void>(workflowPath(id), "DELETE"),
    run: (id: string, input: Json) => send<Execution>(`${workflowPath(id)}/run`, "POST", { input }),
    executions: (id: string, limit: number, offset: number) =>
      send<Execution[]>(`${workflowPath(id)}/executions?limit=${limit}&offset=${offset}`),
    execution: (id: string) => send<Execution>(`/executions/${encodeURIComponent(id)}`),
    cancel: (id: string) => send<Execution>(`/executions/${encodeURIComponent(id)}/cancel`, "POST"),
    replay: (id: string) => send<Execution>(`/executions/${encodeURIComponent(id)}/replay`, "POST"),
    webhookUrl: (id: string) => {
      const path = `${baseUrl}/webhooks/${encodeURIComponent(id)}`;
      return path.startsWith("/") && typeof window !== "undefined" ? new URL(path, window.location.origin).href : path;
    },
    enableWebhook: (id: string) => send<{ token: string }>(`${workflowPath(id)}/webhook`, "POST"),
    disableWebhook: (id: string) => send<void>(`${workflowPath(id)}/webhook`, "DELETE"),
  };
}
