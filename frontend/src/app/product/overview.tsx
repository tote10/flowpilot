"use client";

import Link from "next/link";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Activity, ArrowRight, CalendarClock, ChevronRight, CircleAlert, FileText, LayoutTemplate, Plus } from "lucide-react";
import type { Workspace } from "../workflows/api";
import { productApi } from "./api";
import { ButtonLink, Failure, Heading, Load, State, Status, dateTime, formatBytes } from "./ui";

export function Overview({ workspace }: { workspace: Workspace }) {
  const api = productApi(workspace.id);
  const checklistKey = `flowpilot-checklist-${workspace.id}`;
  const [skip, setSkip] = useState(() => typeof window !== "undefined" && window.localStorage.getItem(checklistKey) === "hidden");
  const [failedOnly, setFailedOnly] = useState(false);
  const stats = useQuery({ queryKey: ["stats", workspace.id], queryFn: api.stats, refetchInterval: 20_000 });
  const runs = useQuery({ queryKey: ["recent-runs", workspace.id, failedOnly], queryFn: () => api.executions(8, 0, failedOnly ? "failed" : undefined), refetchInterval: 15_000 });
  const schedules = useQuery({ queryKey: ["upcoming", workspace.id], queryFn: () => api.schedules(4) });
  const counts = stats.data?.executions;
  const total = Object.values(counts ?? {}).reduce((sum, count) => sum + count, 0);
  const failed = counts?.failed ?? 0;
  const starter = stats.data?.workflows === 0 && !skip && workspace.role !== "viewer";
  const tiles = [
    ["Workflows", stats.data?.workflows, "In this workspace", "/workflows"],
    ["Executions", counts ? total : undefined, "Across retained history", "/executions"],
    ["Failed runs", counts ? failed : undefined, "Across retained history", "#workspace-activity"],
    ["File storage", stats.data ? formatBytes(stats.data.stored_bytes) : undefined, stats.data ? `${stats.data.stored_files} active files` : "Active files", "/files"],
  ] as const;
  function skipGuide(hidden: boolean) {
    window.localStorage.setItem(checklistKey, hidden ? "hidden" : "shown");
    setSkip(hidden);
  }
  return <div className="product-page overview">
    <Heading title="Workspace overview" description={workspace.name} actions={<><ButtonLink href="/templates"><LayoutTemplate size={16} /> Browse templates</ButtonLink>{workspace.role !== "viewer" && <ButtonLink href="/workflows/new" kind="primary"><Plus size={16} /> New workflow</ButtonLink>}</>} />
    {stats.isPending && <Load>Loading workspace totals…</Load>}
    <Failure error={stats.error} retry={() => void stats.refetch()} />
    <section className="operational-grid" aria-label="Workspace statistics" aria-busy={stats.isPending}>
      {tiles.map(([label, value, caption, href]) => <Link className="operational-metric" key={label} href={href} onClick={label === "Failed runs" ? () => setFailedOnly(true) : undefined}>
        <span>{label}<ChevronRight aria-hidden="true" size={14} /></span><strong>{value ?? "—"}</strong><small>{caption}</small>
      </Link>)}
    </section>
    {starter && <section className="starter-strip"><span className="tile-icon"><LayoutTemplate size={19} /></span><div><h2>Run your first automation</h2><p>Use a sample file to try a template and inspect its output.</p></div><ButtonLink href="/templates">Choose a template <ArrowRight size={15} /></ButtonLink><button className="button quiet" onClick={() => skipGuide(true)}>Dismiss</button></section>}
    <div className="overview-panels">
      <section className="product-panel" id="workspace-activity">
        <div className="panel-title"><div><h2>Execution activity</h2><p>Latest runs and failures in this workspace</p></div><ButtonLink href="/executions" kind="quiet">All executions <ChevronRight size={15} /></ButtonLink></div>
        <div className="activity-toggle" aria-label="Activity filter"><button aria-pressed={!failedOnly} onClick={() => setFailedOnly(false)}>Recent</button><button aria-pressed={failedOnly} onClick={() => setFailedOnly(true)}><CircleAlert size={14} /> Failed</button></div>
        <Failure error={runs.error} retry={() => void runs.refetch()} />
        {runs.isPending && <Load>Loading executions…</Load>}
        {runs.data?.items.length === 0 && <State icon={<Activity size={19} />} title={failedOnly ? "No failed executions" : "No executions yet"} description={failedOnly ? undefined : "Run a workflow to see its status and outputs here."} />}
        {runs.data?.items.map((run) => <Link prefetch={false} key={run.id} className="activity-row" href={`/executions/${run.id}`}><span className="activity-name"><strong>{run.workflow_name}</strong><small>{dateTime(run.created_at)}</small></span><Status value={run.status} /><ChevronRight size={14} /></Link>)}
      </section>
      <div className="overview-stack">
        <section className="product-panel">
          <div className="panel-title"><div><h2>Upcoming schedules</h2><p>Published automations</p></div><CalendarClock size={17} /></div>
          <Failure error={schedules.error} retry={() => void schedules.refetch()} />
          {schedules.isPending && <Load>Loading schedules…</Load>}
          {schedules.data?.items.length === 0 && <div className="compact-empty"><p>No upcoming runs.</p><ButtonLink href="/schedules" kind="quiet">View schedules <ArrowRight size={15} /></ButtonLink></div>}
          {schedules.data?.items.map((schedule) => <Link prefetch={false} className="activity-row" href={`/schedules/${schedule.id}`} key={schedule.id}><span className="activity-name"><strong>{schedule.name}</strong><small>{dateTime(schedule.next_run_at)}</small></span><ChevronRight size={15} /></Link>)}
        </section>
        <section className="overview-links" aria-label="Quick actions"><Link href="/files"><FileText size={16} /> Open workspace files <ChevronRight size={14} /></Link>{stats.data?.workflows === 0 && skip && <button onClick={() => skipGuide(false)}>Show getting started <ChevronRight size={14} /></button>}</section>
      </div>
    </div>
  </div>;
}
