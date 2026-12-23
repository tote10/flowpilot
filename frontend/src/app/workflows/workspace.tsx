"use client";

import { QueryClient, QueryClientProvider, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronDown, ChevronRight, CircleHelp, LogOut, Menu, Moon, PanelLeftClose, PanelLeftOpen, Plus, Search, Sun, UserRoundPlus, Workflow as WorkflowIcon, X } from "lucide-react";
import dynamic from "next/dynamic";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useRef, useState, type MouseEvent } from "react";
import { accountApi, type Account, type Workspace } from "./api";
import { AuthPanel, Brand, captureAuthLink, clearAuthLink } from "./auth";
import { canManageWorkspace, CreateWorkspaceDialog, WorkspaceDialog } from "./workspace-admin";
import { Failure, Load, State } from "../product/ui";
import { sections } from "../product/navigation";
import { Overview } from "../product/overview";

const loading = () => <div className="product-page"><Load>Loading workspace view…</Load></div>;
const WorkflowList = dynamic(() => import("../product/workflows").then((module) => module.WorkflowList), { loading });
const EditorPage = dynamic(() => import("../product/editor-page").then((module) => module.EditorPage), { loading });
const Schedules = dynamic(() => import("../product/workflows").then((module) => module.Schedules), { loading });
const FilesPage = dynamic(() => import("../product/files").then((module) => module.FilesPage), { loading });
const Studio = dynamic(() => import("../product/studio").then((module) => module.Studio), { loading });
const Templates = dynamic(() => import("../product/templates").then((module) => module.Templates), { loading });
const ExecutionList = dynamic(() => import("../product/executions").then((module) => module.ExecutionList), { loading });
const ExecutionPage = dynamic(() => import("../product/executions").then((module) => module.ExecutionPage), { loading });
const Integrations = dynamic(() => import("../product/manage").then((module) => module.Integrations), { loading });
const Credentials = dynamic(() => import("../product/manage").then((module) => module.Credentials), { loading });
const Team = dynamic(() => import("../product/manage").then((module) => module.Team), { loading });
const Settings = dynamic(() => import("../product/manage").then((module) => module.Settings), { loading });

export function WorkflowWorkspace() {
  const [client] = useState(() => new QueryClient({ defaultOptions: { queries: { retry: false } } }));
  return <QueryClientProvider client={client}><SessionWorkspace /></QueryClientProvider>;
}

function SessionWorkspace() {
  const queryClient = useQueryClient();
  const session = useQuery({ queryKey: ["account"], queryFn: accountApi.account, staleTime: 30_000, refetchInterval: 60_000 });
  const [link, setLink] = useState(captureAuthLink);
  const [reset, setReset] = useState(false);
  const [logoutError, setLogoutError] = useState("");
  useEffect(() => {
    clearAuthLink();
    const refresh = () => { void queryClient.invalidateQueries({ queryKey: ["account"] }); };
    window.addEventListener("flowpilot-session-expired", refresh);
    return () => window.removeEventListener("flowpilot-session-expired", refresh);
  }, [queryClient]);

  function setAccount(account: Account | null) {
    queryClient.removeQueries({ predicate: (query) => query.queryKey[0] !== "account" });
    queryClient.setQueryData(["account"], account);
  }

  async function signOut() {
    setLogoutError("");
    await accountApi.logout();
    setAccount(null);
  }

  if (session.isPending || session.isError) {
    return <main className="auth-shell"><div className="auth-content"><Brand /><div className="auth-card">
      {session.isPending ? <p role="status">Checking your session…</p> : <>
        <p className="notice failure" role="alert">{session.error.message}</p>
        <button className="button secondary" onClick={() => void session.refetch()}>Retry connection</button>
      </>}
    </div></div></main>;
  }
  if (!session.data || link || reset) {
    return <AuthPanel
      initialMode={reset ? "reset-request" : undefined}
      account={session.data}
      link={link}
      onAccount={setAccount}
      onAccepted={(account) => { setAccount(account); setLink(null); }}
      onCancel={() => { setLink(null); setReset(false); }}
      onSignOut={signOut}
    />;
  }
  return <WorkspaceShell
    key={session.data.id}
    account={session.data}
    logoutError={logoutError}
    onLogout={() => { void signOut().catch((failure: unknown) => setLogoutError(failure instanceof Error ? failure.message : "Could not sign out.")); }}
    onAcceptInvite={() => setLink({ mode: "invite", token: "" })}
    onReset={() => setReset(true)}
  />;
}

