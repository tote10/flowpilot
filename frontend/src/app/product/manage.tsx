"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Cable, Database, FileText, KeyRound, Mail, Plus, Search, UsersRound } from "lucide-react";
import { useState, type FormEvent } from "react";
import { accountApi, type Account, type Json, type Workspace } from "../workflows/api";
import { canManageWorkspace, WorkspaceDialog, WorkspaceMembers } from "../workflows/workspace-admin";
import { catalogApi, productApi } from "./api";
import { ButtonLink, dateTime, Failure, Heading, human, Load, Pages, State, Status } from "./ui";

function group(key: string) {
  if (/^(postgres|mysql)\./.test(key)) return "Databases";
  if (/^(smtp|email|slack|telegram|discord)\./.test(key)) return "Communication";
  if (/^(csv|excel|pdf|invoice|table)\./.test(key)) return "Files and data";
  return "Services";
}

function evidence(key: string) {
  if (/^(google_sheets|slack|telegram|discord)\./.test(key)) return "Live provider verification pending";
  if (/^(ai)\./.test(key)) return "Local API contract tested";
  if (key === "pdf.ocr") return "Local optional service tested";
  if (/^(postgres|mysql|smtp|http)\./.test(key)) return "Local integration tested";
  return "Local processing";
}

export function Integrations({ workspace }: { workspace: Workspace }) {
  const connectors = useQuery({ queryKey: ["connectors"], queryFn: catalogApi.connectors, staleTime: 300_000 });
  const [term, setTerm] = useState("");
  const [category, setCategory] = useState("");
  const matches = connectors.data?.filter(({ key }) => (!category || group(key) === category) && human(key).toLowerCase().includes(term.toLowerCase().trim()));
  return <div className="product-page"><Heading title="Integrations" description="Find the actions available in your installation and see what each one needs." actions={canManageWorkspace(workspace) && <ButtonLink href="/credentials"><KeyRound size={16} /> Credentials</ButtonLink>} />
    <div className="table-tools template-tools"><label className="search-field"><Search size={17} /><input aria-label="Search integrations" value={term} onChange={(event) => setTerm(event.target.value)} placeholder="Search integrations…" /></label><select aria-label="Integration category" value={category} onChange={(event) => setCategory(event.target.value)}><option value="">All categories</option>{["Communication", "Databases", "Files and data", "Services"].map((item) => <option key={item}>{item}</option>)}</select></div>
    <Failure error={connectors.error} retry={() => void connectors.refetch()} />{connectors.isPending && <Load />}
    {matches?.length === 0 && <State icon={<Cable size={23} />} title="No matching actions" />}
    <div className="integration-grid">{matches?.map((connector) => {
      const name = group(connector.key);
      const Icon = name === "Communication" ? Mail : name === "Databases" ? Database : name === "Files and data" ? FileText : Cable;
      return <article className="product-panel integration-card" key={connector.key}><span className="tile-icon tone-purple"><Icon size={19} /></span><h2>{human(connector.key)}</h2><p>{evidence(connector.key)}</p>
        <small>{connector.credential_kind ? `Requires ${human(connector.credential_kind)}` : "No stored credential required"}</small>
        <details><summary>Configuration and output</summary><p>Inputs {Object.keys(connector.config_schema.properties ?? {}).map(human).join(", ") || "none"}</p><p>Required {connector.config_schema.required?.map(human).join(", ") || "none"}</p><p>Outputs {Object.keys(connector.output_schema.properties ?? {}).map(human).join(", ") || "see execution"}</p></details>
      </article>;
    })}</div>
  </div>;
}

const credentialFields: Record<string, { key: string; label: string; secret?: boolean; optional?: boolean }[]> = {
  smtp_login: [{ key: "username", label: "SMTP username" }, { key: "password", label: "SMTP password", secret: true }],
  postgres_login: [{ key: "username", label: "Database username" }, { key: "password", label: "Database password", secret: true }, { key: "database", label: "Database name" }],
  mysql_login: [{ key: "username", label: "Database username" }, { key: "password", label: "Database password", secret: true }, { key: "database", label: "Database name" }],
  google_sheets_oauth: [{ key: "client_id", label: "OAuth client ID" }, { key: "client_secret", label: "OAuth client secret", secret: true }, { key: "refresh_token", label: "Refresh token", secret: true }],
  openai_compatible: [{ key: "origin", label: "Approved provider origin" }, { key: "path", label: "Completion path", optional: true }, { key: "api_key", label: "Provider API key", secret: true, optional: true }],
};

