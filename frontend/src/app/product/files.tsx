"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download as DownloadIcon, File, FileText, FileSpreadsheet, Mail, Search, Trash2, UploadCloud } from "lucide-react";
import { useRef, useState } from "react";
import { fileApi, type Workspace, type WorkspaceFile } from "../workflows/api";
import { productApi } from "./api";
import { ButtonLink, Download, Failure, Heading, Load, Pages, State, dateTime, formatBytes } from "./ui";

export const fileType = (name: string) => name.split(".").at(-1)?.toLowerCase() ?? "";

export function UploadArea({ workspace, accept = ".csv,.xlsx,.json,.pdf,.eml,.png,.jpg,.jpeg", onUpload }: { workspace: string; accept?: string; onUpload?: (file: WorkspaceFile) => void }) {
  const api = productApi(workspace);
  const client = useQueryClient();
  const input = useRef<HTMLInputElement>(null);
  const [progress, setProgress] = useState<number | null>(null);
  const [drag, setDrag] = useState(false);
  const [message, setMessage] = useState("");
  const [validation, setValidation] = useState("");
  const limits = useQuery({ queryKey: ["limits", workspace], queryFn: api.limits, staleTime: 60_000 });
  const upload = useMutation({
    mutationFn: async (files: File[]) => {
      for (const file of files) {
        setProgress(0);
        const item = await api.upload(file, setProgress);
        setMessage(`Uploaded ${item.filename}.`);
        onUpload?.(item);
      }
    },
    onSettled: () => {
      setProgress(null);
      void client.invalidateQueries({ queryKey: ["files", workspace] });
      void client.invalidateQueries({ queryKey: ["stats", workspace] });
    },
  });
  function select(files: File[]) {
    if (upload.isPending || !files.length) return;
    if (!limits.data) {
      setValidation(limits.isError ? "File limits could not be loaded. Retry before uploading." : "File limits are loading. Try again in a moment.");
      return;
    }
    setValidation(""); setMessage(""); upload.reset();
    const invalid = files.find((file) => !accept.split(",").includes(`.${fileType(file.name)}`) || file.size === 0 || file.size > limits.data.max_bytes);
    if (invalid) { setValidation(`${invalid.name}: choose a supported, nonempty file up to ${formatBytes(limits.data.max_bytes)}.`); return; }
    upload.mutate(onUpload ? files.slice(0, 1) : files);
  }
  return <div className="upload-component">
    <div className={`upload-area ${drag ? "is-dragging" : ""}`} onDragOver={(event) => { event.preventDefault(); if (!upload.isPending) setDrag(true); }} onDragLeave={() => setDrag(false)} onDrop={(event) => { event.preventDefault(); setDrag(false); select(Array.from(event.dataTransfer.files)); }}>
      <span className="tile-icon tone-purple"><UploadCloud size={22} /></span>
      <div><strong>Drop {onUpload ? "a file" : "files"} here</strong><p>{accept.replaceAll(".", "").toUpperCase()}{limits.data ? ` · Up to ${formatBytes(limits.data.max_bytes)} per file` : limits.isPending ? " · Checking upload limit…" : ""}</p></div>
      <button type="button" className="button secondary" disabled={upload.isPending || !limits.data} onClick={() => input.current?.click()}>Browse files</button>
      <input ref={input} type="file" hidden accept={accept} multiple={!onUpload} onChange={(event) => { select(Array.from(event.target.files ?? [])); event.target.value = ""; }} />
    </div>
    {progress !== null && <div className="upload-progress"><progress aria-label="Upload progress" max={100} value={progress} /><p role="status">{progress === 100 ? "Saving file…" : `Uploading… ${progress}%`}</p></div>}
    {message && <p className="notice info" role="status">{message}</p>}
    <Failure error={limits.error || validation || upload.error} retry={limits.isError ? () => void limits.refetch() : undefined} />
  </div>;
}

