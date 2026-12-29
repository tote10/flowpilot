"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, ArrowRight, BookOpen, Check, Database, Download as DownloadIcon, FileSpreadsheet, FileText, LayoutTemplate, Mail, Play, ScanText, Search, Workflow } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { workflowApi, type Json, type Workspace } from "../workflows/api";
import { canManageWorkspace } from "../workflows/workspace-admin";
import { catalogApi, productApi, type FileProfile, type Template, type TemplateDetail } from "./api";
import { fileType, UploadArea } from "./files";
import { ButtonLink, Download, Failure, Heading, human, Load, State } from "./ui";

const categoryIcons = { automation: Workflow, data: FileSpreadsheet, documents: FileText, communications: Mail, reporting: Database };
const chosenIcons = { "process-scanned-invoice": ScanText, "extract-email": Mail };
const names: Record<string, string> = { "clean-csv": "Clean a customer CSV", "clean-excel": "Clean and merge Excel files", "process-invoice": "Extract invoice details", "process-scanned-invoice": "Read a scanned invoice", "extract-document": "Extract PDF text", "extract-email": "Extract email attachments", "api-monitor": "Monitor an API endpoint" };
const descriptions: Record<string, string> = {
  "clean-csv": "Keep active customers, remove duplicate email addresses, and export a clean CSV.",
  "clean-excel": "Combine two spreadsheets, keep active orders, and remove duplicates by order ID.",
  "extract-document": "Turn selectable text in a PDF into structured workflow output.",
  "process-invoice": "Extract the invoice reference, total and currency from a text PDF.",
  "process-scanned-invoice": "Recognize text in a scanned PDF and extract the invoice reference and total.",
  "extract-email": "Extract the text and supported attachments from an email file.",
  "daily-business-report": "Read order data, build an Excel report, and send it using your approved mail relay.",
  "database-to-spreadsheet": "Read database rows and append them to a Google Sheets spreadsheet.",
  "customer-sync": "Send updated customer details to an approved CRM endpoint.",
  "email-notification": "Send a message through your workspace’s configured SMTP relay.",
  "api-monitor": "Check an endpoint and notify your team when it returns an unhealthy status.",
  "invoice-register": "Build an Excel register from a list of invoice records.",
  "invoice-summary": "Extract a labeled invoice total and save a one-page PDF summary.",
  "order-priority": "Route an order through a priority check and read the resulting decision.",
};
const limitations: Record<string, string> = {
  "clean-csv": "CSV runs use file-backed processing. The installation sets column, scratch-storage, record-size and export-size limits; the default upload limit is 10 MiB.",
  "clean-excel": "Use matching headers in both files, including an order_id column. Large tables must be processed in bounded windows in the editor.",
  "process-invoice": "Use a PDF with selectable text and a labeled invoice number and total. Review the extracted amount against the source.",
  "process-scanned-invoice": "The local OCR service must be enabled. Verify scanned financial fields against the source before using them.",
  "invoice-summary": "Use a PDF with selectable text and a labeled invoice number and total. Review the summary against the source before sharing it.",
  "extract-document": "This template reads selectable PDF text. Try Read scanned PDF text for images of a page.",
};
const templateName = (template: Template) => names[template.id] ?? template.name;
const templateIcon = (template: Template) => chosenIcons[template.id as keyof typeof chosenIcons] ?? categoryIcons[template.category as keyof typeof categoryIcons] ?? LayoutTemplate;

export function Templates({ workspace, id }: { workspace: Workspace; id?: string }) {
  const catalog = useQuery({ queryKey: ["templates"], queryFn: catalogApi.templates, staleTime: 300_000, enabled: !id });
  const detail = useQuery({ queryKey: ["template", id], queryFn: () => catalogApi.template(id!), enabled: !!id && !["generate-pdf", "scan-pdf", "document-tools", "configure-email"].includes(id), staleTime: 300_000 });
  const [search, setSearch] = useState("");
  const [category, setCategory] = useState("");
  if (id) return <div className="product-page"><ButtonLink kind="quiet" href="/templates"><ArrowLeft size={15} /> All templates</ButtonLink>
    {id === "generate-pdf" ? <GeneratePdf workspace={workspace} /> : id === "scan-pdf" ? <ScanPdf workspace={workspace} /> : id === "document-tools" ? <DocumentTools workspace={workspace} /> : id === "configure-email" ? <ConfigureEmail workspace={workspace} /> : <>
      <Failure error={detail.error} retry={() => void detail.refetch()} />{detail.isPending && <Load>Loading template…</Load>}
      {detail.data && (detail.data.id === "clean-csv" ? <CleanCsvSetup key={detail.data.id} template={detail.data} workspace={workspace} /> : <TemplateSetup key={detail.data.id} template={detail.data} workspace={workspace} />)}
    </>}
  </div>;
  const choices = [...new Set(catalog.data?.map((item) => item.category) ?? [])];
  const tasks = [
    { id: "generate-pdf", name: "Generate a PDF", description: "Create a titled PDF document from text and download the finished file.", icon: FileText },
    { id: "scan-pdf", name: "Read scanned PDF text", description: "Recognize text on a scanned page using the optional local OCR service.", icon: ScanText },
  ].filter((item) => (!category || category === "documents") && `${item.name} ${item.description}`.toLowerCase().includes(search.trim().toLowerCase()));
  const visible = (catalog.data ?? []).filter((item) => (!category || item.category === category) && `${templateName(item)} ${descriptions[item.id] ?? ""} ${item.category}`.toLowerCase().includes(search.trim().toLowerCase()));
  return <div className="product-page">
    <Heading title="Template library" description="Start with a ready-to-run business process. Bring your own files or try the included samples." actions={<><ButtonLink href="/templates/document-tools">Document tools</ButtonLink><ButtonLink href="/templates/configure-email">Email setup</ButtonLink></>} />
    <div className="table-tools template-tools"><label className="search-field"><Search size={17} /><input aria-label="Search templates" placeholder="Search templates…" value={search} onChange={(event) => setSearch(event.target.value)} /></label><select aria-label="Template category" value={category} onChange={(event) => setCategory(event.target.value)}><option value="">All categories</option>{choices.map((item) => <option key={item} value={item}>{human(item)}</option>)}</select></div>
    <Failure error={catalog.error} retry={() => void catalog.refetch()} />{catalog.isPending && <Load>Loading templates…</Load>}
    <div className="template-grid">
      {visible.map((item) => { const Icon = templateIcon(item); return <Link prefetch={false} className="template-card" href={`/templates/${item.id}`} key={item.id}><div className="template-preview"><span className="tile-icon tone-purple"><Icon size={23} /></span><span className="template-line" /><span className="tile-icon tone-green"><Check size={19} /></span></div><div className="template-body"><small>{human(item.category)}</small><h2>{templateName(item)}</h2><p>{descriptions[item.id] ?? item.expected}</p><div className="template-bottom"><span>{item.files.length ? `${item.files.length} ${item.files.length === 1 ? "input file" : "input files"}` : item.credentials.length ? "Connection required" : "Ready to configure"}</span><ArrowRight size={17} /></div></div></Link>; })}
      {catalog.isSuccess && tasks.map(({ id, name, description, icon: Icon }) => <Link prefetch={false} key={id} className="template-card" href={`/templates/${id}`}><div className="template-preview"><span className="tile-icon tone-purple"><Icon size={23} /></span><span className="template-line" /><span className="tile-icon tone-green"><Check size={19} /></span></div><div className="template-body"><small>Documents</small><h2>{name}</h2><p>{description}</p><div className="template-bottom"><span>{id === "scan-pdf" ? "Optional local OCR" : "Ready to configure"}</span><ArrowRight size={17} /></div></div></Link>)}
    </div>
    {catalog.data && !visible.length && !tasks.length && <State icon={<Search size={23} />} title="No matching templates" description="Try a broader search or a different category." />}
  </div>;
}