export function Credentials({ workspace }: { workspace: Workspace }) {
  const api = productApi(workspace.id);
  const [offset, setOffset] = useState(0);
  const [open, setOpen] = useState(false);
  const client = useQueryClient();
  const admin = canManageWorkspace(workspace);
  const list = useQuery({ queryKey: ["credential-page", workspace.id, offset], queryFn: () => api.credentials(undefined, 21, offset), enabled: admin });
  const remove = useMutation({ mutationFn: api.removeCredential, onSuccess: () => {
    void client.invalidateQueries({ queryKey: ["credentials", workspace.id] });
    void client.invalidateQueries({ queryKey: ["credential-page", workspace.id] });
  } });
  if (!admin) return <div className="product-page"><Heading title="Credentials" description="Workspace credentials are managed by owners and administrators." /><State title="Administrator access required" icon={<KeyRound size={23} />} /></div>;
  return <div className="product-page"><Heading title="Credentials" description="Manage encrypted credentials available to your workspace integrations." actions={<button className="button primary" onClick={() => setOpen(true)}><Plus size={16} /> Add credential</button>} />
    <section className="product-panel"><Failure error={list.error || remove.error} retry={list.isError ? () => void list.refetch() : undefined} />{list.isPending && <Load />}
      {list.data?.length === 0 && <State icon={<KeyRound size={23} />} title="No credentials here" description="Add a credential when your workflow needs to access a service." />}
      {!!list.data?.length && <div className="table-scroll"><table className="product-table"><thead><tr><th>Name</th><th>Type</th><th>Updated</th><th>Actions</th></tr></thead><tbody>{list.data.slice(0, 20).map((item) => <tr key={item.id}><td><strong>{item.name}</strong></td><td>{human(item.kind)}</td><td>{dateTime(item.updated_at)}</td><td><button className="button danger" disabled={remove.isPending} onClick={() => { if (window.confirm(`Delete ${item.name}? Workflows that use it may stop working.`)) remove.mutate(item.id); }}>Delete</button></td></tr>)}</tbody></table></div>}
      <Pages offset={offset} limit={20} more={(list.data?.length ?? 0) > 20} setOffset={setOffset} />
    </section>
    {open && <CredentialDialog workspace={workspace} onClose={() => setOpen(false)} />}
  </div>;
}

function CredentialDialog({ workspace, onClose }: { workspace: Workspace; onClose: () => void }) {
  const [name, setName] = useState("");
  const [kind, setKind] = useState("smtp_login");
  const [oauth, setOauth] = useState("refresh");
  const [fields, setFields] = useState<Record<string, string>>({});
  const client = useQueryClient();
  const available = useQuery({ queryKey: ["connectors"], queryFn: catalogApi.connectors, staleTime: 300_000 });
  const kinds = [...new Set(available.data?.flatMap((item) => item.credential_kind ? [item.credential_kind] : []) ?? [])].filter((key) => key in credentialFields);
  const [done, setDone] = useState(false);
  const create = useMutation({ mutationFn: () => {
    const secret: Record<string, Json> = Object.fromEntries(Object.entries(fields).filter(([, value]) => !!value));
    return productApi(workspace.id).createCredential(name.trim(), kind, secret);
  }, onSuccess: () => {
    setFields({}); setDone(true);
    void client.invalidateQueries({ queryKey: ["credentials", workspace.id] });
    void client.invalidateQueries({ queryKey: ["credential-page", workspace.id] });
  } });
  const shape = kind === "google_sheets_oauth" && oauth === "token" ? [{ key: "token", label: "Access token", secret: true }] : credentialFields[kind];
  return <WorkspaceDialog title="Add credential" onClose={onClose}>{done ? <><p className="notice info" role="status">Credential saved. Its secret is encrypted and cannot be retrieved from the application.</p><button className="button primary" onClick={onClose}>Done</button></> : <form onSubmit={(event) => { event.preventDefault(); if (!create.isPending && kinds.includes(kind)) create.mutate(); }}>
    <label className="field">Credential name<input required maxLength={120} value={name} onChange={(event) => setName(event.target.value)} /></label>
    <label className="field">Integration type<select value={kind} onChange={(event) => { setKind(event.target.value); setFields({}); }}>{kinds.map((item) => <option key={item} value={item}>{human(item)}</option>)}</select></label>
    {kind === "google_sheets_oauth" && <label className="field">Authentication method<select value={oauth} onChange={(event) => { setOauth(event.target.value); setFields({}); }}><option value="refresh">OAuth refresh credentials</option><option value="token">Short-lived access token</option></select></label>}
    {shape.map(({ key, label, secret, optional }) => <label className="field" key={key}>{label}{optional && " (optional)"}<input required={!optional} maxLength={4096} type={secret ? "password" : key === "origin" ? "url" : "text"} autoComplete="off" value={fields[key] ?? ""} onChange={(event) => setFields({ ...fields, [key]: event.target.value })} /></label>)}
    <Failure error={create.error || available.error} /><p className="hint">Saving a credential does not contact the provider. Run a workflow to verify the connection.</p><button className="button primary" disabled={create.isPending || !kinds.includes(kind)}>{create.isPending ? "Saving…" : "Save credential"}</button>
  </form>}</WorkspaceDialog>;
}

