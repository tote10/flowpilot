"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowDown, ArrowUp, Eye, Play, Plus, Save, Trash2 } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { request, workflowApi, type Json, type WorkflowDraft, type Workspace } from "../workflows/api";
import { productApi } from "./api";
import { fileType, UploadArea } from "./files";
import { ButtonLink, Failure, Heading, human } from "./ui";

type Stage = { id: number; enabled: boolean; values: Record<string, Json> };
type Rule = { column: string; comparison: string; type: string; value: Json };
type Group = { mode: "all" | "any"; conditions: (Group | Rule)[] };
type Preview = {
  sheets: string[];
  window_limited: boolean;
  input_columns: string[];
  columns: { name: string; type: string }[];
  input_rows: Json[][];
  output_rows: Json[][];
  input_count: number;
  output_count: number;
};
const formats = ["csv", "xlsx", "json"] as const;
type Format = typeof formats[number];
type Combine = { mode: "append" | "inner" | "left"; left_key: string | null; right_key: string | null };
type OtherSource = { format: Format; sheet: string; combine: Combine; offset: number };
const operations: Record<string, string> = {
  filter: "Filter records", select: "Select and reorder columns", deduplicate: "Remove duplicates",
  require: "Require values", rename: "Rename a column", fill: "Fill missing values",
  replace: "Find and replace", normalize: "Normalize text", convert: "Convert a column",
  group: "Group and summarize", calculate: "Calculate a column", combine: "Combine columns", split: "Split a column", sort: "Sort records",
};
const types = ["text", "integer", "number", "boolean", "date"];
const operators: Record<string, string> = { eq: "Equals", ne: "Does not equal", gt: "Greater than", ge: "At least", lt: "Less than", le: "At most", contains: "Contains text", blank: "Is blank" };

export function studioWorkflow(name: string, format: Format, sheet: string, limit: number, stages: Stage[], output: Format, filename: string, header = true, offset = 0, other?: OtherSource): WorkflowDraft {
  const source = format === "xlsx" ? "excel" : format;
  const writer = output === "xlsx" ? "excel" : output;
  const draft: WorkflowDraft = {
    name, schedule_seconds: null,
    definition: {
      nodes: [
        { id: "start", type: "trigger", label: "Input file", position: { x: 40, y: 90 }, config: {} },
        { id: "source", type: "integration", label: "Read dataset", position: { x: 300, y: 90 }, config: { connector: `${source}.read`, params: { file_id: "{{input.file_id}}", header: format === "json" || header, limit, offset, ...(format === "xlsx" && sheet ? { sheet } : {}) } } },
        { id: "pipeline", type: "integration", label: "Apply processing steps", position: { x: other ? 820 : 560, y: 90 }, config: { connector: "table.pipeline", params: { rows: other ? "{{combined.rows}}" : "{{source.rows}}", header: format === "json" || header, operations: stages.filter((step) => step.enabled).map((step) => step.values) } } },
        { id: "export", type: "integration", label: "Save processed file", position: { x: other ? 1080 : 820, y: 90 }, config: { connector: `${writer}.write`, params: { rows: "{{pipeline.rows}}", filename } } },
      ],
      edges: [
        { source: "start", target: "source", branch: null },
        { source: other ? "combined" : "source", target: "pipeline", branch: null },
        { source: "pipeline", target: "export", branch: null },
      ],
    },
  };
  if (other) {
    draft.definition.nodes.push(
      { id: "second", type: "integration", label: "Read second dataset", position: { x: 300, y: 225 }, config: { connector: `${other.format === "xlsx" ? "excel" : other.format}.read`, params: { file_id: "{{input.second_file_id}}", header: true, limit, offset: other.offset, ...(other.sheet ? { sheet: other.sheet } : {}) } } },
      { id: "combined", type: "integration", label: "Combine datasets", position: { x: 560, y: 110 }, config: { connector: "table.combine", params: { rows: "{{source.rows}}", right: "{{second.rows}}", ...other.combine } } },
    );
    draft.definition.edges.push({ source: "start", target: "second", branch: null }, { source: "source", target: "combined", branch: null }, { source: "second", target: "combined", branch: null });
  }
  return draft;
}