function useStart(workspace: Workspace) {
  const router = useRouter();
  const client = useQueryClient();
  const [saved, setSaved] = useState<{ id: string; content: string } | null>(null);
  return useMutation({ mutationFn: async ({ workflow, input }: { workflow: TemplateDetail["workflow"]; input: Json }) => {
    const api = workflowApi(workspace.id);
    const content = JSON.stringify(workflow);
    const id = saved?.content === content ? saved.id : (await api.save(undefined, workflow)).id;
    setSaved({ id, content });
    const execution = await api.run(id, input);
    return execution.id;
  }, onSuccess: (id) => {
    void client.invalidateQueries({ queryKey: ["stats", workspace.id] });
    void client.invalidateQueries({ queryKey: ["workflow-list", workspace.id] });
    router.push(`/executions/${id}`);
  } });
}

type CleanCsvSettings = {
  key: string;
  trimText: boolean;
  deduplicate: boolean;
  keep: "first" | "last";
  requireKey: boolean;
  filter: boolean;
  statusColumn: string;
  statusValue: string;
  outputColumns: string[];
};

function defaultCleanSettings(profile: FileProfile): CleanCsvSettings {
  const names = profile.columns.map((column) => column.name);
  const find = (wanted: string) => names.find((name) => name.toLowerCase() === wanted);
  const key = find("email") ?? names[0] ?? "";
  const name = find("name") ?? names.find((column) => column !== key) ?? "";
  const status = find("status") ?? "";
  const active = profile.columns.find((column) => column.name === status)?.suggestions?.find((value) => typeof value === "string" && value.toLowerCase() === "active");
  return {
    key,
    trimText: true,
    deduplicate: true,
    keep: "first",
    requireKey: true,
    filter: !!status,
    statusColumn: status,
    statusValue: typeof active === "string" ? active : "active",
    outputColumns: [key, name].filter((column, index, columns) => !!column && columns.indexOf(column) === index),
  };
}

function cleanCsvWorkflow(template: TemplateDetail, settings: CleanCsvSettings): TemplateDetail["workflow"] {
  const operations: Json[] = [];
  if (settings.filter) operations.push({ operation: "filter", condition: { mode: "all", conditions: [{ column: settings.statusColumn, comparison: "eq", type: "text", value: settings.statusValue }] } });
  if (settings.requireKey) operations.push({ operation: "require", columns: [settings.key] });
  if (settings.deduplicate) operations.push({ operation: "deduplicate", columns: [settings.key], keep: settings.keep });
  operations.push({ operation: "select", columns: settings.outputColumns });
  return {
    name: template.workflow.name,
    schedule_seconds: null,
    cron: null,
    timezone: null,
    timeout_seconds: 180,
    definition: {
      nodes: [
        { id: "start", type: "trigger", label: "Input CSV", position: { x: 40, y: 100 }, config: {} },
        { id: "clean", type: "integration", label: "Clean customer CSV", position: { x: 330, y: 100 }, config: {
          connector: "studio.export",
          params: {
            source: { file_id: "{{input.file_id}}", format: "csv", header: true },
            operations,
            trim_text: settings.trimText,
            output: "csv",
            filename: "clean-customers.csv",
          },
        } },
      ],
      edges: [{ source: "start", target: "clean", branch: null }],
    },
  };
}