export function Team({ workspace }: { workspace: Workspace }) {
  const admin = canManageWorkspace(workspace);
  const members = useQuery({ queryKey: ["members", workspace.id], queryFn: () => accountApi.members(workspace.id), enabled: !admin });
  return <div className="product-page"><Heading title="Team" description="See who has access to this workspace and manage invitations and roles." />
    {admin ? <WorkspaceMembers workspace={workspace} /> : <section className="product-panel setup-form"><State icon={<UsersRound size={22} />} title="Workspace members" description="Owners and administrators can change access." /><Failure error={members.error} />{members.isPending && <Load />}<ul className="member-list">{members.data?.map((member) => <li key={member.id}>{member.email}<Status value={member.role} /></li>)}</ul></section>}
  </div>;
}

const scopes = ["workflows:read", "workflows:write", "workflows:run", "files:read", "files:write"];
export function Settings({ workspace, account, reset }: { workspace: Workspace; account: Account; reset: () => void }) {
  const admin = canManageWorkspace(workspace);
  const api = productApi(workspace.id);
  const [offset, setOffset] = useState(0);
  const [name, setName] = useState("");
  const [permissions, setPermissions] = useState<string[]>([]);
  const [issued, setIssued] = useState("");
  const keys = useQuery({ queryKey: ["api-keys", workspace.id], queryFn: api.keys, enabled: admin });
  const audit = useQuery({ queryKey: ["audit", workspace.id, offset], queryFn: () => api.audit(21, offset), enabled: admin });
  const create = useMutation({ mutationFn: () => api.issueKey(name, permissions), onSuccess: (value) => { setIssued(value.token); setName(""); setPermissions([]); void keys.refetch(); } });
  const remove = useMutation({ mutationFn: api.revokeKey, onSuccess: () => void keys.refetch() });
  function submit(event: FormEvent) { event.preventDefault(); if (!create.isPending && name.trim() && permissions.length) create.mutate(); }
  return <div className="product-page"><Heading title="Settings" description="Review your account and workspace administration controls." />
    <section className="product-panel setup-form"><h2>Account</h2><dl className="result-values"><div><dt>Email</dt><dd>{account.email}</dd></div><div><dt>Workspace role</dt><dd>{human(workspace.role)}</dd></div></dl><div><button className="button secondary" onClick={reset}>Request password reset</button></div></section>
    {admin && <><section className="product-panel setup-form"><h2>API keys</h2><p>Issue a key with the minimum permissions it needs. New keys expire in 30 days.</p>
      <form className="stacked-form" onSubmit={submit}><label className="field">Key name<input required maxLength={120} value={name} onChange={(event) => setName(event.target.value)} /></label><fieldset><legend>Permissions</legend><div className="inline-actions">{scopes.map((scope) => <label className="check-field" key={scope}><input type="checkbox" checked={permissions.includes(scope)} onChange={(event) => setPermissions(event.target.checked ? [...permissions, scope] : permissions.filter((value) => value !== scope))} />{scope}</label>)}</div></fieldset>
        <div><button className="button primary" disabled={create.isPending || !permissions.length}>{create.isPending ? "Issuing…" : "Issue key"}</button></div></form>
      {issued && <div className="notice info"><label className="field">Copy this key now<input readOnly value={issued} onFocus={(event) => event.target.select()} /></label><button className="button secondary" onClick={() => setIssued("")}>Hide key</button></div>}
      <Failure error={keys.error || create.error || remove.error} />
      {keys.isPending && <Load />}{keys.data?.length === 0 && <p>No API keys have been issued.</p>}
      <ul className="member-list">{keys.data?.map((key) => <li key={key.id}><span><strong>{key.name}</strong><br /><small>{key.scopes.join(", ")} · Expires {dateTime(key.expires_at)}</small></span><button className="button danger" disabled={remove.isPending} onClick={() => { if (window.confirm(`Revoke ${key.name}? Applications using it will lose access.`)) remove.mutate(key.id); }}>Revoke</button></li>)}</ul>
    </section>
    <section className="product-panel"><div className="panel-title"><div><h2>Audit history</h2><p>Workspace changes and security activity</p></div></div><Failure error={audit.error} />{audit.isPending && <Load />}
      {audit.data?.length === 0 && <State icon={<FileText size={21} />} title="No audit events" />}
      {!!audit.data?.length && <div className="table-scroll"><table className="product-table"><thead><tr><th>Action</th><th>Actor</th><th>Time</th></tr></thead><tbody>{audit.data.slice(0, 20).map((event) => <tr key={event.id}><td>{human(event.action)}</td><td>{event.user_id ? event.user_id.slice(0, 8) : event.api_key_id ? "API key" : "System"}</td><td>{dateTime(event.created_at)}</td></tr>)}</tbody></table></div>}
      <Pages offset={offset} limit={20} more={(audit.data?.length ?? 0) > 20} setOffset={setOffset} />
    </section></>}
  </div>;
}
