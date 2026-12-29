"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowDown, ArrowUp, Eye, Play, Plus, Save, Trash2 } from "lucide-react";
import { useRouter } from "next/navigation";
import { useId, useState } from "react";
import { ApiError, request, workflowApi, type Json, type WorkflowDraft, type Workspace } from "../workflows/api";
import { productApi } from "./api";
import { fileType, UploadArea } from "./files";
import { ButtonLink, Failure, Heading, human } from "./ui";

type Stage = { id: number; enabled: boolean; values: Record<string, Json> };
type Rule = { column: string; comparison: string; type: string; value: Json };
type Group = { mode: "all" | "any"; conditions: (Group | Rule)[] };
type ColumnProfile = { name: string; type: string; missing?: number; suggestions?: Json[]; suggestions_incomplete?: boolean; format_warning?: boolean; sample_distinct?: number };
type Profile = { columns: ColumnProfile[]; sheets: string[]; rows: Json[][]; total: number; sample_count: number; sample_duplicates: number; max_columns: number; encoding?: string; delimiter?: string };
type Preview = { columns: ColumnProfile[]; rows: Json[][]; input_count: number; output_count: number };
type Source = { encoding?: string | null; delimiter?: string | null; file_id: string; format: Format; header: boolean; sheet: string | null; offset: number; limit: number | null };
type Plan = { source: Source; second: Source | null; combine: Combine | null; operations: Record<string, Json>[] };
const formats = ["csv", "xlsx", "json"] as const;
type Format = typeof formats[number];
type Combine = { mode: "append" | "inner" | "left"; left_key: string | null; right_key: string | null };
const operations: Record<string, string> = {
  filter: "Filter records", select: "Select and reorder columns", deduplicate: "Remove duplicates",
  require: "Require values", rename: "Rename a column", fill: "Fill missing values",
  replace: "Find and replace", normalize: "Normalize text", convert: "Convert a column",
  group: "Group and summarize", calculate: "Calculate a column", combine: "Combine columns", split: "Split a column", sort: "Sort records",
};
const types = ["text", "integer", "number", "boolean", "date", "timestamp", "currency", "percentage"];
const operators: Record<string, string> = { eq: "Equals", ne: "Does not equal", gt: "Greater than", ge: "At least", lt: "Less than", le: "At most", contains: "Contains text", blank: "Is blank" };

function studioWorkflow(name: string, plan: Plan, output: Format, filename: string): WorkflowDraft {
  return {
    name, schedule_seconds: null, timeout_seconds: 180,
    definition: {
      nodes: [
        { id: "start", type: "trigger", label: "Input dataset", position: { x: 40, y: 90 }, config: {} },
        { id: "export", type: "integration", label: "Process dataset and save export", position: { x: 320, y: 90 },
          config: { connector: "studio.export", params: {
            ...plan, source: { ...plan.source, file_id: "{{input.file_id}}" },
            second: plan.second ? { ...plan.second, file_id: "{{input.second_file_id}}" } : null,
            output, filename,
          } },
        },
      ],
      edges: [{ source: "start", target: "export", branch: null }],
    },
  };
}

function comparisonType(column?: ColumnProfile): string {
  return types.includes(column?.type ?? "") ? column!.type : "text";
}

function nextSchema(schema: ColumnProfile[], values: Record<string, Json>): ColumnProfile[] {
  const find = (name: Json) => schema.find((column) => column.name === name);
  switch (values.operation) {
    case "select":
      return (values.columns as Json[]).flatMap((name) => find(name) ?? []);
    case "rename":
      return schema.map((column) => column.name === values.column ? { ...column, name: String(values.name) } : column);
    case "calculate":
    case "combine":
      return [...schema, { name: String(values.name), type: values.operation === "calculate" ? "number" : "text" }];
    case "split":
      return [...schema, ...(values.names as string[]).map((name) => ({ name, type: "text" }))];
    case "convert":
    case "replace":
    case "fill":
    case "normalize":
      return schema.map((column) => column.name === values.column ? { name: column.name, type: values.operation === "convert" ? String(values.type ?? "text") : values.operation === "normalize" ? "text" : "mixed" } : column);
    case "group": {
      const groups = (values.group_by as Json[]).flatMap((name) => find(name) ?? []);
      const measures = values.measures as { name: string; operation: string }[];
      return [...groups, ...measures.map(({ name, operation }) => ({ name, type: operation === "count" ? "integer" : "number" }))];
    }
    default:
      return schema;
  }
}

