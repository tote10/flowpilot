"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Activity, ArrowLeft, CircleCheck, Download as DownloadIcon, RefreshCw, SlidersHorizontal } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { fileApi, watchExecution, workflowApi, type Execution, type Json, type Workspace } from "../workflows/api";
import { productApi } from "./api";
import { ButtonLink, Download, Failure, Heading, Load, Pages, State, Status, dateTime, elapsed } from "./ui";

const inProgress = (status?: Execution["status"]) => status === "queued" || status === "running";

export function ExecutionList({ workspace }: { workspace: Workspace }) {
  const [offset, setOffset] = useState(0);
  const [status, setStatus] = useState("");
  const [workflow, setWorkflow] = useState("");
  const api = productApi(workspace.id);
  const list = useQuery({ queryKey: ["execution-list", workspace.id, offset, status, workflow], queryFn: () => api.executions(15, offset, status, workflow), refetchInterval: offset === 0 ? 12_000 : false });
  const workflows = useQuery({ queryKey: ["execution-filter-workflows", workspace.id], queryFn: () => api.workflows(100), staleTime: 30_000 });
  return <div className="product-page"><Heading title="Executions" description="Track runs, inspect errors, and retrieve the results of your automations." />
    <section className="product-panel"><div className="table-tools"><SlidersHorizontal size={17} /><select aria-label="Execution status" value={status} onChange={(event) => { setStatus(event.target.value); setOffset(0); }}><option value="">All statuses</option>{["queued", "running", "succeeded", "failed", "cancelled"].map((item) => <option key={item}>{item}</option>)}</select>
      <select aria-label="Filter by workflow" value={workflow} onChange={(event) => { setWorkflow(event.target.value); setOffset(0); }}><option value="">All workflows</option>{workflows.data?.items.map((item) => <option value={item.id} key={item.id}>{item.name}</option>)}</select>
      <button className="button secondary" onClick={() => void list.refetch()}><RefreshCw size={15} /> Refresh</button></div>
      <Failure error={list.error || workflows.error} retry={() => { void list.refetch(); void workflows.refetch(); }} />{list.isPending && <Load>Loading executions…</Load>}
      {list.data?.items.length === 0 && <State icon={<Activity size={23} />} title="No executions found" description="Run a workflow or change the filters to see its execution here." />}
      {!!list.data?.items.length && <div className="table-scroll"><table className="product-table"><thead><tr><th>Workflow</th><th>Status</th><th>Started</th><th>Duration</th><th>Trigger</th></tr></thead><tbody>{list.data.items.map((run) => <tr key={run.id}><td><Link prefetch={false} href={`/executions/${run.id}`}><strong>{run.workflow_name}</strong></Link><small>{run.id.slice(0, 8)}</small></td><td><Status value={run.status} /></td><td>{dateTime(run.started_at ?? run.created_at)}</td><td>{elapsed(run.started_at, run.finished_at)}</td><td>{run.trigger}</td></tr>)}</tbody></table></div>}
      <Pages offset={offset} limit={15} more={list.data?.has_more ?? false} setOffset={setOffset} />
    </section>
  </div>;
}

export type Artifact = { id: string; name: string };
export function artifactsIn(value: Json): Artifact[] {
  if (!value || typeof value !== "object") return [];
  if (Array.isArray(value)) return value.flatMap(artifactsIn);
  if (typeof value.file_id === "string" && typeof value.filename === "string") return [{ id: value.file_id, name: value.filename }];
  return Object.values(value).flatMap(artifactsIn);
}

