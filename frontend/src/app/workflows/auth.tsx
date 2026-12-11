"use client";

import { ArrowLeft, Waypoints, KeyRound, LogIn, UserRoundPlus } from "lucide-react";
import { useState, type FormEvent } from "react";
import { accountApi, type Account } from "./api";

export type AuthMode = "login" | "bootstrap" | "reset-request" | "reset" | "invite";
export interface AuthLink { mode: "reset" | "invite"; token: string }

export function captureAuthLink(): AuthLink | null {
  if (typeof window === "undefined") return null;
  const params = new URLSearchParams(window.location.search);
  const invite = params.get("invite");
  const reset = params.get("reset");
  return invite ? { mode: "invite", token: invite } : reset ? { mode: "reset", token: reset } : null;
}

export function clearAuthLink() {
  const url = new URL(window.location.href);
  if (!url.searchParams.has("invite") && !url.searchParams.has("reset")) return;
  url.searchParams.delete("invite");
  url.searchParams.delete("reset");
  window.history.replaceState(window.history.state, "", url);
}

export function Brand() {
  return <div className="brand"><span className="brand-mark"><Waypoints size={23} /></span><span>FlowPilot</span></div>;
}

const text = {
  login: { title: "Sign in", button: "Sign in", icon: LogIn },
  bootstrap: { title: "Set up FlowPilot", button: "Create administrator", icon: UserRoundPlus },
  "reset-request": { title: "Reset your password", button: "Send reset link", icon: KeyRound },
  reset: { title: "Choose a new password", button: "Reset password", icon: KeyRound },
  invite: { title: "Accept workspace invitation", button: "Accept invitation", icon: UserRoundPlus },
} satisfies Record<AuthMode, { title: string; button: string; icon: typeof LogIn }>;

export function AuthPanel({
  link, account, initialMode, onAccount, onAccepted, onCancel, onSignOut,
}: {
  link: AuthLink | null;
  initialMode?: AuthMode;
  account: Account | null;
  onAccount: (account: Account | null) => void;
  onAccepted: (account: Account) => void;
  onCancel: () => void;
  onSignOut: () => Promise<void>;
}) {
  const [mode, setMode] = useState<AuthMode>(link?.mode ?? initialMode ?? "login");
  const [email, setEmail] = useState(initialMode === "reset-request" ? account?.email ?? "" : "");
  const [password, setPassword] = useState("");
  const [token, setToken] = useState(link?.token ?? "");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const config = text[mode];
  const Icon = config.icon;
  const needsEmail = mode === "login" || mode === "bootstrap" || mode === "reset-request";
  const needsPassword = mode !== "reset-request" && (mode !== "invite" || !account);
  const needsToken = mode === "bootstrap" || mode === "reset" || mode === "invite";

  function choose(next: AuthMode) {
    setMode(next);
    setPassword("");
    setToken("");
    setError("");
    setNotice("");
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setNotice("");
    try {
      if (mode === "login") {
        const signedIn = await accountApi.login(email.trim(), password);
        if (link?.mode === "invite") {
          choose("invite");
          setToken(link.token);
        }
        onAccount(signedIn);
      }
      if (mode === "bootstrap") onAccount(await accountApi.bootstrap(email.trim(), password, token.trim()));
      if (mode === "invite") onAccepted(await accountApi.acceptInvitation(token.trim(), password || undefined));
      if (mode === "reset-request") {
        await accountApi.requestReset(email.trim());
        setNotice("If this address has an account, you’ll receive a password reset link.");
      }
      if (mode === "reset") {
        await accountApi.resetPassword(token.trim(), password);
        onAccount(null);
        choose("login");
        setNotice("Password updated. Sign in with your new password.");
        onCancel();
      }
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "The request could not be completed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="auth-shell">
      <div className="auth-content">
        <Brand />
        <section className="auth-card">
          <div><h1>{config.title}</h1><p className="auth-description">{mode === "login" ? "Sign in to manage your business automations." : mode === "bootstrap" ? "Use the setup token from your installation to create its first account." : mode === "invite" ? "Use your invitation to join a FlowPilot workspace." : "Recover access to your FlowPilot account."}</p></div>
          {mode === "invite" && account && <p className="muted">Signed in as {account.email}.</p>}
          <form onSubmit={submit}>
            {needsEmail && <label className="field">Email<input type="email" autoComplete="email" value={email} onChange={(event) => setEmail(event.target.value)} required disabled={busy} /></label>}
            {needsToken && (!link?.token || mode !== link.mode) && (
              <label className="field">{mode === "bootstrap" ? "Setup token" : mode === "invite" ? "Invitation token" : "Password reset token"}<input type="password" autoComplete="off" value={token} onChange={(event) => setToken(event.target.value)} required disabled={busy} /></label>
            )}
            {needsPassword && (
              <label className="field">{mode === "reset" ? "New password" : "Password"}<input type="password" autoComplete={mode === "login" ? "current-password" : "new-password"} value={password} onChange={(event) => setPassword(event.target.value)} required minLength={mode === "login" ? undefined : 12} disabled={busy} /></label>
            )}
            {error && <div className="notice failure" role="alert">{error}</div>}
            {notice && <div className="notice info" role="status">{notice}</div>}
            <button className="button primary" disabled={busy}><Icon size={16} /> {busy ? "Working…" : config.button}</button>
          </form>
          {mode === "login" ? (
            <nav aria-label="Account actions" className="auth-actions">
              <button className="button quiet" onClick={() => choose("reset-request")}>Forgot password?</button>
              <button className="button quiet" onClick={() => choose("invite")}>Enter an invitation</button>
              <button className="button quiet" onClick={() => choose("bootstrap")}>First-time setup</button>
            </nav>
          ) : (
            <div className="auth-actions">
              <button className="button quiet" disabled={busy} onClick={() => { choose("login"); onCancel(); }}><ArrowLeft size={15} /> {account ? "Back to workspace" : "Back to sign in"}</button>
              {mode === "invite" && !account && link && <button className="button quiet" disabled={busy} onClick={() => choose("login")}>Sign in with an existing account</button>}
              {mode === "invite" && account && <button className="button quiet" disabled={busy} onClick={() => {
                setBusy(true);
                onSignOut().catch((failure: unknown) => setError(failure instanceof Error ? failure.message : "Could not sign out.")).finally(() => setBusy(false));
              }}>Use another account</button>}
            </div>
          )}
        </section>
      </div>
    </main>
  );
}