function WorkspaceShell({ account, logoutError, onLogout, onAcceptInvite, onReset }: {
  account: Account; logoutError: string; onLogout: () => void; onAcceptInvite: () => void; onReset: () => void;
}) {
  const client = useQueryClient();
  const router = useRouter();
  const path = usePathname();
  const previousPath = useRef(path);
  useEffect(() => {
    if (previousPath.current === path) return;
    previousPath.current = path;
    document.getElementById("workspace-main")?.focus({ preventScroll: true });
  }, [path]);
  const workspaces = useQuery({ queryKey: ["workspaces", account.id], queryFn: accountApi.workspaces });
  const [selection, setSelection] = useState<string | null>(() => typeof window === "undefined" ? null : window.localStorage.getItem(`flowpilot-workspace-${account.id}`));
  const [dirty, setDirty] = useState(false);
  const [dialog, setDialog] = useState<"create" | "search" | "help" | null>(null);
  const [collapsed, setCollapsed] = useState(false);
  const [mobileNav, setMobileNav] = useState(false);
  const mobileToggleRef = useRef<HTMLButtonElement>(null);
  const mobileCloseRef = useRef<HTMLButtonElement>(null);
  const mobileNavRef = useRef<HTMLElement>(null);
  const [dark, setDark] = useState(() => typeof window !== "undefined" && (window.localStorage.getItem("flowpilot-theme") === "dark" || !window.localStorage.getItem("flowpilot-theme") && window.matchMedia("(prefers-color-scheme: dark)").matches));
  const [search, setSearch] = useState("");
  const available = workspaces.data ?? [];
  const current = available.find((workspace) => workspace.id === selection) ?? available[0];
  const [, section = "", id] = path.split("/");
  const active = sections.find((item) => item.href === (section ? `/${section}` : "/"));
  const links = sections.filter((item) => !item.admin || current && canManageWorkspace(current));
  const commandLinks = links.filter((item) => item.name.toLowerCase().includes(search.trim().toLowerCase()));

  useEffect(() => {
    document.documentElement.dataset.theme = dark ? "dark" : "light";
    return () => { delete document.documentElement.dataset.theme; };
  }, [dark]);

  useEffect(() => {
    if (!mobileNav) return;
    mobileCloseRef.current?.focus();
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => { document.body.style.overflow = previousOverflow; };
  }, [mobileNav]);

  useEffect(() => {
    const desktop = window.matchMedia("(min-width: 851px)");
    const closeOnDesktop = () => {
      if (desktop.matches && mobileNav) {
        setMobileNav(false);
        document.querySelector<HTMLAnchorElement>(".product-sidebar .sidebar-brand a")?.focus();
      }
    };
    desktop.addEventListener("change", closeOnDesktop);
    return () => desktop.removeEventListener("change", closeOnDesktop);
  }, [mobileNav]);

  useEffect(() => {
    const shortcut = (event: KeyboardEvent) => {
      if (!mobileNav && (event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault(); setSearch(""); setDialog((prior) => prior === "search" ? null : "search");
      }
      if (!mobileNav) return;
      if (event.key === "Escape") {
        setMobileNav(false);
        mobileToggleRef.current?.focus();
        return;
      }
      if (event.key !== "Tab") return;
      const focusable = Array.from(mobileNavRef.current?.querySelectorAll<HTMLElement>('a[href], button:not(:disabled), select:not(:disabled), input:not(:disabled), textarea:not(:disabled), summary, [tabindex]:not([tabindex="-1"])') ?? []).filter((element) => element.getClientRects().length > 0 && element.getAttribute("aria-hidden") !== "true");
      if (!focusable?.length) { event.preventDefault(); mobileCloseRef.current?.focus(); return; }
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
    };
    window.addEventListener("keydown", shortcut);
    return () => window.removeEventListener("keydown", shortcut);
  }, [mobileNav]);

  function canLeave() {
    return !dirty || window.confirm("Discard the unsaved changes to this workflow?");
  }

  function switchTo(workspace: string) {
    if (workspace === current?.id || !canLeave()) return;
    setDirty(false); setSelection(workspace); setMobileNav(false);
    window.localStorage.setItem(`flowpilot-workspace-${account.id}`, workspace);
    router.push("/");
  }

  function add(workspace: Workspace) {
    client.setQueryData<Workspace[]>(["workspaces", account.id], (existing = []) => [...existing, workspace]);
    setDirty(false); setSelection(workspace.id); setDialog(null);
    window.localStorage.setItem(`flowpilot-workspace-${account.id}`, workspace.id);
    router.push("/");
  }

  function navigate(event: MouseEvent) {
    if (event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    const anchor = (event.target as Element).closest<HTMLAnchorElement>("a[href]");
    if (!anchor || anchor.target === "_blank" || anchor.origin !== location.origin || anchor.pathname === path) return;
    if (!canLeave()) { event.preventDefault(); event.stopPropagation(); return; }
    setDirty(false); setMobileNav(false); setDialog(null);
  }

  function toggleTheme() {
    window.localStorage.setItem("flowpilot-theme", dark ? "light" : "dark");
    setDark(!dark);
  }

  return <div className={`product-shell ${collapsed ? "nav-collapsed" : ""} ${mobileNav ? "nav-open" : ""}`} onClickCapture={navigate}>
    {mobileNav && <button type="button" className="nav-backdrop" aria-hidden="true" tabIndex={-1} aria-label="Close navigation" onClick={() => { setMobileNav(false); mobileToggleRef.current?.focus(); }} />}
    <a className="skip-link" href="#workspace-main">Skip to content</a>
    <aside ref={mobileNavRef} className="product-sidebar" id="workspace-navigation" role={mobileNav ? "dialog" : undefined} aria-modal={mobileNav ? true : undefined} aria-label={mobileNav ? "Workspace navigation menu" : undefined}>
      <div className="sidebar-brand"><Link href="/" aria-label="FlowPilot overview"><Brand /></Link><button type="button" className="shell-icon desktop-toggle" onClick={() => setCollapsed(!collapsed)} aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}>{collapsed ? <PanelLeftOpen size={17} /> : <PanelLeftClose size={17} />}</button><button type="button" ref={mobileCloseRef} className="shell-icon mobile-toggle" onClick={() => { setMobileNav(false); mobileToggleRef.current?.focus(); }} aria-label="Close workspace menu"><X size={20} /></button></div>
      <div className="workspace-switch"><span className="workspace-avatar" aria-hidden="true">{current?.name.slice(0, 1).toUpperCase() ?? "W"}</span>
        <div><label htmlFor="workspace-switcher">Workspace</label><select id="workspace-switcher" value={current?.id ?? ""} onChange={(event) => { const value = event.target.value; if (value === "new") { if (canLeave()) { setMobileNav(false); setDialog("create"); } } else switchTo(value); }}>{!current && <option value="">Choose workspace</option>}{available.map((workspace) => <option key={workspace.id} value={workspace.id}>{workspace.name}</option>)}<option value="new">+ New workspace</option></select></div><ChevronDown aria-hidden="true" size={15} />
      </div>
      {current && <nav className="product-nav" aria-label="Workspace navigation">{["Workspace", "Manage"].map((group) => <div className="nav-group" key={group}><span className="nav-label">{group}</span>{links.filter((item) => item.group === group).map(({ href, icon: Icon, name }) => <Link key={href} href={href} aria-label={name} aria-current={active?.href === href ? "page" : undefined} title={collapsed ? name : undefined}><Icon aria-hidden="true" size={17} /><span>{name}</span></Link>)}</div>)}</nav>}
      <div className="side-bottom">
        <button className="side-help" onClick={() => setDialog("help")} title="Help and documentation"><CircleHelp size={17} /><span>Help & documentation</span></button>
        <details className="account-menu"><summary><span className="account-avatar" aria-hidden="true">{account.email.slice(0, 1).toUpperCase()}</span><span className="account-ident"><strong>{account.email.split("@")[0]}</strong><small>{current?.role ?? "Account"}</small></span><span className="sr-only">Account menu</span><ChevronDown aria-hidden="true" size={15} /></summary>
          <div className="account-popover"><strong>{account.email}</strong><button className="button quiet" onClick={toggleTheme}>{dark ? <Sun size={16} /> : <Moon size={16} />}{dark ? "Use light theme" : "Use dark theme"}</button><button className="button quiet" onClick={() => { if (canLeave()) { setMobileNav(false); onAcceptInvite(); } }}><UserRoundPlus size={16} /> Accept invitation</button><button className="button quiet" onClick={() => { if (canLeave()) { setMobileNav(false); onLogout(); } }}><LogOut size={16} /> Sign out</button></div>
        </details>
      </div>
    </aside>
    <div className="product-main">
      <header className="product-topbar">
        <div className="topbar-location"><button ref={mobileToggleRef} className="shell-icon mobile-toggle" type="button" aria-label={mobileNav ? "Close navigation" : "Open navigation"} aria-expanded={mobileNav} aria-controls="workspace-navigation" onClick={() => setMobileNav(!mobileNav)}>{mobileNav ? <X size={21} /> : <Menu size={21} />}</button>
          <nav aria-label="Breadcrumb" className="product-breadcrumb"><span>{current?.name ?? "FlowPilot"}</span><ChevronRight aria-hidden="true" size={13} /><strong>{active?.name ?? "Workspace"}</strong>{id && <><ChevronRight aria-hidden="true" size={13} /><span>{id === "new" ? "New" : "Details"}</span></>}</nav></div>
        <div className="topbar-actions"><button className="command-trigger" aria-keyshortcuts="Control+K Meta+K" onClick={() => { setSearch(""); setDialog("search"); }}><Search size={16} /> <span>Quick navigation</span><kbd>Ctrl K</kbd></button><button className="shell-icon theme-toggle" onClick={toggleTheme} aria-label={dark ? "Use light theme" : "Use dark theme"} title={dark ? "Use light theme" : "Use dark theme"}>{dark ? <Sun size={18} /> : <Moon size={18} />}</button></div>
      </header>
      <main id="workspace-main" tabIndex={-1} className="product-main-content">
        <Failure error={logoutError || workspaces.error} retry={workspaces.isError ? () => void workspaces.refetch() : undefined} />
        {workspaces.isPending && <div className="product-page"><Load>Loading workspaces…</Load></div>}
        {workspaces.data && !current && <div className="product-page first-workspace"><State icon={<WorkflowIcon size={27} />} title="Create your first workspace" description="Keep your workflows, files, and team together in one place."><button className="button primary" onClick={() => setDialog("create")}><Plus size={17} /> Create workspace</button></State></div>}
        {current && <WorkspaceRoute key={`${current.id}:${path}`} workspace={current} section={section} id={id} onDirty={setDirty} account={account} reset={onReset} />}
      </main>
    </div>
    {dialog === "create" && <CreateWorkspaceDialog onCreate={add} onClose={() => setDialog(null)} />}
    {dialog === "search" && <WorkspaceDialog title="Quick navigation" onClose={() => setDialog(null)}><label className="search-field"><Search size={17} /><input autoFocus data-dialog-initial-focus aria-label="Find a page" placeholder="Find a page…" value={search} onChange={(event) => setSearch(event.target.value)} onKeyDown={(event) => {
      if (event.key !== "Enter" || !commandLinks.length) return;
      const destination = commandLinks[0].href;
      if (destination === path) { setDialog(null); return; }
      if (canLeave()) { setDialog(null); setDirty(false); router.push(destination); }
    }} /></label><nav className="command-list" aria-label="Search results">{commandLinks.map(({ href, name, icon: Icon }) => <Link key={href} href={href} onClick={() => setDialog(null)}><Icon size={17} />{name}<ChevronRight size={15} /></Link>)}
      {!commandLinks.length && <p>No pages match your search.</p>}</nav></WorkspaceDialog>}
    {dialog === "help" && <WorkspaceDialog title="Help and documentation" onClose={() => setDialog(null)}><div className="help-guide">
      <details open><summary>Start with a business task</summary><p>Open Templates, choose a task and use a sample file or upload your own. Select Run automation. The result page shows completed steps and any downloadable output.</p><Link className="button secondary" href="/templates" onClick={() => setDialog(null)}>Browse templates</Link></details>
      <details><summary>Understand workflows and schedules</summary><p>A workflow connects a trigger to one or more steps. Save and publish changes to run the new version. Scheduled runs use the published version and its configured time zone.</p><Link className="button secondary" href="/workflows" onClick={() => setDialog(null)}>Open workflows</Link></details>
      <details><summary>File formats, upload limits and retention</summary><p>Files accepts CSV, XLSX, PDF and EML. The upload panel shows the limit for this installation. The file list shows expiration dates. Very large tables may need to be processed in sections.</p><Link className="button secondary" href="/files" onClick={() => setDialog(null)}>View workspace files</Link></details>
      <details><summary>Configure an integration</summary><p>Use the integration directory to check requirements. Workspace administrators can create credentials. External connections must be allowed by the installation, and scanned PDFs require the optional local OCR service.</p><Link className="button secondary" href="/integrations" onClick={() => setDialog(null)}>View integrations</Link></details>
      <details><summary>Troubleshoot a failed run</summary><p>Open the execution and expand the failed step. Review its input file or connection, correct the problem, and start a new run. Replaying a run can repeat external actions.</p><Link className="button secondary" href="/executions" onClick={() => setDialog(null)}>Review executions</Link></details>
      <p>Use <kbd>Ctrl K</kbd> or <kbd>⌘ K</kbd> to jump to a page.</p>
    </div></WorkspaceDialog>}
  </div>;
}

function WorkspaceRoute({ workspace, section, id, onDirty, account, reset }: { workspace: Workspace; section: string; id?: string; onDirty: (value: boolean) => void; account: Account; reset: () => void }) {
  switch (section) {
    case "workflows": return id ? <EditorPage workspace={workspace} id={id} onDirty={onDirty} /> : <WorkflowList workspace={workspace} />;
    case "templates": return <Templates workspace={workspace} id={id} />;
    case "files": return <FilesPage workspace={workspace} />;
    case "data-studio": return <Studio workspace={workspace} />;
    case "executions": return id ? <ExecutionPage workspace={workspace} id={id} /> : <ExecutionList workspace={workspace} />;
    case "schedules": return <Schedules workspace={workspace} id={id} />;
    case "integrations": return <Integrations workspace={workspace} />;
    case "credentials": return <Credentials workspace={workspace} />;
    case "team": return <Team workspace={workspace} />;
    case "settings": return <Settings workspace={workspace} account={account} reset={reset} />;
    case "": return <Overview workspace={workspace} />;
    default: return <div className="product-page"><State icon={<Search size={23} />} title="This page could not be found"><Link className="button primary" href="/">Workspace overview</Link></State></div>;
  }
}