function referencedColumns(values: Record<string, Json>): string[] {
  function rules(group: Group): string[] {
    return group.conditions.flatMap((item) => "conditions" in item ? rules(item) : [item.column]);
  }
  switch (values.operation) {
    case "filter": return rules(values.condition as Group);
    case "select": case "deduplicate": case "require": return values.columns as string[];
    case "calculate": case "combine": return [String(values.left), String(values.right)];
    case "group": return [...values.group_by as string[], ...(values.measures as { column?: string }[]).flatMap(({ column }) => column ? [column] : [])];
    default: return [String(values.column ?? "")];
  }
}

function studioError(error: unknown): unknown {
  return error instanceof ApiError && error.status === 422 && !error.contractMismatch ? error.message : error;
}

function invalidCondition(group: Group): boolean {
  return group.conditions.some((item) => {
    if ("conditions" in item) return invalidCondition(item);
    if (item.comparison === "blank" || item.type === "text" || item.type === "boolean") return false;
    const value = String(item.value ?? "").trim();
    if (!value) return true;
    if (item.type === "integer") return !/^[+-]?\d+$/.test(value);
    if (item.type === "date" || item.type === "timestamp") return !Number.isFinite(Date.parse(value));
    if (item.type === "number") return !/^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?$/.test(value) || !Number.isFinite(Number(value));
    const amount = value.replace(/^[+-]?(?:[$€£¥]|[A-Z]{3}\s+)\s*|%$/g, "").trim();
    return !/^[+-]?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?$/.test(amount);
  });
}