function CleanCsvSetup({ workspace, template }: { workspace: Workspace; template: TemplateDetail }) {
  const api = productApi(workspace.id);
  const client = useQueryClient();
  const allowed = workspace.role !== "viewer";
  const [fileId, setFileId] = useState("");
  const [sampleLoading, setSampleLoading] = useState(false);
  const [readyError, setReadyError] = useState("");
  const [preferences, setPreferences] = useState<{ fileId: string; value: CleanCsvSettings }>();
  const files = useQuery({ queryKey: ["files", workspace.id], queryFn: api.files });
  const candidates = (files.data ?? []).filter((file) => fileType(file.filename) === "csv");
  const selected = candidates.find((file) => file.id === fileId);
  const profile = useQuery({ queryKey: ["clean-csv-profile", workspace.id, fileId], queryFn: () => api.profile(fileId), enabled: !!selected, retry: false });
  const defaults = profile.data ? defaultCleanSettings(profile.data) : undefined;
  const settings = preferences?.fileId === fileId ? preferences.value : defaults;
  const start = useStart(workspace);
  function update(change: Partial<CleanCsvSettings>) {
    if (!settings || !fileId) return;
    setPreferences({ fileId, value: { ...settings, ...change } });
  }
  async function addSample() {
    setSampleLoading(true); setReadyError("");
    try {
      const name = template.files[0]?.sample ?? "customers.csv";
      const content = await catalogApi.sample(template.id, name);
      const file = await api.upload(new window.File([content], name), () => {});
      await client.invalidateQueries({ queryKey: ["files", workspace.id] });
      setFileId(file.id);
    } catch (error) { setReadyError(error instanceof Error ? error.message : "Could not add the sample file."); }
    finally { setSampleLoading(false); }
  }
  const names = profile.data?.columns.map((column) => column.name) ?? [];
  const validKey = !!settings?.key && names.includes(settings.key);
  const validFilter = !settings?.filter || (!!settings.statusColumn && names.includes(settings.statusColumn) && !!settings.statusValue.trim());
  const validOutput = !!settings?.outputColumns.length && settings.outputColumns.every((column) => names.includes(column));
  const valid = allowed && !!selected && profile.isSuccess && !!settings && validKey && validFilter && validOutput && (!settings.deduplicate || validKey) && (!settings.requireKey || validKey);
  const summary = settings ? [
    settings.trimText ? "Trim surrounding whitespace in text fields." : "Keep text whitespace unchanged.",
    settings.filter ? `Keep rows where ${JSON.stringify(settings.statusColumn)} equals ${JSON.stringify(settings.statusValue)}.` : "Do not filter rows by status.",
    settings.requireKey ? `Stop if ${JSON.stringify(settings.key)} is blank after filtering.` : "Keep records with a blank key.",
    settings.deduplicate ? `Remove duplicate ${JSON.stringify(settings.key)} values, retaining the ${settings.keep} record in input order.` : "Keep duplicate records.",
    `Export columns in this order: ${settings.outputColumns.map((column) => JSON.stringify(column)).join(", ") || "none selected"}.`,
  ].join(" ") : "Choose a CSV to inspect its columns and configure the cleanup.";
  function submit(event: FormEvent) {
    event.preventDefault();
    if (!valid || !settings || start.isPending) return;
    start.mutate({ workflow: cleanCsvWorkflow(template, settings), input: { file_id: fileId } });
  }
  return <>
    <Heading title="Clean a customer CSV" description="Choose the columns and record rules for a repeatable, file-backed cleanup workflow." />
    <div className="setup-grid">
      <form onSubmit={submit} className="product-panel setup-form">
        <h2>Set up this automation</h2>
        {!allowed && <p className="notice info">Ask a workspace editor or administrator to run this template.</p>}
        <fieldset><legend>Input file</legend>
          <label className="field">Choose a workspace CSV<select aria-label="Input file" required value={fileId} onChange={(event) => { setFileId(event.target.value); setReadyError(""); }}><option value="">Select a CSV file</option>{candidates.map((file) => <option key={file.id} value={file.id}>{file.filename}</option>)}</select></label>
          {allowed && <UploadArea workspace={workspace.id} accept=".csv" onUpload={(file) => setFileId(file.id)} />}
          <div className="inline-actions"><Download name={template.files[0]?.sample ?? "customers.csv"} load={() => catalogApi.sample(template.id, template.files[0]?.sample ?? "customers.csv")}><DownloadIcon size={15} /> Download sample</Download>{allowed && <button type="button" className="button secondary" disabled={sampleLoading} onClick={() => void addSample()}>{sampleLoading ? "Adding sample…" : "Use sample file"}</button>}</div>
        </fieldset>
        {profile.isPending && <Load>Detecting CSV columns and checking records…</Load>}
        <Failure error={files.error || profile.error || readyError} retry={profile.isError ? () => void profile.refetch() : undefined} />
        {profile.data && settings && <>
          <p className="notice info">Detected {profile.data.columns.length} columns and {profile.data.total.toLocaleString()} records. The preview below shows the first {Math.min(10, profile.data.rows.length)} source rows only; it is not the filtered or full execution result.</p>
          <fieldset><legend>Cleanup rules</legend>
            <label className="check-field"><input type="checkbox" checked={settings.trimText} onChange={(event) => update({ trimText: event.target.checked })} /> Trim surrounding whitespace in text values before filtering and deduplication</label>
            <label className="field">Customer matching key<select aria-label="Customer matching key" value={settings.key} onChange={(event) => update({ key: event.target.value })}>{names.map((name) => <option key={name} value={name}>{name}</option>)}</select><small>Choose the field used for required-value checks and duplicate matching.</small></label>
            <label className="check-field"><input type="checkbox" checked={settings.requireKey} onChange={(event) => update({ requireKey: event.target.checked })} /> Stop the run if the matching key is blank</label>
            <label className="check-field"><input type="checkbox" checked={settings.deduplicate} onChange={(event) => update({ deduplicate: event.target.checked })} /> Remove duplicate records by the matching key</label>
            {settings.deduplicate && <label className="field">Keep which matching record?<select aria-label="Keep which matching record" value={settings.keep} onChange={(event) => update({ keep: event.target.value as "first" | "last" })}><option value="first">First record in input order</option><option value="last">Last record in input order</option></select></label>}
            <label className="check-field"><input type="checkbox" checked={settings.filter} onChange={(event) => update({ filter: event.target.checked })} /> Filter rows using a column and value</label>
            {settings.filter && <div className="inline-actions"><label className="field">Filter column<select aria-label="Filter column" value={settings.statusColumn} onChange={(event) => update({ statusColumn: event.target.value })}>{names.map((name) => <option key={name} value={name}>{name}</option>)}</select></label><label className="field">Keep rows where value equals<input aria-label="Filter value" required maxLength={120} value={settings.statusValue} onChange={(event) => update({ statusValue: event.target.value })} /></label></div>}
          </fieldset>
          <fieldset><legend>Output columns</legend><p className="hint">Select columns and use the order shown below for the exported CSV.</p>
            <div className="clean-column-picker" role="group" aria-label="Output columns">{names.map((name) => <label className="check-field" key={name}><input type="checkbox" checked={settings.outputColumns.includes(name)} onChange={(event) => update({ outputColumns: event.target.checked ? [...settings.outputColumns, name] : settings.outputColumns.filter((column) => column !== name) })} /> {name}</label>)}</div>
            <p className="hint">Current order: {settings.outputColumns.map((column) => JSON.stringify(column)).join(", ") || "none selected"}</p>
          </fieldset>
          <fieldset><legend>Rule summary</legend><p>{summary}</p></fieldset>
          <details><summary>Source sample preview</summary><p className="hint">First 10 rows from the uploaded file. Full-file output and counts are shown in execution details after the run.</p><div className="table-scroll"><table className="product-table"><thead><tr>{profile.data.columns.map((column) => <th key={column.name}>{column.name}</th>)}</tr></thead><tbody>{profile.data.rows.map((row, index) => <tr key={index}>{profile.data.columns.map((column, columnIndex) => <td key={column.name}>{row[columnIndex] === null || row[columnIndex] === undefined ? "" : String(row[columnIndex])}</td>)}</tr>)}</tbody></table></div></details>
          {(!validKey || !validFilter || !validOutput) && <p className="notice failure">Choose a detected matching key, complete the filter column and value, and select at least one output column.</p>}
        </>}
        <Failure error={start.error} />
        {allowed && <div><button className="button primary" disabled={start.isPending || sampleLoading || !valid}><Play size={16} /> {start.isPending ? "Starting automation…" : "Run automation"}</button></div>}
      </form>
      <aside className="product-panel setup-guide"><span className="tile-icon tone-purple"><BookOpen size={19} /></span><h2>What to expect</h2><p>The run processes the complete uploaded CSV within the installation’s configured resource limits, exports a new CSV, and leaves the source file unchanged.</p><p>{limitations["clean-csv"]}</p><h3>Workflow steps</h3><ol><li>Inspect all CSV records and columns</li><li>Apply the rules shown in the summary</li><li>Save clean-customers.csv</li></ol></aside>
    </div>
  </>;
}

