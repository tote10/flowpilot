"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, ArrowRight, BookOpen, Check, Database, Download as DownloadIcon, FileSpreadsheet, FileText, LayoutTemplate, Mail, Play, ScanText, Search, Workflow } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { workflowApi, type Json, type Workspace } from "../workflows/api";
import { canManageWorkspace } from "../workflows/workspace-admin";
import { catalogApi, productApi, type Template, type TemplateDetail } from "./api";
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
  "order-priority": "Route an order through a priority check and read the resulting decision.",
};
const limitations: Record<string, string> = {
  "clean-csv": "Use the email, name and status columns in the sample. Large tables must be processed in bounded windows in the editor.",
  "clean-excel": "Use matching headers in both files, including an order_id column. Large tables must be processed in bounded windows in the editor.",
  "process-invoice": "Use a PDF with selectable text and a labeled invoice number and total. Review the extracted amount against the source.",
  "process-scanned-invoice": "The local OCR service must be enabled. Verify scanned financial fields against the source before using them.",
  "extract-document": "This template reads selectable PDF text. Try Read scanned PDF text for images of a page.",
};
const templateName = (template: Template) => names[template.id] ?? template.name;
const templateIcon = (template: Template) => chosenIcons[template.id as keyof typeof chosenIcons] ?? categoryIcons[template.category as keyof typeof categoryIcons] ?? LayoutTemplate;

export function Templates({ workspace, id }: { workspace: Workspace; id?: string }) {
  const catalog = useQuery({ queryKey: ["templates"], queryFn: catalogApi.templates, staleTime: 300_000, enabled: !id });
  const detail = useQuery({ queryKey: ["template", id], queryFn: () => catalogApi.template(id!), enabled: !!id && !["generate-pdf", "scan-pdf"].includes(id), staleTime: 300_000 });
  const [search, setSearch] = useState("");
  const [category, setCategory] = useState("");
  if (id) return <div className="product-page"><ButtonLink kind="quiet" href="/templates"><ArrowLeft size={15} /> All templates</ButtonLink>
    {id === "generate-pdf" ? <GeneratePdf workspace={workspace} /> : id === "scan-pdf" ? <ScanPdf workspace={workspace} /> : <>
      <Failure error={detail.error} retry={() => void detail.refetch()} />{detail.isPending && <Load>Loading template…</Load>}
      {detail.data && <TemplateSetup key={detail.data.id} template={detail.data} workspace={workspace} />}
    </>}
  </div>;
  const choices = [...new Set(catalog.data?.map((item) => item.category) ?? [])];
  const tasks = [
    { id: "generate-pdf", name: "Generate a PDF", description: "Create a titled PDF document from text and download the finished file.", icon: FileText },
    { id: "scan-pdf", name: "Read scanned PDF text", description: "Recognize text on a scanned page using the optional local OCR service.", icon: ScanText },
  ].filter((item) => (!category || category === "documents") && `${item.name} ${item.description}`.toLowerCase().includes(search.trim().toLowerCase()));
  const visible = (catalog.data ?? []).filter((item) => (!category || item.category === category) && `${templateName(item)} ${descriptions[item.id] ?? ""} ${item.category}`.toLowerCase().includes(search.trim().toLowerCase()));
  return <div className="product-page">
    <Heading title="Template library" description="Start with a ready-to-run business process. Bring your own files or try the included samples." />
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
  function submit(event: FormEvent) {
    event.preventDefault();
    if (start.isPending || workspace.role === "viewer") return;
    start.mutate({ workflow: { name: "Generate a PDF", schedule_seconds: null, definition: { nodes: [
      { id: "start", type: "trigger", label: "Document input", position: { x: 30, y: 100 }, config: {} },
      { id: "pdf", type: "integration", label: "Create PDF", position: { x: 300, y: 100 }, config: { connector: "pdf.generate", params: { title: "{{input.title}}", text: "{{input.text}}", filename: "document.pdf" } } },
    ], edges: [{ source: "start", target: "pdf", branch: null }] } }, input: { title: title.trim(), text } });
  }
  return <><Heading title="Generate a PDF" description="Turn text into a downloadable PDF in your workspace." /><form className="product-panel setup-form standalone-form" onSubmit={submit}><label className="field">Document title<input required maxLength={80} value={title} onChange={(event) => setTitle(event.target.value)} /></label><label className="field">Document text<textarea required rows={10} maxLength={10000} value={text} onChange={(event) => setText(event.target.value)} /></label><Failure error={start.error} />{workspace.role === "viewer" ? <p>Ask a workspace editor to generate a document.</p> : <div><button className="button primary" disabled={!title.trim() || !text.trim() || start.isPending}><Play size={16} /> {start.isPending ? "Creating…" : "Create PDF"}</button></div>}</form></>;
}

function ScanPdf({ workspace }: { workspace: Workspace }) {
  const api = productApi(workspace.id);
  const start = useStart(workspace);
  const [file, setFile] = useState("");
  const [language, setLanguage] = useState("eng");
  const [page, setPage] = useState(1);
  const files = useQuery({ queryKey: ["files", workspace.id], queryFn: api.files });
  function submit(event: FormEvent) {
    event.preventDefault();
    if (start.isPending || !file || workspace.role === "viewer") return;
    start.mutate({ workflow: { name: "Read scanned PDF text", schedule_seconds: null, definition: { nodes: [
      { id: "start", type: "trigger", label: "PDF input", position: { x: 30, y: 100 }, config: {} },
      { id: "scan", type: "integration", label: "Recognize text", position: { x: 300, y: 100 }, config: { connector: "pdf.ocr", params: { file_id: "{{input.file_id}}", pages: "{{input.pages}}", languages: "{{input.languages}}" } } },
    ], edges: [{ source: "start", target: "scan", branch: null }] } }, input: { file_id: file, pages: [page], languages: [language] } });
  }
  return <><Heading title="Read scanned PDF text" description="Recognize text on one scanned PDF page. Your installation needs the optional local OCR service." /><form className="product-panel setup-form standalone-form" onSubmit={submit}>
    <label className="field">Choose a workspace file<select value={file} required onChange={(event) => setFile(event.target.value)}><option value="">Select a PDF</option>{files.data?.filter((item) => fileType(item.filename) === "pdf").map((item) => <option key={item.id} value={item.id}>{item.filename}</option>)}</select></label>
    {workspace.role !== "viewer" && <UploadArea workspace={workspace.id} accept=".pdf" onUpload={(item) => setFile(item.id)} />}
    <label className="field">Recognition language<select value={language} onChange={(event) => setLanguage(event.target.value)}><option value="eng">English</option><option value="fra">French</option></select></label>
    <label className="field">Page number<input type="number" required min={1} max={20} value={page} onChange={(event) => setPage(Number(event.target.value))} /></label>
    <Failure error={files.error || start.error} />{workspace.role === "viewer" ? <p>Ask a workspace editor to run OCR.</p> : <div><button className="button primary" disabled={!file || start.isPending}><Play size={16} /> {start.isPending ? "Starting OCR…" : "Read page"}</button></div>}
  </form></>;
}
