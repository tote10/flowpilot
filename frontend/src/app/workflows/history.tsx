import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Activity, ArrowLeft, ChevronRight, RefreshCw } from "lucide-react";
import { useEffect, useState } from "react";
import { watchExecution, workflowApi, type Execution } from "./api";

const pageSize = 24;

export function formatExecutionTimestamp(value: string | null | undefined) {
  if (!value) return "—";
  const date = new Date(value);
  if (!Number.isFinite(date.getTime())) return "—";
  return new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "medium" }).format(date);
}

function Status({ status }: { status: Execution["status"] | Execution["steps"][number]["status"] }) {
  return <span className={`status status-${status}`}>{status}</span>;
}

export function ExecutionHistory({
  readOnly, workspaceId, workflowId, executionId, onSelect,
}: {
  readOnly: boolean;
  workspaceId: string;
  workflowId: string;
  executionId: string | null;
  onSelect: (id: string | null) => void;
}) {
  const api = workflowApi(workspaceId);
  const [page, setPage] = useState(0);
  const queryClient = useQueryClient();
  const history = useQuery({
    queryKey: ["executions", workspaceId, workflowId, page],
    queryFn: () => api.executions(workflowId, pageSize + 1, page * pageSize),
    refetchInterval: page === 0 && !executionId ? 3500 : false,
  });
  const selected = useQuery({
    queryKey: ["execution", workspaceId, executionId],
    queryFn: () => api.execution(executionId!),
    enabled: !!executionId,
    refetchInterval: (query) =>
      query.state.data?.status === "queued" || query.state.data?.status === "running" ? 5000 : false,
  });

  const action = useMutation({
    mutationFn: ({ id, kind }: { id: string; kind: "cancel" | "replay" }) =>
      kind === "cancel" ? api.cancel(id) : api.replay(id),
    onSuccess: (result) => {
      queryClient.setQueryData(["execution", workspaceId, result.id], result);
      void queryClient.invalidateQueries({ queryKey: ["executions", workspaceId, workflowId] });
      onSelect(result.id);
    },
  });
  const run = selected.data;
  const active = run?.status === "queued" || run?.status === "running";
  useEffect(() => {
    if (!executionId || !active) return;
    const controller = new AbortController();
    const key = ["execution", workspaceId, executionId];
    void watchExecution(workspaceId, executionId, controller.signal, (snapshot) => {
      if (controller.signal.aborted) return;
      void queryClient.cancelQueries({ queryKey: key, exact: true }, { revert: false });
      queryClient.setQueryData<Execution>(key, (previous) =>
        previous && previous.status !== "queued" && previous.status !== "running" ? previous : snapshot
      );
    }).catch(() => {
      if (!controller.signal.aborted) void queryClient.invalidateQueries({ queryKey: key });
    });
    return () => controller.abort();
  }, [active, executionId, queryClient, workspaceId]);

  return (
    <section className="history">
      <div className="history-header">
        <div>
          {executionId && <button className="button quiet" onClick={() => onSelect(null)}><ArrowLeft size={15} /> All runs</button>}
          <h2>{executionId ? "Execution details" : "Execution history"}</h2>
        </div>
        <div className="inline-actions">
          {!readOnly && run && <button className="button secondary" disabled={action.isPending} onClick={() => {
            if (!active && !window.confirm("Replay can repeat external actions. Queue this execution again?")) return;
            action.mutate({ id: run.id, kind: active ? "cancel" : "replay" });
          }}>{active ? "Cancel execution" : "Replay execution"}</button>}
          <button className="button secondary" onClick={() => executionId ? selected.refetch() : history.refetch()}><RefreshCw size={15} /> Refresh</button>
        </div>
      </div>
      {executionId ? (
        <>
          {selected.isPending && <p role="status">Loading execution…</p>}
          {selected.isError && <p className="notice failure" role="alert">{selected.error.message}</p>}
          {action.isError && <p className="notice failure" role="alert">{action.error.message}</p>}
          {selected.data && <ExecutionDetails execution={selected.data} />}
        </>
      ) : (
        <>
          {history.isPending && <p role="status">Loading runs…</p>}
          {history.isError && <p className="notice failure" role="alert">{history.error.message}</p>}
          {history.data?.length === 0 && <div className="empty"><Activity size={23} /><p>{page === 0 ? "No executions yet" : "No more executions"}</p></div>}
          {!!history.data?.length && (
            <ul className="execution-list">
              {history.data.slice(0, pageSize).map((run) => (
                <li key={run.id}>
                  <button onClick={() => onSelect(run.id)}>
                    <span><strong>{formatExecutionTimestamp(run.created_at)}</strong><small>{run.trigger} · {run.id.slice(0, 8)}</small></span>
                    <Status status={run.status} /><ChevronRight size={16} />
                  </button>
                </li>
              ))}
            </ul>
          )}
          {(page > 0 || (history.data?.length ?? 0) > pageSize) && <div className="history-pages">
            <button className="button secondary" disabled={page === 0} onClick={() => setPage(page - 1)}>Newer</button>
            <span>Page {page + 1}</span>
            <button className="button secondary" disabled={(history.data?.length ?? 0) <= pageSize} onClick={() => setPage(page + 1)}>Older</button>
          </div>}
        </>
      )}
    </section>
  );
}

function ExecutionDetails({ execution }: { execution: Execution }) {
  return (
    <div className="run-details">
      <div className="run-summary">
        <Status status={execution.status} />
        <span>{execution.trigger} · {formatExecutionTimestamp(execution.created_at)}</span>
        {execution.finished_at && <span>Finished {formatExecutionTimestamp(execution.finished_at)}</span>}
      </div>
      {execution.error && <p className="notice failure" role="alert">{execution.error}</p>}
      <details><summary>Trigger input</summary><pre>{JSON.stringify(execution.input, null, 2)}</pre></details>
      <h3>Steps</h3>
      {execution.steps.length === 0 && <p className="muted">No step results have been recorded.</p>}
      {execution.steps.map((step) => (
        <details key={step.node_id} className="step">
          <summary><span>{step.node_id}</span><small>{step.attempts} {step.attempts === 1 ? "attempt" : "attempts"}</small><Status status={step.status} /></summary>
          {step.error && <p className="notice failure">{step.error}</p>}
          {(step.status === "succeeded" || step.status === "handled") && <pre>{JSON.stringify(step.output, null, 2)}</pre>}
        </details>
      ))}
    </div>
  );
}