export function FilesPage({ workspace }: { workspace: Workspace }) {
  const api = productApi(workspace.id);
  const filesApi = fileApi(workspace.id);
  const client = useQueryClient();
  const [search, setSearch] = useState("");
  const [format, setFormat] = useState("");
  const [offset, setOffset] = useState(0);
  const files = useQuery({ queryKey: ["files", workspace.id], queryFn: api.files });
  const limits = useQuery({ queryKey: ["limits", workspace.id], queryFn: api.limits, staleTime: 60_000 });
  const remove = useMutation({ mutationFn: filesApi.remove, onSuccess: async () => {
    await client.invalidateQueries({ queryKey: ["files", workspace.id] });
    await client.invalidateQueries({ queryKey: ["stats", workspace.id] });
  } });
  const filtered = (files.data ?? []).filter((file) => file.filename.toLowerCase().includes(search.trim().toLowerCase()) && (!format || fileType(file.filename) === format));
  const at = Math.min(offset, Math.max(0, Math.floor((filtered.length - 1) / 12) * 12));
  const used = (files.data ?? []).reduce((total, file) => total + file.size, 0);
  return <div className="product-page">
    <Heading title="Files" description="Upload inputs and retrieve the documents your workflows produce." actions={<ButtonLink href="/templates"><FileText size={16} /> Process a document</ButtonLink>} />
    {workspace.role !== "viewer" && <UploadArea workspace={workspace.id} />}
    {files.data && limits.data && <div className="storage-summary"><strong>{formatBytes(used)} used</strong><meter aria-label="Workspace storage usage" max={limits.data.workspace_bytes} value={Math.min(used, limits.data.workspace_bytes)} /><span>{formatBytes(limits.data.workspace_bytes)} total · {files.data.length} / {limits.data.workspace_files} files · New files expire after {limits.data.retention_days} days</span></div>}
    <section className="product-panel"><div className="panel-title"><div><h2>Workspace files</h2><p>Uploaded files and generated artifacts</p></div></div>
      <div className="table-tools"><label className="search-field"><Search size={17} /><input aria-label="Search files" placeholder="Search files…" value={search} onChange={(event) => { setSearch(event.target.value); setOffset(0); }} /></label><select aria-label="File format" value={format} onChange={(event) => { setFormat(event.target.value); setOffset(0); }}><option value="">All formats</option>{["csv", "xlsx", "json", "pdf", "eml", "png", "jpg", "jpeg"].map((type) => <option value={type} key={type}>{type.toUpperCase()}</option>)}</select></div>
      <Failure error={files.error || remove.error || (workspace.role === "viewer" ? limits.error : null)} retry={files.isError ? () => void files.refetch() : undefined} />
      {files.isPending && <Load>Loading files…</Load>}
      {files.data && !filtered.length && <State icon={<File size={23} />} title={search || format ? "No matching files" : "No files yet"} description={search || format ? "Try another name or file format." : "Files you upload and workflow outputs appear here."} />}
      {!!filtered.length && <div className="table-scroll"><table className="product-table"><thead><tr><th>File</th><th>Size</th><th>Expires</th><th>Actions</th></tr></thead><tbody>
        {filtered.slice(at, at + 12).map((file) => { const Kind = ["csv", "xlsx"].includes(fileType(file.filename)) ? FileSpreadsheet : fileType(file.filename) === "eml" ? Mail : FileText; return <tr key={file.id}><td><strong className="file-name"><Kind size={16} aria-hidden="true" />{file.filename}</strong><small>{fileType(file.filename).toUpperCase()} · {dateTime(file.created_at)}</small><details className="file-details"><summary>File details</summary><label className="field">File ID<input readOnly value={file.id} onFocus={(event) => event.target.select()} /></label><small>{file.media_type}</small></details></td><td>{formatBytes(file.size)}</td><td>{dateTime(file.expires_at)}</td><td><div className="inline-actions"><Download name={file.filename} load={() => filesApi.download(file.id)}><DownloadIcon size={16} /> Download</Download>{workspace.role !== "viewer" && <button className="button danger" aria-label={`Delete ${file.filename}`} disabled={remove.isPending} onClick={() => { if (window.confirm(`Delete ${file.filename}? Workflows referencing this file will no longer be able to read it.`)) remove.mutate(file.id); }}><Trash2 size={16} /></button>}</div></td></tr>; })}
      </tbody></table></div>}
      <Pages offset={at} limit={12} more={at + 12 < filtered.length} setOffset={setOffset} />
    </section>
  </div>;
}