export function Studio({ workspace }: { workspace: Workspace }) {
  const router = useRouter();
  const client = useQueryClient();
  const [selected, setSelected] = useState("");
  const [sheet, setSheet] = useState("");
  const [other, setOther] = useState("");
  const [otherSheet, setOtherSheet] = useState("");
  const [otherPreview, setOtherPreview] = useState<Preview>();
  const [combine, setCombine] = useState<Combine>({ mode: "append", left_key: null, right_key: null });
  const [limit, setLimit] = useState(100);
  const [offset, setOffset] = useState(0);
  const [otherOffset, setOtherOffset] = useState(0);
  const [header, setHeader] = useState(true);
  const [output, setOutput] = useState<Format>("csv");
  const [name, setName] = useState("Process a dataset");
  const [basename, setBasename] = useState("processed-data");
  const [stages, setStages] = useState<Stage[]>([]);
  const [sequence, setSequence] = useState(1);
  const [saved, setSaved] = useState<{ id: string; serialized: string }>();
  const [preview, setPreview] = useState<Preview>();
  const [inspected, setInspected] = useState<Preview>();
  const api = productApi(workspace.id);
  const files = useQuery({ queryKey: ["files", workspace.id], queryFn: api.files });
  const inputFile = files.data?.find((file) => file.id === selected);
  const format = fileType(inputFile?.filename ?? "") as Format;
  const otherFile = files.data?.find((file) => file.id === other);
  const editor = workspace.role !== "viewer";
  const inspect = useMutation({
    mutationFn: (apply: boolean) => request<Preview>(`/files/${encodeURIComponent(selected)}/preview`, "POST", {
      sheet: sheet || null, limit, header, offset, ...(apply && other ? { other_file_id: other, other_sheet: otherSheet || null, other_offset: otherOffset, combine } : {}), operations: apply ? stages.filter((step) => step.enabled).map((step) => step.values) : [],
    }, { "X-Workspace-Id": workspace.id }),
    onSuccess: (result, apply) => {
      if (apply) setPreview(result);
      else { setInspected(result); setPreview(undefined); }
    },
  });
  const inspectOther = useMutation({
    mutationFn: () => request<Preview>(`/files/${encodeURIComponent(other)}/preview`, "POST", { sheet: otherSheet || null, limit, offset: otherOffset }, { "X-Workspace-Id": workspace.id }),
    onSuccess: setOtherPreview,
  });
  const save = useMutation({
    mutationFn: async (run: boolean) => {
      const workflows = workflowApi(workspace.id);
      const definition = studioWorkflow(name.trim(), format, sheet, limit, stages, output, `${basename.trim()}.${output}`, header, offset, otherFile ? { format: fileType(otherFile.filename) as Format, sheet: otherSheet, combine, offset: otherOffset } : undefined);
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
  const busy = inspect.isPending || inspectOther.isPending || save.isPending;
  const limitValid = Number.isInteger(limit) && limit >= 1 && limit <= 999 && Number.isInteger(offset) && offset >= 0 && offset <= 100000;
  const otherOffsetValid = Number.isInteger(otherOffset) && otherOffset >= 0 && otherOffset <= 100000;
  function choose(id: string) {
    setSelected(id); setSheet(""); setInspected(undefined); setPreview(undefined); inspect.reset();
  }
  function changeStages(update: Stage[]) {
    setStages(update); setPreview(undefined);
  }
  function move(index: number, step: number) {
    const next = [...stages];
    [next[index], next[index + step]] = [next[index + step], next[index]];
    changeStages(next);
  }
  const mergeReady = !other || Boolean((header || format === "json") && otherOffsetValid && otherPreview && (combine.mode === "append" || combine.left_key && combine.right_key));
  const canSave = Boolean(editor && inspected && preview && name.trim() && basename.trim() && !/[\\/]/.test(basename) && limitValid && !busy);
  return <div className="product-page">
    <Heading title="Data studio" description="Inspect a dataset, combine processing steps, and save the sequence for future files." />
    <section className="product-panel setup-form">
      <h2>Input dataset</h2>
      <label className="field">Workspace file<select disabled={busy} value={selected} onChange={(event) => choose(event.target.value)}>
        <option value="">Choose a CSV, Excel or JSON file</option>
        {files.data?.filter((file) => formats.includes(fileType(file.filename) as Format)).map((file) => <option key={file.id} value={file.id}>{file.filename}</option>)}
      </select></label>
      {editor && !selected && <UploadArea workspace={workspace.id} accept=".csv,.xlsx,.json" onUpload={(file) => choose(file.id)} />}
      <div className="inline-actions">
        <label className="field">Skip input records<input disabled={busy} type="number" min={0} max={100000} value={offset} onChange={(event) => { setOffset(Number(event.target.value)); setPreview(undefined); }} /></label>
        {format === "xlsx" && !!inspected?.sheets.length && <label className="field">Worksheet<select disabled={busy} value={sheet} onChange={(event) => { setSheet(event.target.value); setPreview(undefined); }}><option value="">First worksheet</option>{inspected.sheets.map((value) => <option key={value}>{value}</option>)}</select></label>}
        <label className="field">Records to process<input disabled={busy} type="number" min={1} max={999} value={limit || ""} onChange={(event) => { setLimit(Number(event.target.value)); setPreview(undefined); }} /></label>
        <button className="button secondary" disabled={!selected || !limitValid || busy} onClick={() => inspect.mutate(false)}><Eye size={16} /> {inspect.isPending && !inspect.variables ? "Inspecting…" : "Inspect input"}</button>
      </div>
      {format !== "json" && <label className="check-field"><input type="checkbox" disabled={busy} checked={header} onChange={(event) => { setHeader(event.target.checked); setPreview(undefined); }} /> First row contains column headings</label>}
      <p className="hint">Inspect the input again after changing worksheet or header settings. JSON uses an array of flat records. Previews show up to ten records.</p>
      <Failure error={files.error || (!inspect.variables ? inspect.error : null)} />
      {inspected?.window_limited && <p className="notice info">More records follow this window. Increase the limit or change how many records to skip.</p>}
      {inspected && <PreviewTable title="Input preview" columns={inspected.input_columns} rows={inspected.input_rows} count={inspected.input_count} />}
    </section>
    {inspected && <>
      <section className="product-panel setup-form"><h2>Combine datasets (optional)</h2>
        <label className="field">Second workspace file<select disabled={busy || !(header || format === "json")} value={other} onChange={(event) => { setOther(event.target.value); setOtherSheet(""); setOtherPreview(undefined); setPreview(undefined); }}><option value="">Use one dataset</option>{files.data?.filter((file) => formats.includes(fileType(file.filename) as Format)).map((file) => <option key={file.id} value={file.id}>{file.filename}</option>)}</select></label>
        {other && <><div className="inline-actions">
          <label className="field">Skip records in second file<input disabled={busy} type="number" min={0} max={100000} value={otherOffset} onChange={(event) => { setOtherOffset(Number(event.target.value)); setPreview(undefined); }} /></label>
          {!!otherPreview?.sheets.length && <label className="field">Second worksheet<select value={otherSheet} onChange={(event) => { setOtherSheet(event.target.value); setPreview(undefined); }}><option value="">First worksheet</option>{otherPreview.sheets.map((name) => <option key={name}>{name}</option>)}</select></label>}
          <button className="button secondary" disabled={busy || !otherOffsetValid || !limitValid} onClick={() => inspectOther.mutate()}>Inspect second file</button>
          <label className="field">Join mode<select value={combine.mode} onChange={(event) => { setCombine({ ...combine, mode: event.target.value as Combine["mode"] }); setPreview(undefined); }}><option value="append">Append matching columns</option><option value="inner">Keep matching records</option><option value="left">Keep all first-file records</option></select></label>
          {combine.mode !== "append" && <>{selectColumn("First file key", combine.left_key, inspected.input_columns, (value) => { setCombine({ ...combine, left_key: value || null }); setPreview(undefined); })}{selectColumn("Second file key", combine.right_key, otherPreview?.input_columns ?? [], (value) => { setCombine({ ...combine, right_key: value || null }); setPreview(undefined); })}</>}
        </div><p className="hint">Both files need column headings. Append uses matching column names and order. Join uses exact values and matching types.</p></>}
        <Failure error={inspectOther.error} />
      </section>
      <section className="product-panel setup-form"><h2>Processing steps</h2>
        {!stages.length && <p>Start with a filter, a column change, or another processing step.</p>}
        {stages.map((stage, index) => {
          const available = [...new Set([...inspected.input_columns, ...(other && combine.mode !== "append" ? (otherPreview?.input_columns ?? []).filter((name) => name !== combine.right_key).map((name) => inspected.input_columns.includes(name) ? `${name} (right)` : name) : []), ...stages.slice(0, index).filter((item) => item.enabled).flatMap(({ values }) => [
            ...(typeof values.name === "string" && values.name.trim() ? [values.name] : []),
            ...(Array.isArray(values.names) ? values.names.filter((value): value is string => typeof value === "string" && Boolean(value.trim())) : []),
            ...(Array.isArray(values.measures) ? values.measures.flatMap((value) => value && typeof value === "object" && !Array.isArray(value) && typeof value.name === "string" && value.name.trim() ? [value.name] : []) : []),
          ])])];
          return <fieldset className="studio-step" key={stage.id} disabled={busy}><legend>Step {index + 1}</legend>
            <div className="inline-actions">
              <label className="field">Operation<select value={String(stage.values.operation)} onChange={(event) => changeStages(stages.map((item) => item.id === stage.id ? { ...item, values: initialStage(event.target.value, available[0]) } : item))}>{Object.entries(operations).map(([id, label]) => <option key={id} value={id}>{label}</option>)}</select></label>
              <label className="check-field"><input type="checkbox" checked={stage.enabled} onChange={(event) => changeStages(stages.map((item) => item.id === stage.id ? { ...item, enabled: event.target.checked } : item))} /> Enabled</label>
              <button className="button secondary" aria-label={`Move step ${index + 1} up`} disabled={!index} onClick={() => move(index, -1)}><ArrowUp size={15} /></button><button className="button secondary" aria-label={`Move step ${index + 1} down`} disabled={index === stages.length - 1} onClick={() => move(index, 1)}><ArrowDown size={15} /></button>
              <button className="button danger" aria-label={`Remove step ${index + 1}`} onClick={() => changeStages(stages.filter((item) => item.id !== stage.id))}><Trash2 size={15} /></button>
            </div>
            {stage.enabled && <StageFields values={stage.values} columns={available} onChange={(values) => changeStages(stages.map((item) => item.id === stage.id ? { ...item, values } : item))} />}
          </fieldset>;
        })}
        <div className="inline-actions"><button className="button secondary" disabled={busy || stages.length >= 24} onClick={() => { changeStages([...stages, { id: sequence, enabled: true, values: initialStage("filter", inspected.input_columns[0]) }]); setSequence(sequence + 1); }}><Plus size={16} /> Add step</button>
          <button className="button primary" disabled={busy || !selected || !limitValid || !mergeReady} onClick={() => inspect.mutate(true)}><Eye size={16} /> {inspect.isPending && inspect.variables ? "Processing…" : "Preview result"}</button></div>
        <Failure error={inspect.variables ? inspect.error : null} />
      </section>
      {preview && <section className="product-panel setup-form">
        <PreviewTable title="Processed preview" columns={preview.columns.map(({ name, type }) => `${name} · ${type}`)} rows={preview.output_rows} count={preview.output_count} />
        <p role="status">Processed {preview.input_count} input {preview.input_count === 1 ? "record" : "records"} and produced {preview.output_count} {preview.output_count === 1 ? "record" : "records"}.</p>
        {preview.window_limited && <p className="notice info">The export uses this selected window. Additional source records follow it.</p>}
        {editor && <><div className="inline-actions">
          <label className="field">Export format<select value={output} onChange={(event) => setOutput(event.target.value as Format)}>{formats.map((value) => <option key={value} value={value}>{value.toUpperCase()}</option>)}</select></label>
          <label className="field">Output filename<input maxLength={110} value={basename} onChange={(event) => setBasename(event.target.value)} /></label>
          <label className="field">Reusable workflow name<input maxLength={120} value={name} onChange={(event) => setName(event.target.value)} /></label>
        </div>
        <div className="inline-actions"><button className="button secondary" disabled={!canSave} onClick={() => save.mutate(false)}><Save size={16} /> Save workflow</button><button className="button primary" disabled={!canSave} onClick={() => save.mutate(true)}><Play size={16} /> {save.isPending ? "Saving…" : "Run and export"}</button>{saved && <ButtonLink href={`/workflows/${saved.id}`}>Open saved workflow</ButtonLink>}</div>
        <p className="hint">The saved workflow expects a compatible workspace file in its file_id input.</p><Failure error={save.error} /></>}
      </section>}
    </>}
  </div>;
}

function initialStage(operation: string, column: string): Record<string, Json> {
  if (operation === "group") return { operation, group_by: [], measures: [{ name: "Record count", operation: "count" }] };
  if (operation === "filter") return { operation, condition: { mode: "all", conditions: [newRule(column)] } };
  if (["select", "deduplicate", "require"].includes(operation)) return { operation, columns: [column] };
  if (operation === "rename") return { operation, column, name: "Renamed column" };
  if (["calculate", "combine"].includes(operation)) return { operation, left: column, right: column, name: "New column" };
  if (operation === "split") return { operation, column, names: ["First part", "Remaining text"], separator: "," };
  return { operation, column };
}
function newRule(column: string): Rule { return { column, comparison: "eq", type: "text", value: "" }; }

function selectColumn(label: string, value: Json | undefined, columns: string[], change: (value: string) => void) {
  return <label className="field">{label}<select value={String(value ?? "")} onChange={(event) => change(event.target.value)}><option value="">Select a column</option>{columns.map((column) => <option key={column}>{column}</option>)}</select></label>;
}

function StageFields({ values, columns, onChange }: { values: Record<string, Json>; columns: string[]; onChange: (value: Record<string, Json>) => void }) {
  const kind = String(values.operation);
  const update = (key: string, value: Json) => onChange({ ...values, [key]: value });
  const text = (label: string, key: string, fallback = "") => <label className="field">{label}<input value={String(values[key] ?? fallback)} onChange={(event) => update(key, event.target.value)} /></label>;
  const options = (label: string, key: string, choices: string[]) => <label className="field">{label}<select value={String(values[key] ?? choices[0])} onChange={(event) => update(key, event.target.value)}>{choices.map((item) => <option key={item} value={item}>{human(item)}</option>)}</select></label>;
  if (kind === "group") return <GroupFields values={values} columns={columns} update={update} />;
  if (kind === "filter") return <Conditions value={values.condition as Group} columns={columns} change={(value) => update("condition", value)} />;
  if (["select", "deduplicate", "require"].includes(kind)) {
    const chosen = (values.columns as string[] | undefined) ?? [];
    return <div className="inline-actions">
      {chosen.map((column, index) => <div key={index} className="inline-actions">{selectColumn(`Column ${index + 1}`, column, columns, (value) => update("columns", chosen.map((item, i) => i === index ? value : item)))}
        <button className="button secondary" disabled={chosen.length < 2} onClick={() => update("columns", chosen.filter((_, i) => index !== i))}>Remove column {index + 1}</button></div>)}
      <button className="button secondary" disabled={chosen.length >= columns.length} onClick={() => update("columns", [...chosen, columns.find((item) => !chosen.includes(item)) ?? ""])}>Add column</button>
    </div>;
  }
  if (["calculate", "combine"].includes(kind)) return <div className="inline-actions">
    {selectColumn("Left column", values.left, columns, (value) => update("left", value))}
    {selectColumn("Right column", values.right, columns, (value) => update("right", value))}
    {text("New column name", "name")}
    {kind === "calculate" ? options("Arithmetic", "operator", ["add", "subtract", "multiply", "divide"]) : text("Separator", "separator", " ")}
  </div>;
  return <div className="inline-actions">
    {selectColumn("Column", values.column, columns, (value) => update("column", value))}
    {kind === "rename" && text("New column name", "name")}
    {kind === "fill" && text("Fill with", "value")}
    {kind === "replace" && <>{text("Find", "value")}{text("Replace with", "replacement")}</>}
    {kind === "normalize" && options("Text operation", "normalization", ["trim", "lower", "upper", "collapse"])}
    {kind === "convert" && options("Convert to", "type", types)}
    {kind === "split" && <>{text("Separator", "separator", ",")}
      <label className="field">New headings (separated by a vertical bar)<input value={(values.names as string[]).join("|")} onChange={(event) => update("names", event.target.value.split("|"))} /></label></>}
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
    <p className="hint">Leave the measure column empty to count records. Convert text values before numeric summaries.</p>
  </div>;
}

function Conditions({ value, columns, change, depth = 0 }: { value: Group; columns: string[]; change: (value: Group) => void; depth?: number }) {
  const replace = (index: number, item: Rule | Group) => change({ ...value, conditions: value.conditions.map((child, pos) => pos === index ? item : child) });
  return <fieldset className="studio-condition"><legend>{depth ? "Nested conditions" : "Conditions"}</legend>
    <label className="field">Match<select value={value.mode} onChange={(event) => change({ ...value, mode: event.target.value as Group["mode"] })}><option value="all">All conditions</option><option value="any">Any condition</option></select></label>
    {value.conditions.map((item, index) => <div className="studio-condition-row" key={index}>
      {"conditions" in item ? <Conditions value={item} columns={columns} depth={depth + 1} change={(child) => replace(index, child)} /> : <div className="inline-actions">
        {selectColumn("Column", item.column, columns, (column) => replace(index, { ...item, column }))}
        <label className="field">Comparison<select value={item.comparison} onChange={(event) => replace(index, { ...item, comparison: event.target.value })}>{Object.entries(operators).map(([id, label]) => <option key={id} value={id}>{label}</option>)}</select></label>
        {item.comparison !== "blank" && <><label className="field">Compare as<select value={item.type} onChange={(event) => replace(index, { ...item, type: event.target.value, value: event.target.value === "boolean" ? "true" : "" })}>{types.map((type) => <option key={type} value={type}>{human(type)}</option>)}</select></label>
          {item.type === "boolean" ? <label className="field">Value<select value={String(item.value)} onChange={(event) => replace(index, { ...item, value: event.target.value })}><option value="true">True</option><option value="false">False</option></select></label> : <label className="field">Value<input type={item.type === "date" ? "date" : ["integer", "number"].includes(item.type) ? "number" : "text"} step={item.type === "number" ? "any" : undefined} value={String(item.value ?? "")} onChange={(event) => replace(index, { ...item, value: event.target.value })} /></label>}</>}
      </div>}
      <button className="button secondary" disabled={value.conditions.length === 1} onClick={() => change({ ...value, conditions: value.conditions.filter((_, pos) => pos !== index) })}>Remove condition {index + 1}</button>
    </div>)}
    <div className="inline-actions"><button className="button secondary" disabled={value.conditions.length >= 12} onClick={() => change({ ...value, conditions: [...value.conditions, newRule(columns[0])] })}>Add condition</button>
      {depth < 3 && <button className="button secondary" disabled={value.conditions.length >= 12} onClick={() => change({ ...value, conditions: [...value.conditions, { mode: "any", conditions: [newRule(columns[0])] }] })}>Add condition group</button>}</div>
  </fieldset>;
}

function PreviewTable({ title, columns, rows, count }: { title: string; columns: string[]; rows: Json[][]; count: number }) {
  return <section><h3>{title}</h3><p className="hint">Showing {rows.length} of {count} records in this processing window.</p>
    <div className="table-scroll" tabIndex={0} aria-label={title}><table className="product-table"><thead><tr>{columns.map((column, index) => <th scope="col" key={index}>{column}</th>)}</tr></thead><tbody>{rows.map((row, index) => <tr key={index}>{row.map((cell, position) => <td key={position}>{cell === null ? "—" : String(cell)}</td>)}</tr>)}</tbody></table></div>
  </section>;
}
