"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, CalendarClock, ChevronRight, Clock3, Plus, Search, Workflow as WorkflowIcon } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useDeferredValue, useState, type FormEvent } from "react";
import { ApiError, workflowApi, type Workflow, type WorkflowDraft, type Workspace } from "../workflows/api";
import { productApi, type Schedule } from "./api";
import { ButtonLink, dateTime, Failure, Heading, Load, Pages, State, Status } from "./ui";

function draftOf(workflow: Workflow): WorkflowDraft {
  return { name: workflow.name, definition: workflow.definition, schedule_seconds: workflow.schedule_seconds, cron: workflow.cron ?? null, timezone: workflow.timezone ?? null, timeout_seconds: workflow.timeout_seconds };
}

export function WorkflowList({ workspace }: { workspace: Workspace }) {
  const api = productApi(workspace.id);
  const router = useRouter();
  const client = useQueryClient();
  const allowed = workspace.role !== "viewer";
  const [search, setSearch] = useState("");
  const [state, setState] = useState("");
  const [sort, setSort] = useState("updated");
  const [offset, setOffset] = useState(0);
  const term = useDeferredValue(search);
  const list = useQuery({ queryKey: ["workflow-list", workspace.id, term, state, sort, offset], queryFn: () => api.workflows(15, offset, term, state, sort) });
  const duplicate = useMutation({ mutationFn: async (id: string) => {
    const workflow = await workflowApi(workspace.id).workflow(id);
    return workflowApi(workspace.id).save(undefined, { ...draftOf(workflow), name: `${workflow.name.slice(0, 112)} copy`, schedule_seconds: null, cron: null, timezone: null });
  }, onSuccess: (workflow) => { void client.invalidateQueries({ queryKey: ["workflow-list", workspace.id] }); router.push(`/workflows/${workflow.id}`); } });
  const items = [...(list.data?.items ?? [])];
  return <div className="product-page">
    <Heading title="Workflows" description="Build, publish and manage the automations that run in this workspace." actions={allowed && <ButtonLink href="/workflows/new" kind="primary"><Plus size={16} /> New workflow</ButtonLink>} />
    <section className="product-panel"><div className="table-tools"><label className="search-field"><Search size={17} /><input aria-label="Search workflows" placeholder="Search workflows…" maxLength={120} value={search} onChange={(event) => { setSearch(event.target.value); setOffset(0); }} /></label>
      <select aria-label="Workflow state" value={state} onChange={(event) => { setState(event.target.value); setOffset(0); }}><option value="">All states</option><option value="published">Published</option><option value="unpublished">Unpublished</option><option value="scheduled">Scheduled</option></select>
      <select aria-label="Sort workflows" value={sort} onChange={(event) => { setSort(event.target.value); setOffset(0); }}><option value="updated">Recently updated</option><option value="name">Name</option></select></div>
      <Failure error={list.error || duplicate.error} retry={list.isError ? () => void list.refetch() : undefined} />
      {list.isPending && <Load>Loading workflows…</Load>}
      {list.data?.items.length === 0 && <State icon={<WorkflowIcon size={23} />} title={term || state ? "No matching workflows" : "No workflows yet"} description={term || state ? "Change the search or filter." : "Choose a business template or build an automation in the editor."}><ButtonLink href="/templates">Explore templates <ChevronRight size={15} /></ButtonLink></State>}
      {!!items.length && <div className="table-scroll"><table className="product-table"><thead><tr><th>Name</th><th>Publication</th><th>Latest run</th><th>Next run</th><th>Updated</th>{allowed && <th>Actions</th>}</tr></thead><tbody>{items.map((item) => {
        return <tr key={item.id}><td><Link prefetch={false} href={`/workflows/${item.id}`}><strong>{item.name}</strong></Link><small>Draft version {item.draft_version}</small></td><td><Status value={item.published_version ? "published" : "draft"} /></td><td>{item.last_execution_id && item.last_execution_status ? <Link href={`/executions/${item.last_execution_id}`}><Status value={item.last_execution_status} /></Link> : "—"}</td><td>{dateTime(item.next_run_at)}</td><td>{dateTime(item.updated_at)}</td>{allowed && <td><button className="button secondary" disabled={duplicate.isPending} aria-label={`Duplicate ${item.name}`} onClick={() => duplicate.mutate(item.id)}>Duplicate</button></td>}</tr>;
      })}</tbody></table></div>}
      <Pages offset={offset} limit={15} more={list.data?.has_more ?? false} setOffset={setOffset} />
    </section>
  </div>;
}