export function ExecutionPage({ workspace, id }: { workspace: Workspace; id: string }) {
  const api = workflowApi(workspace.id);
  const router = useRouter();
  const client = useQueryClient();
  const key = ["execution", workspace.id, id];
  const result = useQuery({ queryKey: key, queryFn: () => api.execution(id), refetchInterval: (query) => inProgress(query.state.data?.status) ? 5000 : false });
  const run = result.data;
  const active = inProgress(run?.status);
  const workflow = useQuery({ queryKey: ["workflow", workspace.id, run?.workflow_id], queryFn: () => api.workflow(run!.workflow_id), enabled: !!run });
  useEffect(() => {
    if (!active) return;
    const controller = new AbortController();
    const eventKey = ["execution", workspace.id, id];
    void watchExecution(workspace.id, id, controller.signal, (snapshot) => {
      if (!controller.signal.aborted) client.setQueryData<Execution>(eventKey, (prior) => prior && !inProgress(prior.status) ? prior : snapshot);
    }).catch(() => { /* Polling provides recovery if streaming fails. */ });
    return () => controller.abort();
  }, [active, client, id, workspace.id]);
  const action = useMutation({ mutationFn: (kind: "cancel" | "replay") => kind === "cancel" ? api.cancel(id) : api.replay(id), onSuccess: (execution) => {
    client.setQueryData(["execution", workspace.id, execution.id], execution);
    void client.invalidateQueries({ queryKey: ["execution-list", workspace.id] });
    if (execution.id !== id) router.push(`/executions/${execution.id}`);
  } });
  const files = [...new Map((run?.steps.flatMap((step) => artifactsIn(step.output)) ?? []).map((file) => [file.id, file])).values()];
  const pendingDataset = run?.steps.find((step) => step.status === "running")?.output;
  const datasetProgress = pendingDataset && typeof pendingDataset === "object" && !Array.isArray(pendingDataset) ? pendingDataset : null;
  const final = run?.steps.filter((step) => step.status === "succeeded").at(-1);
  const counts = final?.output && typeof final.output === "object" && !Array.isArray(final.output) && typeof final.output.input_count === "number" && typeof final.output.output_count === "number"
    ? { input: final.output.input_count, output: final.output.output_count, second: final.output.second_count } : null;
  const label = (node: string) => workflow.data?.definition.nodes.find((item) => item.id === node)?.label ?? node;
  return <div className="product-page">
    <ButtonLink kind="quiet" href="/executions"><ArrowLeft size={15} /> All executions</ButtonLink>
    <Heading title={workflow.data?.name ?? "Execution details"} description={run ? `${dateTime(run.created_at)} · ${run.trigger} · ${run.id.slice(0, 8)}` : "Review the result and inspect how the workflow ran."} actions={run && workspace.role !== "viewer" && <button className={`button ${active ? "danger" : "secondary"}`} disabled={action.isPending} onClick={() => {
      if (window.confirm(active ? "Cancel this execution? Actions already taken will remain in effect." : "Replay this execution? It may repeat external actions such as emails or writes.")) action.mutate(active ? "cancel" : "replay");
    }}>{action.isPending ? "Updating…" : active ? "Cancel execution" : "Replay execution"}</button>} />
    <Failure error={result.error || action.error} retry={result.isError ? () => void result.refetch() : undefined} />{result.isPending && <Load>Loading execution…</Load>}
    {run && <>
      <section className="product-panel result-panel"><div className="panel-title"><div><h2>{active ? "Automation in progress" : run.status === "succeeded" ? "Automation completed" : "Automation result"}</h2><p>{elapsed(run.started_at, run.finished_at) !== "—" && `Duration ${elapsed(run.started_at, run.finished_at)}`}</p></div><div role="status"><Status value={run.status} /></div></div>
        {active && datasetProgress && typeof datasetProgress.phase === "string" && typeof datasetProgress.records === "number" && <div className="result-body" role="status">
          <p>{datasetProgress.phase} · {datasetProgress.records.toLocaleString()} records</p>
          {typeof datasetProgress.total === "number" && datasetProgress.total > 0 && datasetProgress.records <= datasetProgress.total && <progress aria-label="Dataset processing progress" max={datasetProgress.total} value={datasetProgress.records} />}
        </div>}
        {counts && <div className="result-body"><p>{counts.input.toLocaleString()} input records{typeof counts.second === "number" ? ` and ${counts.second.toLocaleString()} second-file records` : ""} · {counts.output.toLocaleString()} exported records</p></div>}
        {active && !datasetProgress && <Load>{run.status === "queued" ? "Waiting for a worker…" : "Processing your workflow…"}</Load>}
        {run.error && <div className="result-body"><Failure error={run.error} /><p>Open the failed step below for details. Check its input or connection settings before running again.</p>{workflow.data && <ButtonLink href={`/workflows/${run.workflow_id}`}>Open workflow</ButtonLink>}</div>}
        {files.length > 0 && <div className="result-body"><h3>Output files</h3>{files.map((file) => <div className="artifact-row" key={file.id}><CircleCheck size={19} /><strong>{file.name}</strong><Download name={file.name} load={() => fileApi(workspace.id).download(file.id)}><DownloadIcon size={16} /> Download</Download></div>)}</div>}
        {run.status === "succeeded" && !files.length && final && <div className="result-body"><h3>Result</h3><Output value={final.output} /></div>}
      </section>
      <section className="product-panel result-panel"><div className="panel-title"><div><h2>Execution steps</h2><p>Outputs, attempts and errors recorded by the worker</p></div>{workflow.data && <ButtonLink href={`/workflows/${run.workflow_id}`}>Open workflow</ButtonLink>}</div>
        <div className="result-body"><details><summary>Workflow input</summary><pre>{JSON.stringify(run.input, null, 2)}</pre></details>
        {!run.steps.length && <p>No steps have been recorded yet.</p>}
        {run.steps.filter((step) => step.status !== "running").map((step) => <details key={step.node_id} open={step.status === "failed" || undefined}><summary><strong>{label(step.node_id)}</strong> <Status value={step.status} /> <small>{step.attempts} {step.attempts === 1 ? "attempt" : "attempts"}</small></summary><Failure error={step.error} />{(step.status === "succeeded" || step.status === "handled") && <pre>{JSON.stringify(step.output, null, 2)}</pre>}</details>)}</div>
      </section>
    </>}
  </div>;
}