export function Studio({ workspace }: { workspace: Workspace }) {
  const router = useRouter();
  const client = useQueryClient();
  const [selected, setSelected] = useState("");
  const [sheet, setSheet] = useState("");
  const [header, setHeader] = useState(true);
  const [encoding, setEncoding] = useState("");
  const [delimiter, setDelimiter] = useState("");
  const [other, setOther] = useState("");
  const [otherSheet, setOtherSheet] = useState("");
  const [combine, setCombine] = useState<Combine>({ mode: "append", left_key: null, right_key: null });
  const [partial, setPartial] = useState(false);
  const [limit, setLimit] = useState(100);
  const [offset, setOffset] = useState(0);
  const [output, setOutput] = useState<Format>("csv");
  const [name, setName] = useState("Process a dataset");
  const [basename, setBasename] = useState("processed-data");
  const [stages, setStages] = useState<Stage[]>([]);
  const [previous, setPrevious] = useState<Stage[][]>([]);
  const [activeStage, setActiveStage] = useState<number>();
  const [sequence, setSequence] = useState(1);
  const [suggestedTypes, setSuggestedTypes] = useState<Record<string, string>>({});
  const [saved, setSaved] = useState<{ id: string; serialized: string }>();
  const [previewKey, setPreviewKey] = useState("");
  const api = productApi(workspace.id);
  const files = useQuery({ queryKey: ["files", workspace.id], queryFn: api.files });
  const candidates = files.data?.filter((file) => formats.includes(fileType(file.filename) as Format)) ?? [];
  const inputFile = candidates.find((file) => file.id === selected);
  const otherFile = candidates.find((file) => file.id === other);
  const format = fileType(inputFile?.filename ?? "") as Format;
  const editor = workspace.role !== "viewer";
  const headers = { "X-Workspace-Id": workspace.id };
  const primary: Source = { file_id: selected, format, header, sheet: sheet || null, encoding: encoding || null, delimiter: delimiter || null, offset: 0, limit: null };
  const second: Source | null = otherFile ? { file_id: other, format: fileType(otherFile.filename) as Format, sheet: otherSheet || null, header: true, offset: 0, limit: null } : null;
  const inspected = useQuery({ queryKey: ["studio-profile", workspace.id, primary], enabled: !!inputFile, retry: false,
    queryFn: () => request<Profile>("/files/studio/profile", "POST", primary, headers) });
  const otherProfile = useQuery({ queryKey: ["studio-profile", workspace.id, second], enabled: !!second, retry: false,
    queryFn: () => request<Profile>("/files/studio/profile", "POST", second, headers) });
  const firstSheets = useQuery({ queryKey: ["studio-worksheets", workspace.id, selected], enabled: format === "xlsx" && inspected.isError, retry: false,
    queryFn: () => request<{ sheets: string[] }>(`/files/studio/worksheets/${encodeURIComponent(selected)}`, "GET", undefined, headers) });
  const secondSheets = useQuery({ queryKey: ["studio-worksheets", workspace.id, other], enabled: second?.format === "xlsx" && otherProfile.isError, retry: false,
    queryFn: () => request<{ sheets: string[] }>(`/files/studio/worksheets/${encodeURIComponent(other)}`, "GET", undefined, headers) });
  const worksheets = inspected.data?.sheets ?? firstSheets.data?.sheets ?? [];
  const otherWorksheets = otherProfile.data?.sheets ?? secondSheets.data?.sheets ?? [];
  const sourceColumns = (inspected.data?.columns ?? []).map((column) => ({ ...column, type: suggestedTypes[column.name] ?? column.type }));
  const leftNames = sourceColumns.map((column) => column.name);
  const rightColumns = otherProfile.data?.columns ?? [];
  const rightNames = rightColumns.map((column) => column.name);
  const canJoin = !second || (otherProfile.isSuccess && (combine.mode === "append"
    ? JSON.stringify(leftNames) === JSON.stringify(rightNames)
    : leftNames.includes(combine.left_key ?? "") && rightNames.includes(combine.right_key ?? "")));
  const initial = [...sourceColumns, ...(second && combine.mode !== "append"
    ? rightColumns.filter((column) => column.name !== combine.right_key).map((column) => ({ ...column, name: leftNames.includes(column.name) ? column.name + " (right)" : column.name }))
    : [])];
  const schemas = stages.reduce<ColumnProfile[][]>((all, stage) => {
    const before = all[all.length - 1];
    return [...all, stage.enabled ? nextSchema(before, stage.values) : before];
  }, [initial]);
  const issues = stages.map((stage, index) => {
    if (!stage.enabled) return "";
    const columns = schemas[index].map((column) => column.name);
    const missing = referencedColumns(stage.values).find((column) => !columns.includes(column));
    if (missing !== undefined) return missing ? `Column “${missing}” is unavailable at this step.` : "Choose a column.";
    if (stage.values.operation === "filter" && invalidCondition(stage.values.condition as Group)) return "Enter a comparison value that matches the selected type.";
    if (stage.values.operation === "split" && !String(stage.values.separator ?? "").length) return "Enter a split separator.";
    const updated = schemas[index + 1].map((column) => column.name);
    if (updated.some((column) => !column.trim() || column.length > 120) || new Set(updated).size !== updated.length || updated.length > (inspected.data?.max_columns ?? 256)) return `Use unique column names and keep at most ${inspected.data?.max_columns ?? 256} columns.`;
    if (stage.values.operation === "group" && (stage.values.measures as { operation: string; column?: string }[]).some(({ operation, column }) => operation !== "count" && !column)) return "Choose a column for each numeric summary.";
    return "";
  });
  const validRange = !partial || (Number.isSafeInteger(limit) && limit > 0 && Number.isSafeInteger(offset) && offset >= 0);
  const plan: Plan = {
    source: { ...primary, offset: partial ? offset : 0, limit: partial ? limit : null },
    second, combine: second ? combine : null,
    operations: stages.filter((stage) => stage.enabled).map((stage) => stage.values),
  };
  const planKey = JSON.stringify(plan);
  const joinedColumnsValid = initial.length <= (inspected.data?.max_columns ?? 256) && new Set(initial.map(({ name: column }) => column)).size === initial.length;
  const ready = inspected.isSuccess && canJoin && joinedColumnsValid && validRange && !issues.some(Boolean);
  const preview = useQuery({ queryKey: ["studio-preview", workspace.id, planKey], enabled: ready && previewKey === planKey, retry: false,
    queryFn: () => request<Preview>("/files/studio/preview", "POST", plan, headers) });
  const save = useMutation({
    mutationFn: async (run: boolean) => {
      const workflows = workflowApi(workspace.id);
      const definition = studioWorkflow(name.trim(), plan, output, `${basename.trim()}.${output}`);
      const serialized = JSON.stringify(definition);
      const id = saved?.serialized === serialized ? saved.id : (await workflows.save(saved?.id, definition)).id;
      setSaved({ id, serialized });
      void client.invalidateQueries({ queryKey: ["workflow-list", workspace.id] });
      if (run) {
        const execution = await workflows.run(id, { file_id: selected, ...(other ? { second_file_id: other } : {}) });
        router.push(`/executions/${execution.id}`);
      }
    },
  });
  function switchFile(id: string) {
    setSelected(id); setSheet(""); setHeader(true); setEncoding(""); setDelimiter(""); setSuggestedTypes({}); setPreviewKey("");
    setOther(""); setOtherSheet(""); setCombine({ mode: "append", left_key: null, right_key: null });
  }
  function changeStages(update: Stage[]) {
    setPrevious([...previous.slice(-19), stages]);
    setStages(update);
    setPreviewKey("");
  }
  function move(index: number, direction: number) {
    const next = [...stages];
    [next[index], next[index + direction]] = [next[index + direction], next[index]];
    changeStages(next);
  }
  const canSave = editor && ready && !!name.trim() && !!basename.trim() && !/[\\/]/.test(basename) && !save.isPending;
  return <div className="product-page studio-page">
    <Heading title="Data studio" description="Prepare a dataset, review a sample, and export the complete result." />
    <section className="product-panel setup-form">
      <h2>Input dataset</h2>
      <div className="inline-actions">
        <label className="field">Workspace file<select value={selected} onChange={(event) => switchFile(event.target.value)}>
          <option value="">Choose a CSV, Excel or JSON file</option>{candidates.map((file) => <option key={file.id} value={file.id}>{file.filename}</option>)}
        </select></label>
        {format === "xlsx" && <label className="field">Worksheet<select value={sheet} onChange={(event) => { setSheet(event.target.value); setSuggestedTypes({}); }}>
          <option value="">First worksheet</option>{worksheets.map((value) => <option key={value}>{value}</option>)}
        </select></label>}
        {inputFile && format !== "json" && <label className="check-field"><input type="checkbox" checked={header} onChange={(event) => { setHeader(event.target.checked); setSuggestedTypes({}); }} /> First row contains headings</label>}
      </div>
      {editor && <details open={!selected || undefined}><summary>Upload a dataset</summary><UploadArea workspace={workspace.id} accept=".csv,.xlsx,.json" onUpload={(file) => switchFile(file.id)} /></details>}
      {inputFile && format === "csv" && <details><summary>CSV import settings</summary><div className="inline-actions">
        <label className="field">Encoding<select value={encoding} onChange={(event) => { setEncoding(event.target.value); setSuggestedTypes({}); }}><option value="">Detect automatically</option>{["utf-8", "utf-8-sig", "utf-16", "utf-32", "cp1252"].map((value) => <option key={value} value={value}>{value.toUpperCase()}</option>)}</select></label>
        <label className="field">Delimiter<select value={delimiter} onChange={(event) => { setDelimiter(event.target.value); setSuggestedTypes({}); }}><option value="">Detect automatically</option><option value=",">Comma</option><option value=";">Semicolon</option><option value={"\t"}>Tab</option><option value="|">Pipe</option></select></label>
      </div></details>}
      <Failure error={files.error || studioError(inspected.error)} retry={inspected.isError ? () => void inspected.refetch() : undefined} />
      {selected && inspected.isFetching && <p role="status">Reading records and detecting columns…</p>}
      {inputFile && inspected.data && <>
        <p><strong>{inputFile.filename}</strong> · {new Intl.NumberFormat().format(inputFile.size)} bytes · {inspected.data.total.toLocaleString()} {inspected.data.total === 1 ? "record" : "records"} · {sourceColumns.length} {sourceColumns.length === 1 ? "column" : "columns"}{inspected.data.encoding && ` · ${inspected.data.encoding.toUpperCase()}`}{inspected.data.delimiter && ` · ${({ ",": "Comma", ";": "Semicolon", "\t": "Tab", "|": "Pipe" } as Record<string, string>)[inspected.data.delimiter]} delimiter`}</p>
        <PreviewTable title="Input sample preview" columns={sourceColumns.map(({ name, type }) => `${name} · ${human(type)}`)} rows={inspected.data.rows} count={inspected.data.total} countLabel="input records" />
        <details><summary>Column types and data quality</summary>
          <p className="hint">Missing counts cover the full dataset. Type detection, distinct values, and duplicate counts use {inspected.data.sample_count.toLocaleString()} sampled records. Values stay unchanged until you add a conversion step.</p>
          <p>{inspected.data.sample_duplicates.toLocaleString()} duplicate records in the sample.</p>
          <div className="table-scroll"><table className="product-table"><thead><tr><th>Column</th><th>Type for suggestions</th><th>Missing</th><th>Sample distinct</th><th>Review</th></tr></thead><tbody>
            {sourceColumns.map((column) => <tr key={column.name}><th scope="row">{column.name}</th><td><select aria-label={`Type for ${column.name}`} value={column.type} onChange={(event) => setSuggestedTypes({ ...suggestedTypes, [column.name]: event.target.value })}>
              {[...new Set([column.type, ...types, "identifier", "mixed", "empty"])].map((type) => <option key={type} value={type}>{human(type)}</option>)}</select></td><td>{column.missing}</td><td>{column.sample_distinct}</td><td>{column.type === "mixed" ? "Mixed types" : column.format_warning ? "Leading or trailing whitespace" : "—"}</td></tr>)}
          </tbody></table></div>
        </details>
      </>}
    </section>
    {inspected.data && <>
      <section className="product-panel setup-form">
        <details><summary>Combine datasets</summary>
          <div className="inline-actions">
            <label className="field">Second workspace file<select value={other} onChange={(event) => { setOther(event.target.value); setOtherSheet(""); setCombine({ mode: "append", left_key: null, right_key: null }); }}><option value="">Use one dataset</option>{candidates.map((file) => <option key={file.id} value={file.id}>{file.filename}</option>)}</select></label>
            {second?.format === "xlsx" && <label className="field">Second worksheet<select value={otherSheet} onChange={(event) => { setOtherSheet(event.target.value); setCombine({ ...combine, right_key: null }); }}><option value="">First worksheet</option>{otherWorksheets.map((item) => <option key={item}>{item}</option>)}</select></label>}
            {second && <label className="field">Join mode<select value={combine.mode} onChange={(event) => setCombine({ ...combine, mode: event.target.value as Combine["mode"] })}><option value="append">Append matching columns</option><option value="inner">Keep matching records</option><option value="left">Keep all first-file records</option></select></label>}
            {second && combine.mode !== "append" && <>{selectColumn("First file key", combine.left_key, leftNames, (value) => setCombine({ ...combine, left_key: value || null }))}{selectColumn("Second file key", combine.right_key, rightNames, (value) => setCombine({ ...combine, right_key: value || null }))}</>}
          </div>
          {second && otherProfile.isSuccess && !canJoin && <p className="notice info">{combine.mode === "append" ? "Append requires the same headings in the same order." : "Select matching key columns from both datasets."}</p>}
          {!joinedColumnsValid && <p className="notice failure">The combined dataset needs unique headings and at most {inspected.data.max_columns} columns.</p>}
          <Failure error={studioError(otherProfile.error)} />
        </details>
      </section>
      <section className="product-panel setup-form"><div className="panel-title"><h2>Processing steps</h2>
        <div className="inline-actions">
          <button className="button secondary" disabled={!previous.length} onClick={() => { setStages(previous.at(-1) ?? []); setPrevious(previous.slice(0, -1)); setPreviewKey(""); }}>Undo</button>
          <button className="button secondary" disabled={stages.length >= 24 || !schemas.at(-1)?.length} onClick={() => {
            const column = schemas.at(-1)?.[0];
            changeStages([...stages, { id: sequence, enabled: true, values: initialStage("filter", column?.name ?? "", comparisonType(column)) }]);
            setActiveStage(sequence); setSequence(sequence + 1);
          }}><Plus size={16} /> Add step</button>
          <button className="button secondary" disabled={!ready || preview.isFetching} onClick={() => { setPreviewKey(planKey); if (previewKey === planKey) void preview.refetch(); }}><Eye size={16} /> {preview.isFetching ? "Previewing…" : "Preview result"}</button>
        </div>
      </div>
        {stages.map((stage, index) => {
          const available = schemas[index];
          const choices = available.map((column) => column.name);
          const change = (values: Record<string, Json>) => changeStages(stages.map((item) => item.id === stage.id ? { ...item, values } : item));
          return <section className="studio-step" key={stage.id}>
            <div className="inline-actions">
              <button className="button quiet" aria-expanded={activeStage === stage.id} onClick={() => setActiveStage(activeStage === stage.id ? undefined : stage.id)}>{index + 1}. {operations[String(stage.values.operation)]}</button>
              <label className="check-field"><input type="checkbox" checked={stage.enabled} onChange={(event) => changeStages(stages.map((item) => item.id === stage.id ? { ...item, enabled: event.target.checked } : item))} /> Enabled</label>
              <button className="button secondary" aria-label={`Move step ${index + 1} up`} disabled={!index} onClick={() => move(index, -1)}><ArrowUp size={15} /></button>
              <button className="button secondary" aria-label={`Move step ${index + 1} down`} disabled={index === stages.length - 1} onClick={() => move(index, 1)}><ArrowDown size={15} /></button>
              <button className="button danger" aria-label={`Remove step ${index + 1}`} onClick={() => changeStages(stages.filter((item) => item.id !== stage.id))}><Trash2 size={15} /></button>
            </div>
            {issues[index] && <p className="notice failure" role="alert">{issues[index]}</p>}
            {stage.enabled && activeStage === stage.id && <>
              <label className="field">Operation<select value={String(stage.values.operation)} onChange={(event) => change(initialStage(event.target.value, choices[0] ?? "", comparisonType(available[0])))}>{Object.entries(operations).map(([id, label]) => <option key={id} value={id}>{label}</option>)}</select></label>
              <StageFields values={stage.values} columns={choices} profiles={available} onChange={change} />
            </>}
          </section>;
        })}
        <Failure error={previewKey === planKey ? studioError(preview.error) : null} />
        {previewKey === planKey && preview.data && <>
          <PreviewTable title="Processed sample preview" columns={preview.data.columns.map(({ name }) => name)} rows={preview.data.rows} count={preview.data.output_count} countLabel="sample results" />
          <p className="hint" role="status">Sample preview processes up to 500 records from each input range and shows at most 10 processed results. This sample used {preview.data.input_count.toLocaleString()} input records and produced {preview.data.output_count.toLocaleString()} {preview.data.output_count === 1 ? "result" : "results"}. Full execution counts can differ, especially for joins, deduplication, sorting, and summaries. <strong>Run and export</strong> processes the configured range.</p>
        </>}
      </section>
      {editor && <section className="product-panel setup-form"><h2>Export</h2>
        <p className="hint">Run and export executes the saved steps in a worker. With Advanced processing range off, it processes the complete input datasets.</p>
        <details><summary>Advanced processing range</summary>
          <label className="check-field"><input type="checkbox" checked={partial} onChange={(event) => setPartial(event.target.checked)} /> Process only a range of the first dataset</label>
          {partial && <div className="inline-actions"><label className="field">Skip input records<input type="number" min={0} value={offset} onChange={(event) => setOffset(Number(event.target.value))} /></label><label className="field">Records to process<input type="number" min={1} value={limit || ""} onChange={(event) => setLimit(Number(event.target.value))} /></label></div>}
        </details>
        {!validRange && <p className="notice failure">Enter a nonnegative skip count and a positive record count.</p>}
        <p role="status">{partial ? `Processing up to ${limit.toLocaleString()} records after skipping ${offset.toLocaleString()}.` : `Processing all ${inspected.data.total.toLocaleString()} records${second ? " and the complete second dataset" : ""}.`}</p>
        <div className="inline-actions">
          <label className="field">Export format<select value={output} onChange={(event) => setOutput(event.target.value as Format)}>{formats.map((value) => <option key={value} value={value}>{value.toUpperCase()}</option>)}</select></label>
          <label className="field">Output filename<input maxLength={110} value={basename} onChange={(event) => setBasename(event.target.value)} /></label>
          <label className="field">Reusable workflow name<input maxLength={120} value={name} onChange={(event) => setName(event.target.value)} /></label>
        </div>
        <div className="inline-actions"><button className="button secondary" disabled={!canSave} onClick={() => save.mutate(false)}><Save size={16} /> Save workflow</button><button className="button primary" disabled={!canSave} onClick={() => save.mutate(true)}><Play size={16} /> {save.isPending ? "Saving…" : "Run and export"}</button>{saved && <ButtonLink href={`/workflows/${saved.id}`}>Open saved workflow</ButtonLink>}</div>
        <Failure error={studioError(save.error)} />
      </section>}
    </>}
  </div>;
}

