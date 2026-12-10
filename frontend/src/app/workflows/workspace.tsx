"use client";

import { QueryClient, QueryClientProvider, useQuery, useQueryClient } from "@tanstack/react-query";
import { FlaskConical, LogOut, Plus, UserRoundPlus, UsersRound, Workflow as WorkflowIcon } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { accountApi, workflowApi, type Account, type Workflow, type Workspace } from "./api";
import { AuthPanel, Brand, captureAuthLink, clearAuthLink } from "./auth";
import { WorkflowEditor } from "./editor";
import { blankWorkflow, exampleWorkflow } from "./graph";
import { canManageWorkspace, CreateWorkspaceDialog, WorkspaceMembers } from "./workspace-admin";
import { WorkspaceFiles } from "./workspace-files";

type Selection = { kind: "saved"; id: string } | { kind: "draft"; key: number; example: boolean };

export function WorkflowWorkspace() {
  const [client] = useState(() => new QueryClient({ defaultOptions: { queries: { retry: false } } }));
  return <QueryClientProvider client={client}><SessionWorkspace /></QueryClientProvider>;
}

function SessionWorkspace() {
  const queryClient = useQueryClient();
  const session = useQuery({ queryKey: ["account"], queryFn: accountApi.account, staleTime: 30_000, refetchInterval: 60_000 });
  const [link, setLink] = useState(captureAuthLink);
  const [logoutError, setLogoutError] = useState("");
  useEffect(() => {
    clearAuthLink();
    const refresh = () => { void queryClient.invalidateQueries({ queryKey: ["account"] }); };
    window.addEventListener("flowpilot-session-expired", refresh);
    return () => window.removeEventListener("flowpilot-session-expired", refresh);
  }, [queryClient]);

  function setAccount(account: Account | null) {
    queryClient.removeQueries({ predicate: (query) => query.queryKey[0] !== "account" });
    queryClient.setQueryData(["account"], account);
  }

  async function signOut() {
    setLogoutError("");
    await accountApi.logout();
    setAccount(null);
  }

  if (session.isPending || session.isError) {
    return <main className="auth-shell"><div className="auth-content"><Brand /><div className="auth-card">
      {session.isPending ? <p role="status">Checking your session…</p> : <>
        <p className="notice failure" role="alert">{session.error.message}</p>
        <button className="button secondary" onClick={() => void session.refetch()}>Retry connection</button>
      </>}
    </div></div></main>;
  }
  if (!session.data || link) {
    return <AuthPanel
      account={session.data}
      link={link}
      onAccount={setAccount}
      onAccepted={(account) => { setAccount(account); setLink(null); }}
      onCancel={() => setLink(null)}
      onSignOut={signOut}
    />;
  }
  return <WorkspaceShell
    key={session.data.id}
    account={session.data}
    logoutError={logoutError}
    onLogout={() => { void signOut().catch((failure: unknown) => setLogoutError(failure instanceof Error ? failure.message : "Could not sign out.")); }}
    onAcceptInvite={() => setLink({ mode: "invite", token: "" })}
  />;
}

function WorkspaceShell({ account, logoutError, onLogout, onAcceptInvite }: {
  account: Account; logoutError: string; onLogout: () => void; onAcceptInvite: () => void;
}) {
  const client = useQueryClient();
  const workspaces = useQuery({ queryKey: ["workspaces", account.id], queryFn: accountApi.workspaces });
  const [selection, setSelection] = useState<string | null>(null);
  const [dirty, setDirty] = useState(false);
  const [dialog, setDialog] = useState<"create" | "members" | "files" | null>(null);
  const available = workspaces.data ?? [];
  const current = available.find((workspace) => workspace.id === selection) ?? available[0];

  function canLeave() {
    return !dirty || window.confirm("Discard the unsaved changes to this workflow?");
  }

  function switchTo(id: string) {
    if (id === current?.id || !canLeave()) return;
    setDirty(false);
    setSelection(id);
  }

  function add(workspace: Workspace) {
    client.setQueryData<Workspace[]>(["workspaces", account.id], (existing = []) => [...existing, workspace]);
    setDirty(false);
    setSelection(workspace.id);
    setDialog(null);
  }

  const workspaceTools = (
    <div className="workspace-tools">
      {available.length > 0 && <label className="field workspace-select">Workspace<select value={current?.id} onChange={(event) => switchTo(event.target.value)}>
        {available.map(({ id, name }) => <option key={id} value={id}>{name}</option>)}
      </select></label>}
      <div className="workspace-links">
        <button className="button sidebar-example" onClick={() => { if (canLeave()) setDialog("create"); }}><Plus size={15} /> New workspace</button>
        {current && canManageWorkspace(current) && <button className="button sidebar-example" onClick={() => setDialog("members")}><UsersRound size={15} /> Members</button>}
        {current && <button className="button sidebar-example" onClick={() => setDialog("files")}>Files</button>}
      </div>
    </div>
  );
  const accountTools = (
    <div className="account-tools">
      <div className="account-email" title={account.email}>{account.email}</div>
      {current && <div className="account-role">{current.role}</div>}
      {logoutError && <p className="notice failure" role="alert">{logoutError}</p>}
      <button className="button sidebar-example" onClick={() => { if (canLeave()) onAcceptInvite(); }}><UserRoundPlus size={15} /> Accept invitation</button>
      <button className="button sidebar-example" onClick={() => { if (canLeave()) onLogout(); }}><LogOut size={15} /> Sign out</button>
    </div>
  );

  return (
    <>
      {current ? <WorkspaceContent
        key={current.id}
        workspace={current}
        workspaceTools={workspaceTools}
        accountTools={accountTools}
        dirty={dirty}
        onDirty={setDirty}
      /> : (
        <div className="app-shell">
          <aside className="sidebar"><Brand />{workspaceTools}<div className="sidebar-content" />{accountTools}</aside>
          <main>
            {workspaces.isPending ? <div className="empty" role="status">Loading workspaces…</div>
              : workspaces.isError ? <div className="notice failure workspace-error" role="alert"><span>{workspaces.error.message}</span><button className="button secondary" onClick={() => void workspaces.refetch()}>Retry connection</button></div>
                : <div className="empty"><WorkflowIcon size={25} /><p>No workspaces yet</p><button className="button primary" onClick={() => setDialog("create")}><Plus size={15} /> Create workspace</button></div>}
          </main>
        </div>
      )}
      {dialog === "create" && <CreateWorkspaceDialog onCreate={add} onClose={() => setDialog(null)} />}
      {dialog === "members" && current && <WorkspaceMembers workspace={current} onClose={() => setDialog(null)} />}
      {dialog === "files" && current && <WorkspaceFiles workspace={current} onClose={() => setDialog(null)} />}
    </>
  );
}

