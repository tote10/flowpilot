import { useQuery } from "@tanstack/react-query";
import { Link2, UserRoundPlus, X } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { productApi } from "../product/api";
import { accountApi, type Invitation, type InviteRole, type Member, type Workspace } from "./api";

export const canManageWorkspace = (workspace: Workspace) => workspace.role === "owner" || workspace.role === "admin";

export function WorkspaceDialog({ title, children, onClose }: { title: string; children: ReactNode; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const element = dialog.current;
    element?.showModal();
    element?.querySelector<HTMLElement>("[data-dialog-initial-focus]")?.focus();
  }, []);
  return (
    <dialog ref={dialog} className="run-dialog workspace-dialog" aria-labelledby="workspace-dialog-title" onCancel={(event) => { event.preventDefault(); onClose(); }}>
      <div className="dialog-header"><h2 id="workspace-dialog-title">{title}</h2><button type="button" className="icon-button" aria-label="Close dialog" onClick={onClose}><X size={20} /></button></div>
      {children}
    </dialog>
  );
}

export function CreateWorkspaceDialog({ onCreate, onClose }: { onCreate: (workspace: Workspace) => void; onClose: () => void }) {
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!name.trim()) return;
    setBusy(true);
    setError("");
    try { onCreate(await accountApi.createWorkspace(name.trim())); }
    catch (failure) { setError(failure instanceof Error ? failure.message : "Could not create the workspace."); }
    finally { setBusy(false); }
  }
  return (
    <WorkspaceDialog title="New workspace" onClose={onClose}>
      <form onSubmit={submit}>
        <label className="field">Workspace name<input value={name} onChange={(event) => setName(event.target.value)} disabled={busy} required maxLength={120} /></label>
        {error && <p className="notice failure" role="alert">{error}</p>}
        <div className="dialog-actions"><button className="button primary" disabled={busy || !name.trim()}>Create workspace</button></div>
      </form>
    </WorkspaceDialog>
  );
}

function RoleOptions({ includeAdmin }: { includeAdmin: boolean }) {
  return <>{includeAdmin && <option value="admin">Admin</option>}<option value="editor">Editor</option><option value="viewer">Viewer</option></>;
}

export function WorkspaceMembers({ workspace, onClose }: { workspace: Workspace; onClose?: () => void }) {
  const members = useQuery({ queryKey: ["members", workspace.id], queryFn: () => accountApi.members(workspace.id) });
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<InviteRole>("editor");
  const [inviteOpen, setInviteOpen] = useState(false);
  const [invitation, setInvitation] = useState<Invitation | null>(null);
  const [feedback, setFeedback] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const owner = workspace.role === "owner";

  async function perform(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    setFeedback("");
    try { await action(); }
    catch (failure) { setError(failure instanceof Error ? failure.message : "The membership request failed."); }
    finally { setBusy(false); }
  }

  async function invite(event: FormEvent) {
    event.preventDefault();
    await perform(async () => {
      setInvitation(await accountApi.invite(workspace.id, email.trim(), role));
      setEmail("");
      setInviteOpen(false);
    });
  }

  const invitationUrl = invitation ? new URL("/", window.location.origin) : null;
  if (invitation && invitationUrl) invitationUrl.searchParams.set("invite", invitation.token);

  const content = <>
      <div className="member-tools"><div><h2>Workspace members</h2><p className="muted">{members.data ? `${members.data.length} with access` : workspace.name}</p></div><button className="button primary" onClick={() => setInviteOpen(true)}><UserRoundPlus size={15} /> Invite member</button></div>
      {inviteOpen && <WorkspaceDialog title="Invite a member" onClose={() => setInviteOpen(false)}><form className="member-invite" onSubmit={invite}>
        <label className="field">Email<input type="email" required value={email} onChange={(event) => setEmail(event.target.value)} disabled={busy} /></label>
        <label className="field">Role<select value={role} onChange={(event) => setRole(event.target.value as InviteRole)} disabled={busy}><RoleOptions includeAdmin={owner} /></select></label>
        <button className="button primary" disabled={busy}><UserRoundPlus size={15} /> Invite</button>{error && <p className="notice failure" role="alert">{error}</p>}
      </form>
      </WorkspaceDialog>}
      {invitationUrl && invitation && (
        <div className="notice info invitation-result">
          <label className="field">Invitation link<input readOnly value={invitationUrl.toString()} onFocus={(event) => event.target.select()} /></label>
          <p>Copy and share this link with the invitee. It expires {new Date(invitation.expires_at).toLocaleString()}.</p>
          <button className="button secondary" onClick={() => void perform(async () => {
            if (!navigator.clipboard) throw new Error("Select the invitation link to copy it manually.");
            await navigator.clipboard.writeText(invitationUrl.toString());
            setFeedback("Invitation link copied.");
          })}><Link2 size={15} /> Copy invitation link</button>
          <button className="button danger" disabled={busy} onClick={() => {
            if (window.confirm("Revoke this invitation? Its existing link will stop working.")) void perform(async () => {
              await productApi(workspace.id).revokeInvitation(invitation.id);
              setInvitation(null); setFeedback("Invitation revoked.");
            });
          }}>Revoke invitation</button>
        </div>
      )}
      {error && !inviteOpen && <p className="notice failure" role="alert">{error}</p>}
      {feedback && <p className="notice info" role="status">{feedback}</p>}
      {members.isPending && <p role="status">Loading members…</p>}
      {members.isError && <p className="notice failure" role="alert">{members.error.message}</p>}
      <ul className="member-list">
        {members.data?.map((member) => (
          <MemberRow key={member.id} member={member} editable={member.role !== "owner" && (owner || member.role !== "admin")} owner={owner}
            busy={busy} onChange={(role) => void perform(async () => { await accountApi.changeRole(workspace.id, member.id, role); await members.refetch(); setFeedback("Member role updated."); })}
            onRemove={() => {
              if (!window.confirm(`Remove ${member.email} from this workspace?`)) return;
              void perform(async () => { await accountApi.removeMember(workspace.id, member.id); await members.refetch(); });
            }}
          />
        ))}
      </ul>
    </>;
  return onClose ? <WorkspaceDialog title="Workspace members" onClose={onClose}>{content}</WorkspaceDialog> : <section className="product-panel setup-form">{content}</section>;
}

function MemberRow({ member, editable, owner, busy, onChange, onRemove }: {
  member: Member; editable: boolean; owner: boolean; busy: boolean;
  onChange: (role: InviteRole) => void; onRemove: () => void;
}) {
  const [proposedRole, setProposedRole] = useState<InviteRole | null>(null);
  const role = proposedRole ?? member.role;
  return (
    <li>
      <span className="member-email" title={member.email}>{member.email}</span>
      {editable ? (
        <div className="inline-actions">
          <select className="role-select" aria-label={`Role for ${member.email}`} disabled={busy} value={role}
            onChange={(event) => setProposedRole(event.target.value as InviteRole)}><RoleOptions includeAdmin={owner} /></select>
          <button className="button secondary" disabled={busy || !proposedRole || proposedRole === member.role} onClick={() => proposedRole && onChange(proposedRole)}>Update role</button>
          <button className="button danger" disabled={busy} onClick={onRemove}>Remove</button>
        </div>
      ) : <span className="status">{member.role}</span>}
    </li>
  );
}
