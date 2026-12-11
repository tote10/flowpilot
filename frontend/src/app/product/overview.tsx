"use client";

import Link from "next/link";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Activity, ArrowDownToLine, ArrowRight, ArrowUpRight, CalendarClock, ChartNoAxesCombined, CheckCircle2, ChevronRight, CircleDashed, Database, FileSpreadsheet, LayoutTemplate, Plus, Workflow } from "lucide-react";
import type { Workspace } from "../workflows/api";
import { productApi } from "./api";
import { ButtonLink, Failure, Load, State, Status, dateTime, formatBytes } from "./ui";

export function Overview({ workspace }: { workspace: Workspace }) {
  const api = productApi(workspace.id);
  const checklistKey = `flowpilot-checklist-${workspace.id}`;
  const [skip, setSkip] = useState(() => typeof window !== "undefined" && window.localStorage.getItem(checklistKey) === "hidden");
  const stats = useQuery({ queryKey: ["stats", workspace.id], queryFn: api.stats, refetchInterval: 20_000 });
  const runs = useQuery({ queryKey: ["recent-runs", workspace.id], queryFn: () => api.executions(5), refetchInterval: 15_000 });
  const schedules = useQuery({ queryKey: ["upcoming", workspace.id], queryFn: () => api.schedules(3) });
  const limits = useQuery({ queryKey: ["limits", workspace.id], queryFn: api.limits, staleTime: 60_000 });
  const counts = stats.data?.executions;
  const total = Object.values(counts ?? {}).reduce((sum, count) => sum + count, 0);
  const succeeded = counts?.succeeded ?? 0;
  const failed = counts?.failed ?? 0;
  const done = succeeded + failed;
  const starter = stats.data?.workflows === 0 && !skip;
  const breakdown = [
    { label: "Succeeded", value: succeeded, tone: "green" },
    { label: "Failed", value: failed, tone: "red" },
    { label: "Other", value: total - done, tone: "blue" },
  ];
  function skipGuide(hidden: boolean) {
    window.localStorage.setItem(checklistKey, hidden ? "hidden" : "shown");
    setSkip(hidden);
  }
  const tiles = [
    { name: "Workflows", value: stats.data?.workflows, detail: "Active in this workspace", icon: Workflow, tone: "purple", href: "/workflows" },
    { name: "Executions", value: stats.data ? total : undefined, detail: "Across retained history", icon: Activity, tone: "blue", href: "/executions" },
    { name: "Success rate", value: stats.data ? done ? `${Math.round(succeeded / done * 100)}%` : "—" : undefined, detail: done ? `${succeeded} succeeded · ${failed} failed` : "Completed runs will appear here", icon: CheckCircle2, tone: "green", href: "/executions" },
    { name: "Storage used", value: stats.data ? formatBytes(stats.data.stored_bytes) : undefined, detail: limits.data ? `of ${formatBytes(limits.data.workspace_bytes)} available` : "Workspace files", icon: Database, tone: "amber", href: "/files" },
  ];
  return <div className="product-page overview">
    <header className="product-heading"><div><h1>Workspace overview</h1><p>Monitor your automations and see what needs attention.</p></div>{workspace.role !== "viewer" && <ButtonLink href="/workflows/new" kind="primary"><Plus size={16} /> New workflow</ButtonLink>}</header>
    <section className="welcome-band" aria-labelledby="welcome-title">
      <div className="welcome-content"><span className="welcome-icon"><Workflow size={20} /></span><h2 id="welcome-title">Make busywork flow.</h2><p>Start with a business template to clean a spreadsheet, extract a document, or automate a recurring report.</p><ButtonLink href="/templates"><LayoutTemplate size={16} /> Explore templates <ArrowRight size={15} /></ButtonLink></div>
      <div className="flow-art" aria-hidden="true"><div className="art-track" /><span className="art-node art-file"><FileSpreadsheet size={23} /></span><span className="art-node art-flow"><Workflow size={27} /></span><span className="art-node art-result"><CheckCircle2 size={23} /></span><span className="art-port port-one" /><span className="art-port port-two" /></div>
    </section>
    <Failure error={stats.error} retry={() => void stats.refetch()} />
    <section className="stat-grid" aria-label="Workspace statistics" aria-busy={stats.isPending}>{tiles.map(({ name, value, detail, icon: Icon, tone, href }) => <Link className="stat-tile" key={name} href={href}>
      <div className="stat-top"><span className={`tile-icon tone-${tone}`}><Icon size={17} /></span><ArrowUpRight size={15} /></div><span className="stat-name">{name}</span><strong>{value ?? "—"}</strong><small>{detail}</small>
    </Link>)}</section>
    <div className="overview-panels">
      <section className="product-panel"><div className="panel-title"><div><h2>Recent executions</h2><p>Latest runs in this workspace</p></div><ButtonLink href="/executions" kind="quiet">All executions <ChevronRight size={15} /></ButtonLink></div>
      <Failure error={runs.error} retry={() => void runs.refetch()} />{runs.isPending && <Load>Loading executions…</Load>}
      {runs.data?.items.length === 0 && <State icon={<ChartNoAxesCombined size={23} />} title="Your first run starts here" description="Run a template or a workflow to see the result and activity here."><ButtonLink href="/templates">Find a template <ArrowRight size={15} /></ButtonLink></State>}
      {runs.data?.items.map((run) => <Link prefetch={false} className="activity-row" key={run.id} href={`/executions/${run.id}`}><span className="tile-icon"><Activity size={16} /></span><span className="activity-name"><strong>{run.workflow_name}</strong><small>{dateTime(run.created_at)}</small></span><Status value={run.status} /><ChevronRight size={15} /></Link>)}
      </section>
      <div className="overview-stack"><section className="product-panel"><div className="panel-title"><div><h2>{starter ? "Getting started" : "Upcoming schedules"}</h2><p>{starter ? "Take your first automation from setup to result" : "Next planned automation runs"}</p></div>{starter ? <button className="button quiet" onClick={() => skipGuide(true)}>Skip guide</button> : <CalendarClock size={18} />}</div>
      {starter ? <div className="checklist"><Link href="/templates"><CircleDashed size={19} /><span><strong>Choose a template</strong><small>Pick a process you already do</small></span><ChevronRight size={15} /></Link><Link href="/files">{stats.data?.stored_files ? <CheckCircle2 size={19} /> : <CircleDashed size={19} />}<span><strong>Add a sample file</strong><small>Upload a document or spreadsheet</small></span><ChevronRight size={15} /></Link><Link href="/executions"><ArrowDownToLine size={19} /><span><strong>Review your result</strong><small>See what ran and download artifacts</small></span><ChevronRight size={15} /></Link></div>
        : <><Failure error={schedules.error} retry={() => void schedules.refetch()} />{schedules.isPending && <Load>Loading schedules…</Load>}{schedules.data?.items.length === 0 && <State icon={<CalendarClock size={21} />} title="No schedules yet" description="Add a schedule to run a published workflow automatically."><ButtonLink href="/schedules">View schedules <ArrowRight size={15} /></ButtonLink></State>}
          {schedules.data?.items.map((schedule) => <Link prefetch={false} className="activity-row" href={`/schedules/${schedule.id}`} key={schedule.id}><span className="activity-name"><strong>{schedule.name}</strong><small>{dateTime(schedule.next_run_at)}</small></span><ChevronRight size={15} /></Link>)}</>}
      </section>
      {stats.data?.workflows === 0 && skip && <button className="button quiet" onClick={() => skipGuide(false)}>Show getting started</button>}
      {total > 0 && <section className="product-panel outcome-panel"><div className="panel-title"><div><h2>Run outcomes</h2><p>Across retained execution history</p></div><Activity size={17} /></div>
        <div className="outcome-content"><div className="outcome-chart" aria-hidden="true">{breakdown.filter((item) => item.value).map((item) => <span className={`outcome-${item.tone}`} key={item.label} style={{ flexGrow: item.value }} />)}</div><ul aria-label="Execution outcome totals">{breakdown.map((item) => <li key={item.label}><i aria-hidden="true" className={`outcome-${item.tone}`} />{item.label}<strong>{item.value}</strong></li>)}</ul></div>
      </section>}
      </div>
    </div>
  </div>;
}
