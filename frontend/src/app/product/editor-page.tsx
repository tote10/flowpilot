"use client";

import dynamic from "next/dynamic";
import { useRouter } from "next/navigation";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Workflow as WorkflowIcon } from "lucide-react";
import { useState } from "react";
import { workflowApi, type Workspace } from "../workflows/api";
import { blankWorkflow, exampleWorkflow } from "../workflows/graph";
import { canManageWorkspace } from "../workflows/workspace-admin";
import { ButtonLink, dateTime, Failure, Load, State } from "./ui";

const WorkflowEditor = dynamic(() => import("../workflows/editor").then((module) => module.WorkflowEditor), {
  ssr: false,
  loading: () => <Load>Loading the workflow canvas…</Load>,
});

export function EditorPage({ workspace, id, onDirty }: { workspace: Workspace; id: string; onDirty: (dirty: boolean) => void }) {
  const router = useRouter();
  const client = useQueryClient();
  const api = workflowApi(workspace.id);
  const fresh = id === "new" || id === "example";
  const existing = useQuery({ queryKey: ["workflow", workspace.id, id], queryFn: () => api.workflow(id), enabled: !fresh });
  const initial = id === "example" ? exampleWorkflow : blankWorkflow;
  const [versionHistory, showVersionHistory] = useState(false);
  const versions = useQuery({ queryKey: ["versions", workspace.id, id], queryFn: () => api.versions(id), enabled: !fresh && versionHistory });
  if (fresh && workspace.role === "viewer") return <div className="product-page"><State icon={<WorkflowIcon size={23} />} title="You have view-only access" description="Ask an editor to create the workflow." /></div>;
  return <div className="product-editor">
    <div className="editor-route-actions"><ButtonLink kind="quiet" href="/workflows"><ArrowLeft size={15} /> All workflows</ButtonLink>{!fresh && <button className="button secondary" onClick={() => showVersionHistory(!versionHistory)} aria-expanded={versionHistory}>Version history</button>}{id === "new" && <ButtonLink href="/workflows/example">Load example</ButtonLink>}</div>
    {versionHistory && <div className="version-drawer"><h2>Version history</h2>{versions.isPending && <Load />}<Failure error={versions.error} retry={() => void versions.refetch()} /><ol>{versions.data?.map((version) => <li key={version.number}>Version {version.number} · {version.name} · {dateTime(version.created_at)}</li>)}</ol></div>}
    {!fresh && existing.isPending && <Load>Loading workflow…</Load>}
    <Failure error={existing.error} retry={() => void existing.refetch()} />
    {(fresh || existing.data) && <WorkflowEditor key={id} workspaceId={workspace.id} canListCredentials={canManageWorkspace(workspace)} readOnly={workspace.role === "viewer"} workflow={existing.data}
      initial={existing.data ?? initial} example={id === "example"} onDirty={onDirty}
      onSaved={(item) => {
        onDirty(false);
        client.setQueryData(["workflow", workspace.id, item.id], item);
        for (const key of ["workflow-list", "stats", "versions", "schedules", "upcoming"]) void client.invalidateQueries({ queryKey: [key, workspace.id] });
        if (fresh) router.replace(`/workflows/${item.id}`);
      }}
      onDeleted={() => { onDirty(false); void client.invalidateQueries({ queryKey: ["workflow-list", workspace.id] }); router.replace("/workflows"); }} />}
  </div>;
}