function initialStage(operation: string, column: string, type = "text"): Record<string, Json> {
  if (operation === "group") return { operation, group_by: [], measures: [{ name: "Record count", operation: "count" }] };
  if (operation === "filter") return { operation, condition: { mode: "all", conditions: [newRule(column, type)] } };
  if (["select", "deduplicate", "require"].includes(operation)) return { operation, columns: [column] };
  if (operation === "sort") return { operation, column, type };
  if (operation === "rename") return { operation, column, name: "Renamed column" };
  if (["calculate", "combine"].includes(operation)) return { operation, left: column, right: column, name: "New column" };
  if (operation === "split") return { operation, column, names: ["First part", "Remaining text"], separator: "," };
  return { operation, column };
}
function newRule(column: string, type = "text"): Rule {
  return { column, comparison: "eq", type, value: type === "boolean" ? "true" : "" };
}

function selectColumn(label: string, value: Json | undefined, columns: string[], change: (value: string) => void) {
  return <ColumnPicker label={label} value={String(value ?? "")} columns={columns} change={change} />;
}

function ColumnPicker({ label, value, columns, change }: { label: string; value: string; columns: string[]; change: (value: string) => void }) {
  const id = useId();
  return <label className="field">{label}<input list={id} value={value} placeholder="Find a column" onChange={(event) => change(event.target.value)} />
    <datalist id={id}>{columns.map((column) => <option key={column} value={column} />)}</datalist>
  </label>;
}

