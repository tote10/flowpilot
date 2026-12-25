"use client";

import { ArrowLeft, ArrowRight, CircleAlert, LoaderCircle } from "lucide-react";
import { useState, type ReactNode } from "react";
import Link from "next/link";
import { ApiError } from "../workflows/api";

export function readLocalPreference(key: string) {
  if (typeof window === "undefined") return null;
  try { return window.localStorage.getItem(key); }
  catch { return null; }
}

export function writeLocalPreference(key: string, value: string) {
  if (typeof window === "undefined") return;
  try { window.localStorage.setItem(key, value); }
  catch { /* Storage may be disabled by browser privacy settings. */ }
}

export function Heading({ title, description, actions }: { title: string; description: string; actions?: ReactNode }) {
  return <header className="product-heading"><div><h1>{title}</h1><p>{description}</p></div>{actions && <div className="inline-actions">{actions}</div>}</header>;
}

export function ButtonLink({ href, children, kind = "secondary" }: { href: string; children: ReactNode; kind?: "primary" | "secondary" | "quiet" }) {
  return <Link href={href} className={`button ${kind}`}>{children}</Link>;
}

export function State({ title, description, icon, children }: { title: string; description?: string; icon: ReactNode; children?: ReactNode }) {
  return <div className="product-empty"><div className="tile-icon">{icon}</div><strong>{title}</strong>{description && <p>{description}</p>}{children}</div>;
}

export function Load({ children = "Loading…" }: { children?: ReactNode }) {
  return <p className="load-state" role="status"><LoaderCircle size={18} />{children}</p>;
}

export function Failure({ error, retry }: { error: unknown; retry?: () => void }) {
  if (!error) return null;
  const detail = error instanceof Error ? error.message : String(error);
  const message = error instanceof ApiError ? ({
    403: "Your workspace role does not allow this action.",
    404: "This item is unavailable. Refresh the page or verify that you are in the correct workspace.",
    409: "This item changed. Refresh it before trying again.",
    413: "The file exceeds the upload limit.",
    422: "FlowPilot could not use these values. Review the fields and try again.",
    429: "Too many requests. Wait briefly and try again.",
    503: "A required service is temporarily unavailable.",
  } as Record<number, string>)[error.status] : undefined;
  const configuration = detail === "Configure the installation credential encryption key" ? "The installation needs a credential encryption key. Ask your administrator to configure it before saving this credential." : undefined;
  const primary = error instanceof ApiError && error.contractMismatch
    ? "This page needs a newer FlowPilot API. Ask your administrator to update the local backend and reload."
    : configuration ?? message ?? detail;
  return <div className="notice failure product-error" role="alert"><CircleAlert size={17} /><div><span>{primary}</span>{primary !== detail && <details><summary>Technical details</summary><div>{detail}</div></details>}</div>{retry && <button className="button secondary" onClick={retry}>Try again</button>}</div>;
}

export function Status({ value }: { value: string }) {
  return <span className={`product-status product-status-${value}`}><i aria-hidden="true" />{value.replaceAll("_", " ")}</span>;
}

export function Pages({ offset, limit, more, setOffset }: { offset: number; limit: number; more: boolean; setOffset: (value: number) => void }) {
  if (!offset && !more) return null;
  return <nav aria-label="Pagination" className="product-pagination">
    <button className="button secondary" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - limit))}><ArrowLeft size={15} /> Previous</button>
    <span>Page {Math.floor(offset / limit) + 1}</span>
    <button className="button secondary" disabled={!more} onClick={() => setOffset(offset + limit)}>Next <ArrowRight size={15} /></button>
  </nav>;
}

export function formatBytes(value: number) {
  if (value >= 1024 ** 2) return `${(value / 1024 ** 2).toFixed(value % (1024 ** 2) ? 1 : 0)} MiB`;
  if (value >= 1024) return `${(value / 1024).toFixed(1)} KiB`;
  return `${value} B`;
}

export function dateTime(value: string | null) {
  if (!value) return "—";
  const date = new Date(value);
  if (!Number.isFinite(date.getTime())) return "—";
  return date.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

export function elapsed(start: string | null, end: string | null) {
  if (!start || !end) return "—";
  const startTime = Date.parse(start);
  const endTime = Date.parse(end);
  if (!Number.isFinite(startTime) || !Number.isFinite(endTime)) return "—";
  const seconds = Math.max(0, (endTime - startTime) / 1000);
  return seconds < 1 ? `${Math.round(seconds * 1000)} ms` : seconds < 60 ? `${seconds.toFixed(1)} s` : `${Math.floor(seconds / 60)}m ${Math.floor(seconds % 60)}s`;
}

export function human(value: string) {
  const cleaned = value.replace(/[._-]/g, " ");
  return cleaned.charAt(0).toUpperCase() + cleaned.slice(1);
}

export async function downloadFile(name: string, response: Promise<Blob>) {
  const url = URL.createObjectURL(await response);
  const link = document.createElement("a");
  link.download = name;
  link.href = url;
  document.body.append(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 15_000);
}

export function Download({ name, load, children }: { name: string; load: () => Promise<Blob>; children: ReactNode }) {
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<unknown>(null);
  async function start() {
    setPending(true); setError(null);
    try { await downloadFile(name, load()); }
    catch (failure) { setError(failure); }
    finally { setPending(false); }
  }
  return <div className="download-control"><button type="button" className="button secondary" disabled={pending} onClick={() => void start()}>{pending ? "Downloading…" : children}</button><Failure error={error} /></div>;
}
