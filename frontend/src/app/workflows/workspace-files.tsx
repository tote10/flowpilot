import { useQuery } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { fileApi, type Workspace } from "./api";
import { WorkspaceDialog } from "./workspace-admin";

export function WorkspaceFiles({ workspace, onClose }: { workspace: Workspace; onClose: () => void }) {
  const api = fileApi(workspace.id);
  const files = useQuery({ queryKey: ["files", workspace.id], queryFn: api.list });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const editable = workspace.role !== "viewer";

  async function perform(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await action();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "File request failed.");
    } finally {
      setBusy(false);
    }
  }

  function upload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const selected = new FormData(form).get("file");
    if (!(selected instanceof File) || !selected.name) return;
    void perform(async () => {
      if (selected.size < 1 || selected.size > 128 * 1024) throw new Error("Choose a file between 1 byte and 128 KiB.");
      const bytes = new Uint8Array(await selected.arrayBuffer());
      let binary = "";
      for (let offset = 0; offset < bytes.length; offset += 16384) {
        binary += String.fromCharCode(...bytes.subarray(offset, offset + 16384));
      }
      await api.upload(selected.name, btoa(binary));
      form.reset();
      await files.refetch();
    });
  }

  return (
    <WorkspaceDialog title="Workspace files" onClose={onClose}>
      <p className="muted">Use the file ID in a connector. Files expire after seven days.</p>
      {editable && <form onSubmit={upload}>
        <label className="field">CSV, XLSX, PDF or EML<input name="file" type="file" accept=".csv,.xlsx,.pdf,.eml" required disabled={busy} /></label>
        <button className="button primary" disabled={busy}>Upload</button>
      </form>}
      {error && <p className="notice failure" role="alert">{error}</p>}
      {files.isPending && <p role="status">Loading files…</p>}
      {files.isError && <p className="notice failure" role="alert">{files.error.message}</p>}
      {files.data?.length === 0 && <p className="muted">This workspace has no files.</p>}
      <ul className="member-list">
        {files.data?.map((file) => (
          <li key={file.id}>
            <strong>{file.filename}</strong>
            <p className="muted">{file.size.toLocaleString()} bytes · expires {new Date(file.expires_at).toLocaleString()}</p>
            <label className="field">File ID<input readOnly value={file.id} onFocus={(event) => event.target.select()} /></label>
            <button className="button secondary" disabled={busy} onClick={() => void perform(async () => {
              const url = URL.createObjectURL(await api.download(file.id));
              const link = document.createElement("a");
              link.href = url;
              link.download = file.filename;
              link.click();
              window.setTimeout(() => URL.revokeObjectURL(url), 1000);
            })}>Download</button>
            {editable && <button className="button danger" disabled={busy} onClick={() => {
              if (window.confirm(`Delete ${file.filename}?`)) {
                void perform(async () => { await api.remove(file.id); await files.refetch(); });
              }
            }}>Delete</button>}
          </li>
        ))}
      </ul>
    </WorkspaceDialog>
  );
}