const presets = [
  { label: "Every weekday at 9:00 AM", value: "0 9 * * 1-5" },
  { label: "Every day at 9:00 AM", value: "0 9 * * *" },
  { label: "Every Monday at 9:00 AM", value: "0 9 * * 1" },
];
export function scheduleDescription(schedule: Pick<Schedule, "schedule_seconds" | "cron" | "timezone">) {
  const seconds = schedule.schedule_seconds;
  if (seconds) return seconds % 86400 === 0 ? `Every ${seconds / 86400} day(s)` : seconds % 3600 === 0 ? `Every ${seconds / 3600} hour(s)` : seconds % 60 === 0 ? `Every ${seconds / 60} minute(s)` : `Every ${seconds} seconds`;
  if (schedule.cron) return `${presets.find((item) => item.value === schedule.cron)?.label ?? `Custom cron · ${schedule.cron}`} · ${schedule.timezone ?? "UTC"}`;
  return "Manual only";
}

export function Schedules({ workspace, id }: { workspace: Workspace; id?: string }) {
  const [offset, setOffset] = useState(0);
  const [workflowOffset, setWorkflowOffset] = useState(0);
  const [workflowSearch, setWorkflowSearch] = useState("");
  const term = useDeferredValue(workflowSearch);
  const api = productApi(workspace.id);
  const list = useQuery({ queryKey: ["schedules", workspace.id, offset], queryFn: () => api.schedules(15, offset), enabled: !id });
  const workflow = useQuery({ queryKey: ["workflow", workspace.id, id], queryFn: () => workflowApi(workspace.id).workflow(id!), enabled: !!id && id !== "new" });
  const choices = useQuery({ queryKey: ["schedule-choices", workspace.id, term, workflowOffset], queryFn: () => api.workflows(15, workflowOffset, term), enabled: id === "new" });
  if (id) return <div className="product-page"><ButtonLink href="/schedules" kind="quiet"><ArrowLeft size={15} /> All schedules</ButtonLink><Heading title={id === "new" ? "Choose a workflow" : "Edit schedule"} description="Only the published version controls when an automation runs." />
    {id === "new" ? <section className="product-panel"><div className="table-tools"><label className="search-field"><Search size={16} /><input value={workflowSearch} maxLength={120} onChange={(event) => { setWorkflowSearch(event.target.value); setWorkflowOffset(0); }} placeholder="Find a workflow…" aria-label="Find a workflow to schedule" /></label></div><Failure error={choices.error} />{choices.isPending && <Load />}{choices.data?.items.length === 0 && <State icon={<WorkflowIcon size={21} />} title="No workflows found" description="Create a workflow or change your search." />}{
      choices.data?.items.map((item) => <Link href={`/schedules/${item.id}`} className="activity-row" key={item.id}><span className="activity-name"><strong>{item.name}</strong></span><ChevronRight size={16} /></Link>)}
      <Pages offset={workflowOffset} limit={15} more={choices.data?.has_more ?? false} setOffset={setWorkflowOffset} /></section>
      : <><Failure error={workflow.error} />{workflow.isPending && <Load />}{workflow.data && <ScheduleForm key={`${workflow.data.id}:${workflow.data.draft_version}`} workflow={workflow.data} workspace={workspace} />}</>}
  </div>;
  return <div className="product-page"><Heading title="Schedules" description="See upcoming runs and manage when your published workflows start." actions={workspace.role !== "viewer" && <ButtonLink href="/schedules/new" kind="primary"><Plus size={16} /> Add schedule</ButtonLink>} />
    <section className="product-panel"><div className="panel-title"><div><h2>Upcoming runs</h2><p>Based on the published workflow version</p></div><CalendarClock size={19} /></div>
      <Failure error={list.error} retry={() => void list.refetch()} />{list.isPending && <Load />}{list.data?.items.length === 0 && <State icon={<Clock3 size={23} />} title="No schedules yet" description="Schedule a workflow to run it automatically." />}
      {!!list.data?.items.length && <div className="table-scroll"><table className="product-table"><thead><tr><th>Workflow</th><th>Frequency</th><th>Next run</th><th>Version</th></tr></thead><tbody>{list.data.items.map((schedule) => <tr key={schedule.id}><td><Link href={`/schedules/${schedule.id}`}><strong>{schedule.name}</strong></Link></td><td>{scheduleDescription(schedule)}</td><td>{dateTime(schedule.next_run_at)}</td><td>{schedule.published_version}</td></tr>)}</tbody></table></div>}
      <Pages offset={offset} limit={15} more={list.data?.has_more ?? false} setOffset={setOffset} />
    </section></div>;
}