const editableTargets = new Set(["url", "sender", "recipient", "spreadsheet_id", "cell_range", "table"]);
function configurationFields(template: TemplateDetail) {
  return template.workflow.definition.nodes.flatMap((node) => {
    const inner = node.config.params;
    const entries = inner && typeof inner === "object" && !Array.isArray(inner) ? inner : node.config;
    return Object.entries(entries).flatMap(([key, value]) => editableTargets.has(key) && typeof value === "string" && !value.startsWith("{{") ? [{ node: node.id, label: node.label, key, value: value.includes("example.test") || value.startsWith("replace_") ? "" : value }] : []);
  });
}

function TemplateSetup({ workspace, template }: { workspace: Workspace; template: TemplateDetail }) {
  const api = productApi(workspace.id);
  const client = useQueryClient();
  const allowed = workspace.role !== "viewer";
  const admin = canManageWorkspace(workspace);
  const [inputs, setInputs] = useState<Record<string, Json>>(template.sample_input);
  const [fileIds, setFileIds] = useState<Record<string, string>>({});
  const [selectedSecrets, setSelectedSecrets] = useState<Record<string, string>>({});
  const fields = configurationFields(template);
  const [parameters, setParameters] = useState<Record<string, string>>(() => Object.fromEntries(fields.map((field) => [`${field.node}.${field.key}`, field.value])));
  const [confirmed, setConfirmed] = useState(false);
  const [readyError, setReadyError] = useState("");
  const [sampleLoading, setSampleLoading] = useState<string | null>(null);
  const files = useQuery({ queryKey: ["files", workspace.id], queryFn: api.files, enabled: !!template.files.length });
  const credentials = useQuery({ queryKey: ["credentials", workspace.id, 0], queryFn: () => api.credentials(), enabled: admin && !!template.credentials.length });
  const start = useStart(workspace);
  const external = fields.some((field) => ["url", "sender", "spreadsheet_id"].includes(field.key));
  const valid = template.files.every((file) => fileIds[file.input]) && template.credentials.every((secret) => selectedSecrets[secret.node_id]) && fields.every((field) => parameters[`${field.node}.${field.key}`]?.trim()) && Object.keys(template.parameters).every((key) => typeof inputs[key] === "string" ? inputs[key].trim() : Array.isArray(inputs[key]) ? inputs[key].length : inputs[key] !== undefined) && (!external || confirmed);
  async function addSample(input: string, name: string) {
    setSampleLoading(input); setReadyError("");
    try {
      const content = await catalogApi.sample(template.id, name);
      const file = await api.upload(new window.File([content], name), () => {});
      await client.invalidateQueries({ queryKey: ["files", workspace.id] });
      setFileIds((prior) => ({ ...prior, [input]: file.id }));
    } catch (error) { setReadyError(error instanceof Error ? error.message : "Could not add the sample file."); }
    finally { setSampleLoading(null); }
  }
  function submit(event: FormEvent) {
    event.preventDefault();
    if (!valid || !allowed || start.isPending) return;
    const workflow = structuredClone(template.workflow);
    workflow.schedule_seconds = null; workflow.cron = null; workflow.timezone = null;
    for (const node of workflow.definition.nodes) {
      if (selectedSecrets[node.id]) node.config.credential_id = selectedSecrets[node.id];
      const inner = node.config.params;
      const target = inner && typeof inner === "object" && !Array.isArray(inner) ? inner : node.config;
      fields.filter((field) => field.node === node.id).forEach((field) => { target[field.key] = parameters[`${node.id}.${field.key}`].trim(); });
    }
    start.mutate({ workflow, input: { ...inputs, ...fileIds } });
  }
  return <>
    <Heading title={templateName(template)} description={descriptions[template.id] ?? template.expected} />
    <div className="setup-grid">
      <form onSubmit={submit} className="product-panel setup-form">
        <h2>Set up this automation</h2>
        {!allowed && <p className="notice info">Ask a workspace editor or administrator to run this template.</p>}
        {allowed && template.files.length > 0 && <p>Choose an existing workspace file, upload your own, or select <strong>Use sample file</strong> to try the included example.</p>}
        {template.files.map(({ input, sample }, index) => <fieldset key={input}><legend>{template.files.length > 1 ? `Input file ${index + 1}` : "Input file"}</legend>
          <label className="field">Choose a workspace file<select value={fileIds[input] ?? ""} required onChange={(event) => setFileIds({ ...fileIds, [input]: event.target.value })}><option value="">Select a {fileType(sample).toUpperCase()} file</option>{files.data?.filter((file) => fileType(file.filename) === fileType(sample)).map((file) => <option value={file.id} key={file.id}>{file.filename}</option>)}</select></label>
          {allowed && <UploadArea workspace={workspace.id} accept={`.${fileType(sample)}`} onUpload={(file) => setFileIds((prior) => ({ ...prior, [input]: file.id }))} />}
          <div className="inline-actions"><Download name={sample} load={() => catalogApi.sample(template.id, sample)}><DownloadIcon size={15} /> Download sample</Download>{allowed && <button type="button" className="button secondary" disabled={!!sampleLoading} onClick={() => void addSample(input, sample)}>{sampleLoading === input ? "Adding sample…" : "Use sample file"}</button>}</div>
        </fieldset>)}
        {Object.keys(template.parameters).length > 0 && <fieldset><legend>Run inputs</legend>{Object.entries(template.parameters).map(([key, type]) => type === "array"
          ? <InvoiceRows key={key} value={Array.isArray(inputs[key]) ? inputs[key] : []} onChange={(value) => setInputs({ ...inputs, [key]: value })} />
          : <label className="field" key={key}>{human(key)}<input required maxLength={1600} type={key === "email" ? "email" : "text"} value={typeof inputs[key] === "string" ? inputs[key] : ""} onChange={(event) => setInputs({ ...inputs, [key]: event.target.value })} /></label>)}</fieldset>}
        {template.credentials.length > 0 && <fieldset><legend>Connections</legend>{!admin && <p className="notice info">A workspace administrator can choose the required credentials.</p>}
          {template.credentials.map(({ node_id, kind }) => <label className="field" key={node_id}>{human(kind)}<select required disabled={!admin} value={selectedSecrets[node_id] ?? ""} onChange={(event) => setSelectedSecrets({ ...selectedSecrets, [node_id]: event.target.value })}><option value="">Choose a credential</option>{credentials.data?.filter((item) => item.kind === kind).map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>)}
          {admin && <ButtonLink href="/credentials">Manage credentials</ButtonLink>}
        </fieldset>}
        {!!fields.length && <fieldset><legend>Configuration</legend>{fields.map((field) => { const key = `${field.node}.${field.key}`; return <label key={key} className="field">{human(field.key)} <small>{field.label}</small><input required maxLength={1024} type={field.key === "url" ? "url" : ["sender", "recipient"].includes(field.key) ? "email" : "text"} value={parameters[key]} onChange={(event) => setParameters({ ...parameters, [key]: event.target.value })} /></label>; })}</fieldset>}
        {external && <label className="check-field"><input type="checkbox" checked={confirmed} onChange={(event) => setConfirmed(event.target.checked)} /> I verified the configured destinations and understand that a run can contact external services.</label>}
        <Failure error={files.error || credentials.error || readyError || start.error} />
        {allowed && <div><button className="button primary" disabled={start.isPending || !!sampleLoading || !valid}><Play size={16} /> {start.isPending ? "Starting automation…" : "Run automation"}</button></div>}
      </form>
      <aside className="product-panel setup-guide"><span className="tile-icon tone-purple"><BookOpen size={19} /></span><h2>What to expect</h2><p>{template.expected}</p>{limitations[template.id] && <p>{limitations[template.id]}</p>}{template.configuration.length > 0 && <><h3>Before running</h3><ul>{template.configuration.map((text) => <li key={text}>{text}</li>)}</ul></>}
        <h3>Workflow steps</h3><ol>{template.workflow.definition.nodes.filter((node) => node.type !== "trigger").map((node) => <li key={node.id}>{node.label.includes(".") ? human(node.label) : node.label}</li>)}</ol>
      </aside>
    </div>
  </>;
}

function InvoiceRows({ value, onChange }: { value: Json[]; onChange: (rows: Json[]) => void }) {
  return <div className="invoice-rows">{value.map((item, index) => {
    const row = item && typeof item === "object" && !Array.isArray(item) ? item : {};
    return <fieldset key={index}><legend>Invoice {index + 1}</legend>{["reference", "customer", "total"].map((field) => <label className="field" key={field}>{human(field)}<input required type={field === "total" ? "number" : "text"} step={field === "total" ? "0.01" : undefined} value={String(row[field] ?? "")} onChange={(event) => onChange(value.map((current, position) => position === index ? { ...row, [field]: field === "total" && event.target.value !== "" ? Number(event.target.value) : event.target.value } : current))} /></label>)}
      <button type="button" className="button danger" onClick={() => onChange(value.filter((_, position) => position !== index))}>Remove invoice {index + 1}</button></fieldset>;
  })}<button type="button" className="button secondary" disabled={value.length >= 25} onClick={() => onChange([...value, { reference: "", customer: "", total: "" }])}>Add invoice</button></div>;
}

function GeneratePdf({ workspace }: { workspace: Workspace }) {
  const start = useStart(workspace);
  const [title, setTitle] = useState("");
  const [text, setText] = useState("");
  const [size, setSize] = useState("A4");
  const [orientation, setOrientation] = useState("portrait");
  const [header, setHeader] = useState("");
  const [footer, setFooter] = useState("");
  const [numbered, setNumbered] = useState(true);
  const [filename, setFilename] = useState("document.pdf");
  const [logo, setLogo] = useState("");
  const api = productApi(workspace.id);
  const files = useQuery({ queryKey: ["files", workspace.id], queryFn: api.files });
  function submit(event: FormEvent) {
    event.preventDefault();
    if (start.isPending || workspace.role === "viewer") return;
    start.mutate({ workflow: { name: "Generate a PDF", schedule_seconds: null, definition: { nodes: [
      { id: "start", type: "trigger", label: "Document input", position: { x: 30, y: 100 }, config: {} },
      { id: "pdf", type: "integration", label: "Create PDF", position: { x: 300, y: 100 }, config: { connector: "pdf.render", params: {
        title: "{{input.title}}", sections: [{ kind: "text", text: "{{input.text}}" }], filename,
        page_size: size, orientation, header, footer, page_numbers: numbered, logo_file_id: logo || null,
      } } },
    ], edges: [{ source: "start", target: "pdf", branch: null }] } }, input: { title: title.trim(), text } });
  }
  return <><Heading title="Generate a PDF" description="Create a reusable, paginated document from text." /><div className="setup-grid">
    <form className="product-panel setup-form" onSubmit={submit}>
      <label className="field">Document title<input required maxLength={160} value={title} onChange={(event) => setTitle(event.target.value)} /></label>
      <label className="field">Document text<textarea required rows={9} maxLength={10000} value={text} onChange={(event) => setText(event.target.value)} /></label>
      <details><summary>Layout and branding</summary><div className="inline-actions">
        <label className="field">Page size<select value={size} onChange={(event) => setSize(event.target.value)}><option>A4</option><option>Letter</option></select></label>
        <label className="field">Orientation<select value={orientation} onChange={(event) => setOrientation(event.target.value)}><option value="portrait">Portrait</option><option value="landscape">Landscape</option></select></label>
        <label className="field">Header<input maxLength={120} value={header} onChange={(event) => setHeader(event.target.value)} /></label>
        <label className="field">Footer<input maxLength={120} value={footer} onChange={(event) => setFooter(event.target.value)} /></label>
        <label className="field">Logo<select value={logo} onChange={(event) => setLogo(event.target.value)}><option value="">No logo</option>{files.data?.filter((file) => ["jpg", "jpeg", "png"].includes(fileType(file.filename))).map((file) => <option key={file.id} value={file.id}>{file.filename}</option>)}</select></label>
        <label className="field">Filename<input required pattern=".+[.]pdf" maxLength={120} value={filename} onChange={(event) => setFilename(event.target.value)} /></label>
        <label className="check-field"><input type="checkbox" checked={numbered} onChange={(event) => setNumbered(event.target.checked)} /> Page numbers</label>
      </div></details>
      <Failure error={start.error || files.error} />{workspace.role === "viewer" ? <p>Ask a workspace editor to generate a document.</p> : <div><button className="button primary" disabled={!title.trim() || !text.trim() || start.isPending}><Play size={16} /> {start.isPending ? "Creating…" : "Create PDF"}</button></div>}
    </form>
    <section className="product-panel document-preview"><h2>Content preview</h2><p className="hint">{size} · {human(orientation)}. The generated PDF handles page breaks and typography.</p><div className="document-sheet">{header && <small>{header}</small>}<h3>{title || "Document title"}</h3><p>{text || "Document text"}</p>{footer && <small>{footer}</small>}</div></section>
  </div></>;
}

type DocumentField = { name: string; after: string; before: string; required: boolean };
function DocumentTools({ workspace }: { workspace: Workspace }) {
  const start = useStart(workspace);
  const api = productApi(workspace.id);
  const files = useQuery({ queryKey: ["files", workspace.id], queryFn: api.files });
  const [mode, setMode] = useState("extract");
  const [documents, setDocuments] = useState([{ file: "", pages: "" }]);
  const [rules, setRules] = useState<DocumentField[]>([]);
  const [columns, setColumns] = useState(2);
  const [separator, setSeparator] = useState("spacing");
  const [filename, setFilename] = useState("combined.pdf");
  const [error, setError] = useState("");
  const options = files.data?.filter((file) => fileType(file.filename) === "pdf");
  const sources = mode === "compose" ? documents : documents.slice(0, 1);
  function submit(event: FormEvent) {
    event.preventDefault();
    if (start.isPending || workspace.role === "viewer") return;
    setError("");
    const pages = sources.map((item) => item.pages.trim() ? item.pages.split(",").map((number) => Number(number.trim())) : null);
    if (pages.some((items) => items?.some((page) => !Number.isInteger(page) || page < 1 || page > 100))) { setError("Enter comma-separated page numbers from 1 to 100."); return; }
    const nodes: TemplateDetail["workflow"]["definition"]["nodes"] = [{ id: "start", type: "trigger", label: "Document inputs", position: { x: 30, y: 100 }, config: {} }];
    nodes.push({ id: "document", type: "integration", label: mode === "compose" ? "Compose PDF pages" : mode === "table" ? "Read text-aligned tables" : "Extract selectable text", position: { x: 275, y: 100 }, config: mode === "compose"
      ? { connector: "pdf.compose", params: { documents: "{{input.documents}}", filename } }
      : { connector: mode === "table" ? "pdf.text_tables" : "pdf.extract", params: { file_id: "{{input.file_id}}", pages: "{{input.pages}}", require_text: mode !== "table", ...(mode === "table" ? { columns, separator } : {}) } } });
    const edges: TemplateDetail["workflow"]["definition"]["edges"] = [{ source: "start", target: "document", branch: null }];
    if (mode === "extract" && rules.length) {
      nodes.push({ id: "fields", type: "integration", label: "Extract configured fields", position: { x: 520, y: 100 }, config: { connector: "pdf.fields", params: { pages: "{{document.pages}}", fields: rules.map((rule) => ({ ...rule, before: rule.before || null })) } } });
      edges.push({ source: "document", target: "fields", branch: null });
    }
    start.mutate({ workflow: { name: mode === "compose" ? "Compose PDF pages" : "Extract document text", schedule_seconds: null, definition: { nodes, edges } }, input: mode === "compose" ? { documents: sources.map((item, index) => ({ file_id: item.file, pages: pages[index] })) } : { file_id: sources[0].file, pages: pages[0] } });
  }
  return <><Heading title="Document tools" description="Extract selectable text and custom fields, or split and combine PDF pages." />
    <form className="product-panel setup-form standalone-form" onSubmit={submit}>
      <label className="field">Operation<select value={mode} onChange={(event) => { setMode(event.target.value); setError(""); }}><option value="extract">Extract text and fields</option><option value="compose">Split or merge PDF pages</option><option value="table">Read text-aligned tables</option></select></label>
      {sources.map((item, index) => <fieldset key={index}><legend>Source {index + 1}</legend><label className="field">PDF file<select required value={item.file} onChange={(event) => setDocuments(documents.map((current, i) => i === index ? { ...current, file: event.target.value } : current))}><option value="">Choose a PDF</option>{options?.map((file) => <option key={file.id} value={file.id}>{file.filename}</option>)}</select></label>
        <label className="field">Pages in output order<input value={item.pages} maxLength={400} placeholder="All pages" onChange={(event) => setDocuments(documents.map((current, i) => i === index ? { ...current, pages: event.target.value } : current))} /></label>
        {index > 0 && <button type="button" className="button secondary" onClick={() => setDocuments(documents.filter((_, i) => i !== index))}>Remove source {index + 1}</button>}
      </fieldset>)}
      {workspace.role !== "viewer" && <UploadArea workspace={workspace.id} accept=".pdf" onUpload={(file) => setDocuments((previous) => previous.map((item, index) => index === (mode === "compose" ? previous.length - 1 : 0) ? { ...item, file: file.id } : item))} />}
      {mode === "compose" ? <><button type="button" className="button secondary" disabled={documents.length >= 8} onClick={() => setDocuments([...documents, { file: "", pages: "" }])}>Add source</button><label className="field">Output filename<input required pattern=".+[.]pdf" value={filename} onChange={(event) => setFilename(event.target.value)} /></label></> : mode === "table" ? <>
        <label className="field">Expected columns<input type="number" required min={2} max={30} value={columns} onChange={(event) => setColumns(Number(event.target.value))} /></label>
        <label className="field">Column separator<select value={separator} onChange={(event) => setSeparator(event.target.value)}><option value="spacing">Visual spacing</option><option value="pipe">Vertical bar</option><option value="tab">Tab</option></select></label>
        <p className="hint">Use a PDF with selectable, aligned text. Rows with a different column count show a warning. Review the result before using it.</p>
      </> : <>
        <p className="hint">Field rules capture text after a literal marker on one line, optionally stopping at a second marker. Use OCR for scanned pages.</p>
        {rules.map((rule, index) => <fieldset key={index}><legend>Field {index + 1}</legend>{(["name", "after", "before"] as const).map((key) => <label className="field" key={key}>{key === "before" ? "Stop at (optional)" : key === "after" ? "Start after" : "Output name"}<input required={key !== "before"} maxLength={key === "name" ? 100 : 160} value={rule[key]} onChange={(event) => setRules(rules.map((item, i) => i === index ? { ...item, [key]: event.target.value } : item))} /></label>)}
          <label className="check-field"><input type="checkbox" checked={rule.required} onChange={(event) => setRules(rules.map((item, i) => i === index ? { ...item, required: event.target.checked } : item))} /> Require exactly one distinct value</label>
          <button type="button" className="button secondary" onClick={() => setRules(rules.filter((_, i) => i !== index))}>Remove field {index + 1}</button></fieldset>)}
        <button type="button" className="button secondary" disabled={rules.length >= 32} onClick={() => setRules([...rules, { name: "", after: "", before: "", required: false }])}>Add extraction field</button>
      </>}
      <Failure error={error || start.error || files.error} />{workspace.role !== "viewer" && <div><button className="button primary" disabled={start.isPending || sources.some((item) => !item.file)}><Play size={16} /> {start.isPending ? "Starting…" : "Process documents"}</button></div>}
    </form></>;
}

function ScanPdf({ workspace }: { workspace: Workspace }) {
  const api = productApi(workspace.id);
  const start = useStart(workspace);
  const [file, setFile] = useState("");
  const [page, setPage] = useState(1);
  const files = useQuery({ queryKey: ["files", workspace.id], queryFn: api.files });
  function submit(event: FormEvent) {
    event.preventDefault();
    if (start.isPending || !file || workspace.role === "viewer") return;
    start.mutate({ workflow: { name: "Read scanned PDF text", schedule_seconds: null, definition: { nodes: [
      { id: "start", type: "trigger", label: "PDF input", position: { x: 30, y: 100 }, config: {} },
      { id: "scan", type: "integration", label: "Recognize text", position: { x: 300, y: 100 }, config: { connector: "pdf.ocr", params: { file_id: "{{input.file_id}}", pages: "{{input.pages}}" } } },
    ], edges: [{ source: "start", target: "scan", branch: null }] } }, input: { file_id: file, pages: [page] } });
  }
  return <><Heading title="Read scanned PDF text" description="Recognize text on one scanned PDF page. Your installation needs the optional local OCR service." /><form className="product-panel setup-form standalone-form" onSubmit={submit}>
    <label className="field">Choose a workspace file<select value={file} required onChange={(event) => setFile(event.target.value)}><option value="">Select a PDF</option>{files.data?.filter((item) => fileType(item.filename) === "pdf").map((item) => <option key={item.id} value={item.id}>{item.filename}</option>)}</select></label>
    {workspace.role !== "viewer" && <UploadArea workspace={workspace.id} accept=".pdf" onUpload={(item) => setFile(item.id)} />}
    <label className="field">Page number<input type="number" required min={1} max={20} value={page} onChange={(event) => setPage(Number(event.target.value))} /></label>
    <Failure error={files.error || start.error} />{workspace.role === "viewer" ? <p>Ask a workspace editor to run OCR.</p> : <div><button className="button primary" disabled={!file || start.isPending}><Play size={16} /> {start.isPending ? "Starting OCR…" : "Read page"}</button></div>}
  </form></>;
}


function ConfigureEmail({ workspace }: { workspace: Workspace }) {
  const api = productApi(workspace.id);
  const admin = canManageWorkspace(workspace);
  const start = useStart(workspace);
  const [credential, setCredential] = useState("");
  const [draft, setDraft] = useState({ sender: "", recipient: "", cc: "", bcc: "", subject: "", text: "" });
  const [attachments, setAttachments] = useState<string[]>([]);
  const [confirmed, setConfirmed] = useState(false);
  const connections = useQuery({ queryKey: ["smtp-credentials", workspace.id], queryFn: () => api.credentials("smtp_login"), enabled: admin });
  const files = useQuery({ queryKey: ["files", workspace.id], queryFn: api.files, enabled: admin });
  function update(key: keyof typeof draft, value: string) { setDraft({ ...draft, [key]: value }); setConfirmed(false); }
  function destinations(value: string) { return value.split(/[,\n]/).map((item) => item.trim()).filter(Boolean); }
  function submit(event: FormEvent) {
    event.preventDefault();
    if (!admin || !confirmed || !credential || start.isPending) return;
    const attached = (files.data ?? []).filter((file) => attachments.includes(file.id)).map((file) => ({ file_id: file.id, filename: file.filename }));
    start.mutate({ workflow: { name: "Send an email", schedule_seconds: null, definition: { nodes: [
      { id: "start", type: "trigger", label: "Email inputs", position: { x: 30, y: 100 }, config: {} },
      { id: "email", type: "integration", label: "Send through approved relay", position: { x: 300, y: 100 }, config: { connector: "smtp.send", credential_id: credential, params: {
        sender: "{{input.sender}}", recipient: "{{input.recipient}}", cc: "{{input.cc}}", bcc: "{{input.bcc}}",
        subject: "{{input.subject}}", text: "{{input.text}}", attachments: "{{input.attachments}}",
      } } },
    ], edges: [{ source: "start", target: "email", branch: null }] } }, input: { ...draft, cc: destinations(draft.cc), bcc: destinations(draft.bcc), attachments: attached } });
  }
  if (!admin) return <><Heading title="Email setup" description="Ask a workspace administrator to select the relay credential for this workflow." /><ButtonLink href="/integrations">View integration requirements</ButtonLink></>;
  const total = (files.data ?? []).filter((file) => attachments.includes(file.id)).reduce((sum, file) => sum + file.size, 0);
  const validLists = [draft.cc, draft.bcc].every((value) => {
    const addresses = destinations(value);
    return addresses.length <= 20 && addresses.every((address) => /^[^\s@<>]+@[^\s@<>]+[.][^\s@<>]+$/.test(address));
  });
  return <><Heading title="Email setup" description="Prepare a reusable email workflow and confirm the destination before sending." />
    <form className="product-panel setup-form standalone-form" onSubmit={submit}>
      <label className="field">SMTP credential<select required value={credential} onChange={(event) => { setCredential(event.target.value); setConfirmed(false); }}><option value="">Select an encrypted credential</option>{connections.data?.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
      <p className="hint">The local installation supplies the host, port and TLS mode. The credential is stored configuration. Use the SMTP verification action in a workflow to check the connection without sending.</p>
      <div><ButtonLink href="/credentials">Manage credentials</ButtonLink></div>
      {(["sender", "recipient"] as const).map((key) => <label key={key} className="field">{key === "sender" ? "Sender address" : "Recipient address"}<input type="email" required maxLength={254} value={draft[key]} onChange={(event) => update(key, event.target.value)} /></label>)}
      <details><summary>Additional recipients</summary>{(["cc", "bcc"] as const).map((key) => <label key={key} className="field">{key.toUpperCase()} addresses<textarea rows={2} value={draft[key]} placeholder="Separate addresses with commas or new lines" onChange={(event) => update(key, event.target.value)} /></label>)}</details>
      {!validLists && <p className="notice failure" role="alert">Check the CC and BCC addresses. Each list supports up to 20 valid addresses.</p>}
      <label className="field">Subject<input required maxLength={160} value={draft.subject} onChange={(event) => update("subject", event.target.value)} /></label>
      <label className="field">Message<textarea required rows={6} maxLength={4000} value={draft.text} onChange={(event) => update("text", event.target.value)} /></label>
      <details><summary>Attachments ({attachments.length})</summary><p className="hint">Choose up to three workspace files, totaling at most 128 KiB.</p>{files.data?.map((file) => <label className="check-field" key={file.id}><input type="checkbox" checked={attachments.includes(file.id)} disabled={attachments.length >= 3 && !attachments.includes(file.id)} onChange={(event) => { setAttachments(event.target.checked ? [...attachments, file.id] : attachments.filter((id) => id !== file.id)); setConfirmed(false); }} />{file.filename}</label>)}</details>
      {total > 128 * 1024 && <p className="notice failure" role="alert">Attachments exceed the combined 128 KiB limit.</p>}
      <label className="check-field"><input type="checkbox" checked={confirmed} onChange={(event) => setConfirmed(event.target.checked)} /> I verified the recipients and authorize sending this email.</label>
      <Failure error={connections.error || files.error || start.error} />
      <div><button className="button primary" disabled={!credential || !confirmed || !validLists || total > 128 * 1024 || start.isPending}><Mail size={16} /> {start.isPending ? "Starting…" : "Run email workflow"}</button></div>
    </form></>;
}
