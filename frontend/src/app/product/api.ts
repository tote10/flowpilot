import { ApiError, baseUrl, request, requestResponse, workspacePath, type Execution, type Json, type WorkflowDraft, type WorkspaceFile } from "../workflows/api";

export type Page<T> = { items: T[]; offset: number; limit: number; has_more: boolean };
export type WorkflowSummary = { id: string; name: string; draft_version: number; published_version: number | null; next_run_at: string | null; updated_at: string; last_execution_status: Execution["status"] | null; last_execution_id: string | null };
export type ExecutionSummary = Pick<Execution, "id" | "workflow_id" | "created_at" | "started_at" | "finished_at" | "status" | "trigger"> & { workflow_name: string };
export type Schedule = { id: string; name: string; next_run_at: string; published_version: number; schedule_seconds: number | null; cron: string | null; timezone: string | null };
export type Statistics = { workflows: number; scheduled_workflows: number; stored_files: number; stored_bytes: number; executions: Record<string, number> };
export type FileLimits = { max_bytes: number; workspace_bytes: number; workspace_files: number; retention_days: number };
export type FileProfile = { columns: { name: string; type: string; suggestions?: Json[] }[]; rows: Json[][]; total: number; sample_count: number; max_columns: number; delimiter?: string; encoding?: string };
export type Template = {
  id: string; name: string; category: string; files: { input: string; sample: string }[];
  parameters: Record<string, string>; configuration: string[]; credentials: { node_id: string; kind: string }[];
  connectors: string[]; sample_input: Record<string, Json>; expected: string;
};
export type TemplateDetail = Template & { workflow: WorkflowDraft };
export type Schema = {
  type?: string; title?: string; description?: string; enum?: Json[]; default?: Json; const?: Json;
  $ref?: string; $defs?: Record<string, Schema>; oneOf?: Schema[];
  properties?: Record<string, Schema>; required?: string[]; anyOf?: Schema[]; items?: Schema;
  minLength?: number; maxLength?: number; maxItems?: number; minimum?: number; maximum?: number; format?: string;
};
export type Connector = { key: string; credential_kind: string | null; config_schema: Schema; output_schema: Schema };
export type Credential = { id: string; name: string; kind: string; updated_at: string };
export type Key = { id: string; name: string; scopes: string[]; expires_at: string | null; revoked_at: string | null };
export type Audit = { id: string; action: string; user_id: string | null; api_key_id: string | null; resource_id: string | null; created_at: string };

function params(values: Record<string, string | number | undefined>) {
  const result = new URLSearchParams();
  Object.entries(values).forEach(([key, value]) => { if (value !== undefined && value !== "") result.set(key, String(value)); });
  return result.toString();
}

export const catalogApi = {
  templates: () => request<Template[]>("/templates"),
  template: (id: string) => request<TemplateDetail>(`/templates/${encodeURIComponent(id)}`),
  sample: async (id: string, name: string) => (await requestResponse(`/templates/${encodeURIComponent(id)}/samples/${encodeURIComponent(name)}`)).blob(),
  connectors: () => request<Connector[]>("/connectors"),
};

export function productApi(workspace: string) {
  const headers = { "X-Workspace-Id": workspace };
  const path = workspacePath(workspace);
  const send = <T>(route: string, method = "GET", body?: unknown) => request<T>(route, method, body, headers);
  return {
    stats: () => send<Statistics>(`${path}/stats`),
    workflows: (limit = 15, offset = 0, q?: string, state?: string, sort?: string) => send<Page<WorkflowSummary>>(`/workflows/summaries?${params({ limit, offset, q, state, sort })}`),
    executions: (limit = 15, offset = 0, status?: string, workflow_id?: string) => send<Page<ExecutionSummary>>(`/executions?${params({ limit, offset, status, workflow_id })}`),
    schedules: (limit = 15, offset = 0) => send<Page<Schedule>>(`/schedules?${params({ limit, offset })}`),
    files: () => send<WorkspaceFile[]>("/files"),
    profile: (file_id: string) => send<FileProfile>("/files/studio/profile", "POST", { file_id, format: "csv", header: true }),
    limits: () => send<FileLimits>("/files/limits"),
    credentials: (kind?: string, limit = 100, offset = 0) => send<Credential[]>(`${path}/credentials?${params({ kind, limit, offset })}`),
    createCredential: (name: string, kind: string, secret: Record<string, Json>) => send<Credential>(`${path}/credentials`, "POST", { name, kind, secret: Object.keys(secret).length === 1 && typeof secret.token === "string" && ["google_sheets_oauth", "slack_webhook", "discord_webhook", "telegram_bot"].includes(kind) ? secret.token : JSON.stringify(secret) }),
    removeCredential: (id: string) => send<void>(`${path}/credentials/${encodeURIComponent(id)}`, "DELETE"),
    keys: () => send<Key[]>(`${path}/api-keys`),
    issueKey: (name: string, scopes: string[]) => send<Key & { token: string }>(`${path}/api-keys`, "POST", { name, scopes }),
    revokeKey: (id: string) => send<void>(`${path}/api-keys/${encodeURIComponent(id)}`, "DELETE"),
    revokeInvitation: (id: string) => send<void>(`${path}/invitations/${encodeURIComponent(id)}`, "DELETE"),
    audit: (limit = 20, offset = 0) => send<Audit[]>(`${path}/audit?${params({ limit, offset })}`),
    upload: (file: File, progress: (percent: number) => void) => new Promise<WorkspaceFile>((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open("POST", `${baseUrl}/files/raw?filename=${encodeURIComponent(file.name)}`);
      xhr.withCredentials = true;
      xhr.responseType = "json";
      xhr.timeout = 70_000;
      xhr.setRequestHeader("X-Workspace-Id", workspace);
      xhr.setRequestHeader("X-FlowPilot-CSRF", "1");
      xhr.setRequestHeader("Content-Type", "application/octet-stream");
      xhr.upload.onprogress = (event) => { if (event.lengthComputable) progress(Math.round(event.loaded * 100 / event.total)); };
      xhr.onload = () => {
        if (xhr.status === 401) window.dispatchEvent(new Event("flowpilot-session-expired"));
        if (xhr.status === 201) resolve(xhr.response as WorkspaceFile);
        else reject(new ApiError(xhr.status, typeof xhr.response?.detail === "string" ? xhr.response.detail : `Upload failed (HTTP ${xhr.status}). Check the file name and size.`));
      };
      xhr.onerror = () => reject(new Error("The upload connection was interrupted. Try again."));
      xhr.ontimeout = () => reject(new Error("The upload timed out. Try again."));
      xhr.send(file);
    }),
  };
}