function StageFields({ values, columns, profiles, onChange }: { values: Record<string, Json>; columns: string[]; profiles: ColumnProfile[]; onChange: (value: Record<string, Json>) => void }) {
  const kind = String(values.operation);
  const update = (key: string, value: Json) => onChange({ ...values, [key]: value });
  const text = (label: string, key: string, fallback = "") => <label className="field">{label}<input value={String(values[key] ?? fallback)} onChange={(event) => update(key, event.target.value)} /></label>;
  const options = (label: string, key: string, choices: string[]) => <label className="field">{label}<select value={String(values[key] ?? choices[0])} onChange={(event) => update(key, event.target.value)}>{choices.map((item) => <option key={item} value={item}>{human(item)}</option>)}</select></label>;
  if (kind === "group") return <GroupFields values={values} columns={columns} update={update} />;
  if (kind === "filter") return <Conditions value={values.condition as Group} columns={profiles} change={(value) => update("condition", value)} />;
  if (["select", "deduplicate", "require"].includes(kind)) {
    const chosen = (values.columns as string[] | undefined) ?? [];
    return <div className="inline-actions">
      {chosen.map((column, index) => <div key={index} className="inline-actions">{selectColumn(`Column ${index + 1}`, column, columns, (value) => update("columns", chosen.map((item, i) => i === index ? value : item)))}
        <button className="button secondary" disabled={chosen.length < 2} onClick={() => update("columns", chosen.filter((_, i) => index !== i))}>Remove column {index + 1}</button></div>)}
      <button className="button secondary" disabled={chosen.length >= columns.length} onClick={() => update("columns", [...chosen, columns.find((item) => !chosen.includes(item)) ?? ""])}>Add column</button>
    </div>;
  }
  const numericFirst = [...columns].sort((left, right) => Number(profiles.some(({ name, type }) => name === right && ["integer", "number", "currency", "percentage"].includes(type))) - Number(profiles.some(({ name, type }) => name === left && ["integer", "number", "currency", "percentage"].includes(type))));
  if (["calculate", "combine"].includes(kind)) return <div className="inline-actions">
    {selectColumn("Left column", values.left, kind === "calculate" ? numericFirst : columns, (value) => update("left", value))}
    {selectColumn("Right column", values.right, kind === "calculate" ? numericFirst : columns, (value) => update("right", value))}
    {text("New column name", "name")}
    {kind === "calculate" ? options("Arithmetic", "operator", ["add", "subtract", "multiply", "divide"]) : text("Separator", "separator", " ")}
  </div>;
  return <div className="inline-actions">
    {selectColumn("Column", values.column, columns, (value) => kind === "sort"
      ? onChange({ ...values, column: value, type: comparisonType(profiles.find(({ name }) => name === value)) })
      : update("column", value))}
    {kind === "rename" && text("New column name", "name")}
    {kind === "fill" && text("Fill with", "value")}
    {kind === "replace" && <>{text("Find", "value")}{text("Replace with", "replacement")}</>}
    {kind === "normalize" && options("Text operation", "normalization", ["trim", "lower", "upper", "collapse"])}
    {kind === "convert" && options("Convert to", "type", types)}
    {kind === "split" && <>{text("Separator", "separator", ",")}
      <label className="field">New headings (separated by a vertical bar)<input value={(values.names as string[]).join("|")} onChange={(event) => update("names", event.target.value.split("|"))} /></label></>}
    {kind === "sort" && options("Sort values as", "type", ["raw", ...types])}
    {kind === "sort" && <label className="check-field"><input type="checkbox" checked={values.descending === true} onChange={(event) => update("descending", event.target.checked)} /> Descending</label>}
  </div>;
}