function Output({ value }: { value: Json }) {
  if (value && typeof value === "object" && !Array.isArray(value)) {
    const warnings = Array.isArray(value.warnings) ? value.warnings.filter((item): item is string => typeof item === "string") : [];
    if (value.values && typeof value.values === "object" && !Array.isArray(value.values) && Array.isArray(value.warnings)) {
      const fields = Object.entries(value.values);
      return <div className="document-output"><dl>{fields.map(([name, result]) => <div key={name}><dt>{name}</dt><dd>{String(result ?? "No unambiguous value")}</dd></div>)}</dl><DocumentWarnings warnings={warnings} /></div>;
    }
    if (Array.isArray(value.tables) && Array.isArray(value.warnings)) {
      const tables = value.tables.filter((table) => table && typeof table === "object" && !Array.isArray(table) && Array.isArray(table.rows));
      return <div className="document-output"><DocumentWarnings warnings={warnings} />{tables.map((item, index) => {
        const table = item as { page?: Json; rows: Json[] };
        const rows = table.rows.filter(Array.isArray) as Json[][];
        return <section key={index}><h4>Page {String(table.page ?? index + 1)}</h4>{rows.length ? <div className="table-scroll"><table className="product-table"><thead><tr>{rows[0].map((_, column) => <th scope="col" key={column}>Column {column + 1}</th>)}</tr></thead><tbody>{rows.slice(0, 50).map((row, rowIndex) => <tr key={rowIndex}>{row.map((cell, column) => <td key={column}>{String(cell ?? "")}</td>)}</tr>)}</tbody></table></div> : <p>No rows matched the table settings.</p>}{rows.length > 50 && <p>Showing 50 of {rows.length} rows. The execution step contains the rest.</p>}</section>;
      })}</div>;
    }
    const pages = value.pages;
    if (Array.isArray(pages) && pages.length) {
      const text = pages.flatMap((page, index) => {
        if (typeof page === "string") return [{ label: `Excerpt ${index + 1}`, text: page }];
        if (page && typeof page === "object" && !Array.isArray(page) && typeof page.text === "string") return [{ label: `Page ${String(page.page ?? page.number ?? index + 1)}`, text: page.text }];
        return [];
      });
      if (text.length) return <div className="document-output">{text.map((page, index) => <section key={index}><h4>{page.label}</h4><p>{page.text || "No text recognized on this page."}</p></section>)}</div>;
    }
    const columns = value.columns ?? value.headers;
    const rows = value.rows;
    if (Array.isArray(columns) && columns.length && columns.every((column) => typeof column === "string") && Array.isArray(rows) && rows.every(Array.isArray)) {
      return <><div className="table-scroll"><table className="product-table"><thead><tr>{columns.map((column, index) => <th key={index}>{String(column)}</th>)}</tr></thead><tbody>{rows.slice(0, 50).map((row, index) => <tr key={index}>{(row as Json[]).map((cell, cellIndex) => <td key={cellIndex}>{cell && typeof cell === "object" ? JSON.stringify(cell) : String(cell ?? "")}</td>)}</tr>)}</tbody></table></div>{rows.length > 50 && <p>Showing the first 50 of {rows.length} returned rows. Expand the execution step for the full recorded output.</p>}</>;
    }
  }
  if (value && typeof value === "object" && !Array.isArray(value) && Object.values(value).every((item) => item === null || typeof item !== "object")) {
    return <dl className="result-values">{Object.entries(value).map(([key, item]) => <div key={key}><dt>{key.replaceAll("_", " ")}</dt><dd>{String(item ?? "—")}</dd></div>)}</dl>;
  }
  return <pre>{typeof value === "string" ? value : JSON.stringify(value, null, 2)}</pre>;
}


function DocumentWarnings({ warnings }: { warnings: string[] }) {
  if (!warnings.length) return null;
  return <details open><summary>Review {warnings.length} extraction {warnings.length === 1 ? "warning" : "warnings"}</summary><ul>{warnings.map((warning, index) => <li key={index}>{warning}</li>)}</ul></details>;
}