function ScheduleForm({ workflow, workspace }: { workflow: Workflow; workspace: Workspace }) {
  const [mode, setMode] = useState(workflow.cron ? "cron" : workflow.schedule_seconds ? "interval" : "manual");
  const [cron, setCron] = useState(workflow.cron ?? presets[0].value);
  const [zone, setZone] = useState(workflow.timezone ?? "UTC");
  const [seconds, setSeconds] = useState(workflow.schedule_seconds ?? 3600);
  const [savedVersion, setSavedVersion] = useState<number | undefined>(undefined);
  const client = useQueryClient();
  const router = useRouter();
  const api = workflowApi(workspace.id);
  const zones = ["UTC", ...Intl.supportedValuesOf("timeZone")];
  const save = useMutation({ mutationFn: async () => {
    let expected = savedVersion;
    if (expected === undefined) {
      const draft = await api.saveDraft(workflow.id, { ...draftOf(workflow), schedule_seconds: mode === "interval" ? seconds : null, cron: mode === "cron" ? cron : null, timezone: mode === "cron" ? zone : null }, workflow.draft_version);
      expected = draft.draft_version;
      setSavedVersion(expected);
    }
    await api.publish(workflow.id, expected);
  }, onSuccess: () => {
    for (const key of ["schedules", "workflow", "workflow-list", "upcoming", "stats"]) void client.invalidateQueries({ queryKey: [key, workspace.id] });
    router.push("/schedules");
  } });
  function submit(event: FormEvent) {
    event.preventDefault();
    if (!save.isPending && workspace.role !== "viewer" && window.confirm("Publish the current workflow draft and apply this schedule? This also publishes any other changes in the draft.")) save.mutate();
  }
  return <form className="product-panel setup-form standalone-form" onSubmit={submit}><h2>{workflow.name}</h2>
    <p>Draft version {workflow.draft_version} · {workflow.published_version ? `Published version ${workflow.published_version}` : "Unpublished"}</p>
    <fieldset disabled={save.isPending || savedVersion !== undefined || workspace.role === "viewer"}>
      <legend>Schedule settings</legend><label className="field">Frequency<select value={mode} onChange={(event) => setMode(event.target.value)}><option value="manual">Manual only</option><option value="interval">Repeat at an interval</option><option value="cron">Run at specific times</option></select></label>
      {mode === "interval" && <label className="field">Seconds between runs<input required type="number" min={60} max={2592000} value={seconds} onChange={(event) => setSeconds(Number(event.target.value))} /></label>}
      {mode === "cron" && <><label className="field">Common schedules<select value={presets.some((item) => item.value === cron) ? cron : "custom"} onChange={(event) => setCron(event.target.value === "custom" ? "" : event.target.value)}>{presets.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}<option value="custom">Custom cron expression</option></select></label>
        <label className="field">Cron expression<input required maxLength={120} value={cron} onChange={(event) => setCron(event.target.value)} /></label><label className="field">Time zone<input required list="schedule-timezones" value={zone} onChange={(event) => setZone(event.target.value)} /><datalist id="schedule-timezones">{zones.map((item) => <option key={item} value={item} />)}</datalist></label></>}
    </fieldset><Failure error={save.error} retry={save.error instanceof ApiError && save.error.status === 409 ? () => { setSavedVersion(undefined); save.reset(); void client.invalidateQueries({ queryKey: ["workflow", workspace.id, workflow.id] }); } : undefined} />
    {workspace.role !== "viewer" && <div><button className="button primary" disabled={save.isPending}>{save.isPending ? "Publishing…" : savedVersion !== undefined ? "Retry publication" : "Publish schedule"}</button></div>}
  </form>;
}