function GroupFields({ values, columns, update }: { values: Record<string, Json>; columns: string[]; update: (key: string, value: Json) => void }) {
  const groups = values.group_by as string[];
  const measures = values.measures as { name: string; operation: string; column?: string }[];
  function change(index: number, patch: Partial<typeof measures[number]>) {
    update("measures", measures.map((item, position) => position === index ? { ...item, ...patch } : item));
  }
  return <div>
    <fieldset><legend>Group by</legend>{columns.map((column) => <label className="check-field" key={column}><input type="checkbox" checked={groups.includes(column)} disabled={groups.length >= 10 && !groups.includes(column)} onChange={(event) => update("group_by", event.target.checked ? [...groups, column] : groups.filter((item) => item !== column))} />{column}</label>)}</fieldset>
    {measures.map((measure, index) => <div className="inline-actions" key={index}>
      <label className="field">Summary name<input value={measure.name} onChange={(event) => change(index, { name: event.target.value })} /></label>
      <label className="field">Summary operation<select value={measure.operation} onChange={(event) => change(index, { operation: event.target.value })}>{["count", "sum", "average", "min", "max"].map((item) => <option key={item} value={item}>{human(item)}</option>)}</select></label>
      {selectColumn("Measure column", measure.column, columns, (column) => {
        const next = measures.map((item, position) => position === index ? { name: item.name, operation: item.operation, ...(column ? { column } : {}) } : item);
        update("measures", next);
      })}
      <button className="button secondary" disabled={measures.length === 1} onClick={() => update("measures", measures.filter((_, i) => i !== index))}>Remove measure {index + 1}</button>
    </div>)}
    <button className="button secondary" disabled={measures.length >= 20} onClick={() => update("measures", [...measures, { name: "", operation: "count" }])}>Add measure</button>
    <p className="hint">Leave the measure column empty to count records. Numeric summaries accept numbers and plain numeric text. Convert formatted currency or percentages first.</p>
  </div>;
}

