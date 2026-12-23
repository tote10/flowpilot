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
    status: "succeeded" | "failed" | "skipped" | "handled" | "running";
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

export const baseUrl = (process.env.NEXT_PUBLIC_FLOWPILOT_API_URL || "http://localhost:8000/api/v1")
  .replace(/\/$/, "");

export class ApiError extends Error {
  constructor(readonly status: number, message: string, readonly contractMismatch = false) { super(message); }
}

export async function requestResponse(path: string, method = "GET", payload?: unknown, extraHeaders?: HeadersInit): Promise<Response> {
  let response: Response;
  const headers = new Headers(extraHeaders);
  const binary = payload instanceof Blob;
  if (payload !== undefined) headers.set("Content-Type", binary ? "application/octet-stream" : "application/json");
  if (method !== "GET") headers.set("X-FlowPilot-CSRF", "1");
  try {
    response = await fetch(`${baseUrl}${path}`, {
      method,
      cache: "no-store",
      credentials: "include",
      referrerPolicy: "no-referrer",
      headers,
      body: binary ? payload : payload !== undefined ? JSON.stringify(payload) : undefined,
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
    const route = path.split("?")[0];
    const expectedCollection = method === "GET" && /^(?:\/(?:workflows\/summaries|templates|files(?:\/limits)?|executions|schedules)|\/workspaces\/[^/]+\/stats)$/.test(route);
    const contractMismatch = expectedCollection && (
      response.status === 404 && detail === "Not Found"
      || route === "/workflows/summaries" && response.status === 422 && Array.isArray(detail)
      && detail.some((item) => item?.type === "uuid_parsing" && Array.isArray(item?.loc) && item.loc.join(".") === "path.workflow_id")
    );
    if (typeof detail === "string") throw new ApiError(response.status, detail, contractMismatch);
    if (Array.isArray(detail)) {
      const messages = detail.flatMap((item) => {
        if (typeof item?.msg !== "string") return [];
        const location = Array.isArray(item?.loc) ? item.loc.slice(1).join(".") : "";
        return location ? `${location}: ${item.msg}` : item.msg;
      });
      if (messages.length) throw new ApiError(response.status, messages.join("\n"), contractMismatch);
    }
    throw new ApiError(response.status, `The FlowPilot API returned HTTP ${response.status}.`);
  }

  return response;
}

export async function request<T>(path: string, method = "GET", payload?: unknown, extraHeaders?: HeadersInit): Promise<T> {
  const response = await requestResponse(path, method, payload, extraHeaders);
  const content = await response.text();
  return content ? JSON.parse(content) : undefined as T;
}

const workflowPath = (id: string) => `/workflows/${encodeURIComponent(id)}`;
export const workspacePath = (id: string) => `/workspaces/${encodeURIComponent(id)}`;
const executionPath = (id: string) => `/executions/${encodeURIComponent(id)}`;

export interface WorkspaceFile {
  id: string;
  filename: string;
  media_type: string;
  created_at: string;
  size: number;
  expires_at: string;
}

export function fileApi(workspaceId: string) {
  const headers = { "X-Workspace-Id": workspaceId };
  const path = (id: string) => `/files/${encodeURIComponent(id)}`;
  return {
    list: () => request<WorkspaceFile[]>("/files", "GET", undefined, headers),
    limits: () => request<{ max_bytes: number }>("/files/limits", "GET", undefined, headers),
    upload: (file: File) =>
      request<WorkspaceFile>(`/files/raw?filename=${encodeURIComponent(file.name)}`, "POST", file, headers),
    remove: (id: string) => request<void>(path(id), "DELETE", undefined, headers),
    download: async (id: string) => (await requestResponse(path(id), "GET", undefined, headers)).blob(),
  };
}

export interface ServerSentEvent {
  type: string;
  data: string;
}

/** Extract complete Server-Sent Event frames while retaining an incomplete trailing frame. */
export function takeSseFrames(buffer: string): { events: ServerSentEvent[]; remainder: string } {
  // Keep a trailing CR until the next chunk arrives so a split CRLF is not
  // mistaken for two line endings.
  const normalized = buffer.replace(/\r\n/g, "\n").replace(/\r(?!$)/g, "\n");
  const events: ServerSentEvent[] = [];
  let remainder = normalized;
  let boundary = remainder.indexOf("\n\n");

  while (boundary !== -1) {
    const frame = remainder.slice(0, boundary);
    remainder = remainder.slice(boundary + 2);
    let type = "message";
    const data: string[] = [];

    for (const line of frame.split("\n")) {
      if (!line || line.startsWith(":")) continue;
      const separator = line.indexOf(":");
      const field = separator === -1 ? line : line.slice(0, separator);
      const value = separator === -1 ? "" : line.slice(separator + 1).replace(/^ /, "");
      if (field === "event") type = value;
      else if (field === "data") data.push(value);
    }

    if (data.length) events.push({ type, data: data.join("\n") });
    boundary = remainder.indexOf("\n\n");
  }

  return { events, remainder };
}

export async function watchExecution(
  workspaceId: string,
  executionId: string,
  signal: AbortSignal,
  onSnapshot: (execution: Execution) => void,
): Promise<void> {
  let reconnect = true;
  while (reconnect && !signal.aborted) {
    reconnect = false;
    const response = await fetch(`${baseUrl}${executionPath(executionId)}/events`, {
      cache: "no-store",
      credentials: "include",
      referrerPolicy: "no-referrer",
      headers: { Accept: "text/event-stream", "X-Workspace-Id": workspaceId },
      signal,
    });
    if (response.status === 401) {
      window.dispatchEvent(new Event("flowpilot-session-expired"));
    }
    if (!response.ok || !response.headers.get("Content-Type")?.startsWith("text/event-stream")) {
      await response.body?.cancel();
      return;
    }
    const reader = response.body?.pipeThrough(new TextDecoderStream()).getReader();
    if (!reader) return;
    try {
      let buffer = "";
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        const parsed = takeSseFrames(buffer + value);
        buffer = parsed.remainder;
        for (const event of parsed.events) {
          if (event.type === "execution") {
            onSnapshot(JSON.parse(event.data) as Execution);
          } else if (event.type === "reconnect") {
            reconnect = true;
          }
        }
      }
    } finally {
      await reader.cancel();
    }
  }
}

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
    workflow: (id: string) => send<Workflow>(workflowPath(id)),
    versions: (id: string) => send<WorkflowVersion[]>(`${workflowPath(id)}/versions`),
    workflows: () => send<Workflow[]>("/workflows"),
    save: (id: string | undefined, draft: WorkflowDraft) =>
      id ? send<Workflow>(workflowPath(id), "PUT", draft) : send<Workflow>("/workflows", "POST", draft),
    saveDraft: (id: string, draft: WorkflowDraft, expectedVersion?: number) => send<Workflow>(`${workflowPath(id)}/draft${expectedVersion ? `?expected_version=${expectedVersion}` : ""}`, "PUT", draft),
    publish: (id: string, expectedVersion?: number) => send<Workflow>(`${workflowPath(id)}/publish${expectedVersion ? `?expected_version=${expectedVersion}` : ""}`, "POST"),
    remove: (id: string) => send<void>(workflowPath(id), "DELETE"),
    run: (id: string, input: Json) => send<Execution>(`${workflowPath(id)}/run`, "POST", { input }),
    executions: (id: string, limit: number, offset: number) =>
      send<Execution[]>(`${workflowPath(id)}/executions?limit=${limit}&offset=${offset}`),
    execution: (id: string) => send<Execution>(executionPath(id)),
    cancel: (id: string) => send<Execution>(`${executionPath(id)}/cancel`, "POST"),
    replay: (id: string) => send<Execution>(`${executionPath(id)}/replay`, "POST"),
    webhookUrl: (id: string) => {
      const path = `${baseUrl}/webhooks/${encodeURIComponent(id)}`;
      return path.startsWith("/") && typeof window !== "undefined" ? new URL(path, window.location.origin).href : path;
    },
    enableWebhook: (id: string) => send<{ token: string }>(`${workflowPath(id)}/webhook`, "POST"),
    disableWebhook: (id: string) => send<void>(`${workflowPath(id)}/webhook`, "DELETE"),
  };
}

export interface WorkflowVersion { number: number; name: string; created_at: string; published_at: string | null }
