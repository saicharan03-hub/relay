import { FormEvent, useEffect, useState } from "react";
import { api, ApiError } from "../../lib/api";
import { useRelay } from "../../state/RelayProvider";
import { FieldInputs, TypePicker, useJobFields } from "../../ui/JobFields";
import { Modal } from "../../ui/Modal";
import { Switch } from "../../ui/Switch";

const PRESETS: [string, string][] = [["Every minute", "* * * * *"], ["Every 15 minutes", "*/15 * * * *"], ["Weekdays at 09:00", "0 9 * * 1-5"], ["Every day at midnight", "0 0 * * *"]];
const UNITS = { seconds: 1, minutes: 60, hours: 3600 } as const;

export function NewScheduleModal({ onClose }: { onClose: () => void }) {
  const { types, toast, refreshSchedules } = useRelay();
  const f = useJobFields(types);
  const [name, setName] = useState("");
  const [mode, setMode] = useState<"interval" | "cron">("interval");
  const [amount, setAmount] = useState(30);
  const [unit, setUnit] = useState<keyof typeof UNITS>("seconds");
  const [cron, setCron] = useState("*/15 * * * *");
  const [overlap, setOverlap] = useState(false);
  const [preview, setPreview] = useState<{ ok: boolean; items: string[]; msg?: string }>({ ok: true, items: [] });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (mode !== "cron") return;
    const t = window.setTimeout(() => {
      api.cronPreview(cron).then((r) => setPreview({ ok: true, items: r.next })).catch((e) => setPreview({ ok: false, items: [], msg: e instanceof ApiError ? e.message : "Cannot check" }));
    }, 250);
    return () => window.clearTimeout(t);
  }, [cron, mode]);

  const seconds = amount * UNITS[unit];
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!f.spec) return;
    setBusy(true); setError("");
    try {
      await api.createSchedule({
        name: name.trim() || `${f.spec.title} schedule`, type: f.spec.name, payload: f.payload(), priority: 5, max_attempts: 3,
        interval_seconds: mode === "interval" ? seconds : null, cron: mode === "cron" ? cron.trim() : null, allow_overlap: overlap,
      });
      toast("ok", "Schedule created"); refreshSchedules(); onClose();
    } catch (err) { setError(err instanceof ApiError ? err.message : "Cannot reach the server"); } finally { setBusy(false); }
  };

  return (
    <Modal title="New schedule" subtitle="Run the same job again and again, hands-free." onClose={onClose} wide>
      <form className="form" onSubmit={submit}>
        <label>Name<input value={name} onChange={(e) => setName(e.target.value)} maxLength={80} placeholder="Nightly report" /></label>
        <TypePicker types={types} value={f.typeName} onChange={f.setTypeName} />
        <FieldInputs spec={f.spec} values={f.values} setValues={f.setValues} />
        <div className="seg small" role="tablist" aria-label="Schedule kind">
          <button type="button" role="tab" aria-selected={mode === "interval"} className={mode === "interval" ? "on" : ""} onClick={() => setMode("interval")}>Every so often</button>
          <button type="button" role="tab" aria-selected={mode === "cron"} className={mode === "cron" ? "on" : ""} onClick={() => setMode("cron")}>Cron timetable</button>
        </div>
        {mode === "interval" ? (
          <div className="interval"><span>Run every</span>
            <input type="number" min={1} value={amount} onChange={(e) => setAmount(Math.max(1, Number(e.target.value)))} aria-label="Amount" />
            <select value={unit} onChange={(e) => setUnit(e.target.value as keyof typeof UNITS)} aria-label="Unit">{Object.keys(UNITS).map((u) => <option key={u}>{u}</option>)}</select>
            {seconds < 5 && <small className="bad">At least 5 seconds.</small>}
          </div>
        ) : (
          <div className="cron">
            <div className="presets">{PRESETS.map(([l, c]) => <button type="button" key={c} className={cron === c ? "on" : ""} onClick={() => setCron(c)}>{l}</button>)}</div>
            <label>Cron expression <small>minute hour day-of-month month day-of-week, in UTC</small>
              <input value={cron} onChange={(e) => setCron(e.target.value)} spellCheck={false} className="code" /></label>
            <p className={`cron-preview ${preview.ok ? "" : "bad"}`}>
              {preview.ok ? (preview.items.length ? <>Next runs in your time zone: {preview.items.map((t) => `${new Date(t).toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" })} ${new Date(t).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hour12: false })}`).join(" · ")}</> : "Checking…") : preview.msg}
            </p>
          </div>
        )}
        <div className="row-switch"><div><b>Allow overlapping runs</b><span>Off: a run is skipped while the previous one is still unfinished.</span></div><Switch checked={overlap} onChange={setOverlap} label="Allow overlapping runs" /></div>
        {error && <div className="form-error" role="alert">{error}</div>}
        <div className="form-foot"><button type="button" className="btn" onClick={onClose}>Cancel</button>
          <button className="btn primary" disabled={busy || !f.spec || (mode === "interval" && seconds < 5) || (mode === "cron" && !preview.ok)}>{busy ? "Saving…" : "Create schedule"}</button></div>
      </form>
    </Modal>
  );
}