function WorkspaceContent({ workspace, workspaceTools, accountTools, dirty, onDirty }: {
  workspace: Workspace; workspaceTools: ReactNode; accountTools: ReactNode; dirty: boolean; onDirty: (dirty: boolean) => void;
}) {
  const queryClient = useQueryClient();
  const workflowsKey = ["workflows", workspace.id];
  const workflows = useQuery({ queryKey: workflowsKey, queryFn: workflowApi(workspace.id).workflows });
  const [selection, setSelection] = useState<Selection | null>(null);
  const draftCount = useRef(0);
  const readOnly = workspace.role === "viewer";

  const list = workflows.data ?? [];
  const current = selection ?? (list.length
    ? { kind: "saved", id: list[0].id }
    : { kind: "draft", key: 0, example: !readOnly });
  const workflow = current.kind === "saved" ? list.find((item) => item.id === current.id) : undefined;
  const example = current.kind === "draft" && current.example;

  function select(next: Selection) {
    if (next.kind === "saved" && next.id === workflow?.id) return;
    if (dirty && !window.confirm("Discard the unsaved changes to this workflow?")) return;
    onDirty(false);
    setSelection(next);
  }

  function save(item: Workflow) {
    queryClient.setQueryData<Workflow[]>(workflowsKey, (previous = []) =>
      previous.some((candidate) => candidate.id === item.id)
        ? previous.map((candidate) => candidate.id === item.id ? item : candidate)
        : [item, ...previous]
    );
    setSelection({ kind: "saved", id: item.id });
  }

  function remove(id: string) {
    const next = list.filter((item) => item.id !== id);
    queryClient.setQueryData(workflowsKey, next);
    setSelection(next.length ? { kind: "saved", id: next[0].id } : { kind: "draft", key: ++draftCount.current, example: false });
    onDirty(false);
  }

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <Brand />
        {workspaceTools}
        <div className="sidebar-content">
          {!readOnly && <button className="button sidebar-create" onClick={() => select({ kind: "draft", key: ++draftCount.current, example: false })}><Plus size={17} /> New workflow</button>}
          <nav className="workflow-list" aria-label="Workflows">
            <div className="sidebar-label">Workflows</div>
            {workflows.isPending && <p className="sidebar-message" role="status">Loading workflows…</p>}
            {workflows.data && list.length === 0 && <p className="sidebar-message">No saved workflows</p>}
            {list.map((item) => (
              <button key={item.id} className={workflow?.id === item.id ? "current" : ""} aria-current={workflow?.id === item.id ? "page" : undefined}
                title={item.name} onClick={() => select({ kind: "saved", id: item.id })}
              ><WorkflowIcon size={16} /> <span>{item.name}</span></button>
            ))}
            {!readOnly && current.kind === "draft" && <div className="draft-entry" aria-current="page"><WorkflowIcon size={16} /> <span>{example ? "Example draft" : "Untitled draft"}</span></div>}
          </nav>
        </div>
        {!readOnly && <button className="button sidebar-example" onClick={() => select({ kind: "draft", key: ++draftCount.current, example: true })}><FlaskConical size={16} /> Load example</button>}
        {accountTools}
      </aside>
      <main>
        {workflows.isError && (
          <div className="notice failure workspace-error" role="alert">
            <span>{workflows.error.message}</span><button className="button secondary" onClick={() => void workflows.refetch()}>Retry connection</button>
          </div>
        )}
        {readOnly && !workflow ? (
          <div className="empty"><WorkflowIcon size={25} /><p>{workflows.isPending ? "Loading workspace…" : "No workflows available"}</p></div>
        ) : current.kind === "saved" && !workflow ? (
          <div className="empty"><WorkflowIcon size={25} /><p>That workflow is unavailable</p><button className="button secondary" onClick={() => select({ kind: "draft", key: ++draftCount.current, example: false })}>Create workflow</button></div>
        ) : !workflows.isPending || selection ? (
          <WorkflowEditor
            key={workflow?.id ?? (current.kind === "draft" ? `draft-${current.key}` : "draft")}
            workspaceId={workspace.id}
            readOnly={readOnly}
            workflow={workflow}
            initial={workflow ?? (example ? exampleWorkflow : blankWorkflow)}
            example={example}
            onSaved={save}
            onDeleted={remove}
            onDirty={onDirty}
          />
        ) : <div className="empty" role="status">Loading workspace…</div>}
      </main>
    </div>
  );
}
