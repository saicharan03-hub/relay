import { FormEvent, useState } from "react";
import { api, ApiError, setToken } from "../../lib/api";
import type { User } from "../../lib/types";
import { Logo } from "../../ui/Logo";

const POINTS = [
  ["Priorities and delays", "Urgent jobs jump the line. Delayed ones wait for their time."],
  ["Retries that back off", "A failing job tries again later, then lands in a dead-letter list."],
  ["Chains and schedules", "Run a job after others succeed, or on a cron timetable."],
  ["Live, always", "Every state change reaches this screen the moment it happens."],
];

/** A decorative baton passing along a track: the one moving thing on this screen. */
function Track() {
  return (
    <svg className="auth-track" viewBox="0 0 520 120" aria-hidden="true">
      <path id="trk" d="M10 90 C 110 90, 130 30, 220 30 S 360 90, 430 70 S 500 30 512 30" />
      <circle r="6" className="b1"><animateMotion dur="5.5s" repeatCount="indefinite" rotate="auto"><mpath href="#trk" /></animateMotion></circle>
      <circle r="6" className="b2"><animateMotion dur="5.5s" begin="-2.7s" repeatCount="indefinite"><mpath href="#trk" /></animateMotion></circle>
      {[10, 220, 430, 512].map((x, i) => <circle key={x} cx={x} cy={[90, 30, 70, 30][i]} r="4.5" className="stop" />)}
    </svg>
  );
}

export function AuthScreen({ onAuth }: { onAuth: (token: string, user: User) => void }) {
  const [mode, setMode] = useState<"login" | "register">("register");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const run = async (fn: () => Promise<{ token: string; user: User }>) => {
    setBusy(true); setError("");
    try { const r = await fn(); setToken(r.token); onAuth(r.token, r.user); }
    catch (e) { setError(e instanceof ApiError ? e.message : "Cannot reach the server"); } finally { setBusy(false); }
  };
  const submit = (e: FormEvent) => { e.preventDefault(); run(() => (mode === "login" ? api.login(email, password) : api.register(email, password))); };
  const guest = () => run(() => api.register(`guest-${Math.random().toString(36).slice(2, 8)}@relay.dev`, crypto.randomUUID()));

  return (
    <div className="auth">
      <section className="auth-hero">
        <div className="brand"><Logo size={34} /><span>Relay</span></div>
        <h1>Hand work to a queue. Watch it get done.</h1>
        <p className="lead">Relay runs your background jobs reliably and shows every step as it happens.</p>
        <Track />
        <ul className="points">{POINTS.map(([t, d]) => <li key={t}><b>{t}</b><span>{d}</span></li>)}</ul>
      </section>
      <section className="auth-panel">
        <div className="auth-card">
          <div className="seg" role="tablist">
            <button role="tab" aria-selected={mode === "register"} className={mode === "register" ? "on" : ""} onClick={() => setMode("register")}>Create account</button>
            <button role="tab" aria-selected={mode === "login"} className={mode === "login" ? "on" : ""} onClick={() => setMode("login")}>Sign in</button>
          </div>
          <form onSubmit={submit}>
            <label>Email<input type="email" required autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="you@example.com" /></label>
            <label>Password<input type="password" required minLength={8} autoComplete={mode === "login" ? "current-password" : "new-password"} value={password} onChange={(e) => setPassword(e.target.value)} placeholder="At least 8 characters" /></label>
            {error && <div className="form-error" role="alert">{error}</div>}
            <button className="btn primary wide" disabled={busy}>{busy ? "One moment…" : mode === "login" ? "Sign in" : "Create account"}</button>
          </form>
          <div className="or"><span>or</span></div>
          <button className="btn wide" onClick={guest} disabled={busy}>Try it with a guest account</button>
        </div>
      </section>
    </div>
  );
}