function Conditions({ value, columns, change, depth = 0 }: { value: Group; columns: ColumnProfile[]; change: (value: Group) => void; depth?: number }) {
  const replace = (index: number, item: Rule | Group) => change({ ...value, conditions: value.conditions.map((child, pos) => pos === index ? item : child) });
  return <fieldset className="studio-condition"><legend>{depth ? "Nested conditions" : "Conditions"}</legend>
    <label className="field">Match<select value={value.mode} onChange={(event) => change({ ...value, mode: event.target.value as Group["mode"] })}><option value="all">All conditions (AND)</option><option value="any">Any condition (OR)</option></select></label>
    {value.conditions.map((item, index) => <div className="studio-condition-row" key={index}>
      {"conditions" in item ? <Conditions value={item} columns={columns} depth={depth + 1} change={(child) => replace(index, child)} /> : <div className="inline-actions">
        {selectColumn("Column", item.column, columns.map(({ name }) => name), (column) => replace(index, newRule(column, comparisonType(columns.find(({ name }) => name === column)))))}
        <label className="field">Comparison<select value={item.comparison} onChange={(event) => replace(index, { ...item, comparison: event.target.value })}>{Object.entries(operators).filter(([id]) => ["eq", "ne", "blank"].includes(id) || (item.type === "text" ? id === "contains" : item.type !== "boolean" && id !== "contains")).map(([id, label]) => <option key={id} value={id}>{label}</option>)}</select></label>
        {item.comparison !== "blank" && <><label className="field">Compare as<select value={item.type} onChange={(event) => replace(index, newRule(item.column, event.target.value))}>{types.map((type) => <option key={type} value={type}>{human(type)}</option>)}</select></label>
          {item.type === "boolean" ? <label className="field">Value<select value={String(item.value)} onChange={(event) => replace(index, { ...item, value: event.target.value })}><option value="true">True</option><option value="false">False</option></select></label> : <ValueField rule={item} column={columns.find(({ name }) => name === item.column)} change={(value) => replace(index, { ...item, value })} />}</>}
      </div>}
      <button className="button secondary" disabled={value.conditions.length === 1} onClick={() => change({ ...value, conditions: value.conditions.filter((_, pos) => pos !== index) })}>Remove condition {index + 1}</button>
    </div>)}
    <div className="inline-actions"><button className="button secondary" disabled={value.conditions.length >= 12} onClick={() => change({ ...value, conditions: [...value.conditions, newRule(columns[0]?.name ?? "", comparisonType(columns[0]))] })}>Add condition</button>
      {depth < 3 && <button className="button secondary" disabled={value.conditions.length >= 12} onClick={() => change({ ...value, conditions: [...value.conditions, { mode: "any", conditions: [newRule(columns[0]?.name ?? "", comparisonType(columns[0]))] }] })}>Add condition group</button>}</div>
  </fieldset>;
}

function ValueField({ rule, column, change }: { rule: Rule; column?: ColumnProfile; change: (value: string) => void }) {
  const id = useId();
  return <label className="field">Value<input list={id} value={String(rule.value ?? "")} onChange={(event) => change(event.target.value)} />
    <datalist id={id}>{column?.suggestions?.map((value) => <option key={JSON.stringify(value)} value={String(value)} />)}</datalist>
    {column?.suggestions_incomplete && <small>Sample suggestions. You can enter another value.</small>}
  </label>;
}

function PreviewTable({ title, columns, rows, count, countLabel = "records" }: { title: string; columns: string[]; rows: Json[][]; count: number; countLabel?: string }) {
  return <section><h3>{title}</h3><p className="hint">Showing {rows.length} of {count} {countLabel}.</p>
    <div className="table-scroll" tabIndex={0} aria-label={title}><table className="product-table"><thead><tr>{columns.map((column, index) => <th scope="col" key={index}>{column}</th>)}</tr></thead><tbody>{rows.map((row, index) => <tr key={index}>{row.map((cell, position) => <td key={position}>{cell === null ? "—" : String(cell)}</td>)}</tr>)}</tbody></table></div>
  </section>;
}
