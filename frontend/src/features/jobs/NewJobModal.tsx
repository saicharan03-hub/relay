import { FormEvent, useMemo, useState } from "react";
import { ApiError } from "../../lib/api";
import { shortId } from "../../lib/format";
import { useRelay } from "../../state/RelayProvider";
import { FieldInputs, TypePicker, useJobFields } from "../../ui/JobFields";
import { Modal } from "../../ui/Modal";
import { StatusBadge } from "../../ui/StatusBadge";

export function NewJobModal() {
  const { newJobOpen, setNewJobOpen, types, typeTitle, jobs, running, recent, createJob, toast } = useRelay();
  const f = useJobFields(types);
  const [priority, setPriority] = useState(5);
  const [attempts, setAttempts] = useState(3);
  const [delay, setDelay] = useState(0);
  const [after, setAfter] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  // jobs that have not finished yet are the useful ones to chain after
  const candidates = useMemo(() => {
    const seen = new Map<string, (typeof jobs)[number]>();
    [...running, ...recent, ...jobs].forEach((j) => seen.set(j.id, j));
    return [...seen.values()].filter((j) => ["waiting", "queued", "running", "retrying"].includes(j.status)).slice(0, 30);
  }, [jobs, running, recent]);

  if (!newJobOpen) return null;
  const close = () => setNewJobOpen(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!f.spec) return;
    setBusy(true); setError("");
    try {
      const job = await createJob({ type: f.spec.name, payload: f.payload(), priority, max_attempts: attempts, delay_seconds: delay, depends_on: after });
      toast("ok", job.status === "waiting" ? `${f.spec.title} is waiting for ${after.length} job${after.length > 1 ? "s" : ""}` : `${f.spec.title} queued`);
      close(); setAfter([]);
    } catch (err) {
      setError(err instanceof ApiError ? (err.status === 429 ? `Rate limited. Try again in ${err.retryAfter ?? 1}s.` : err.message) : "Cannot reach the server");
    } finally { setBusy(false); }
  };

  return (
    <Modal title="New job" subtitle="Pick what to run, then how urgent it is." onClose={close} wide>
      <form onSubmit={submit} className="form">
        <TypePicker types={types} value={f.typeName} onChange={f.setTypeName} />
        <FieldInputs spec={f.spec} values={f.values} setValues={f.setValues} />
        <div className="opts">
          <label><span className="lbl">Priority <b className="val">{priority}</b></span>
            <input type="range" min={1} max={10} value={priority} onChange={(e) => setPriority(Number(e.target.value))} />
            <small>Higher priorities are picked first.</small>
          </label>
          <label>Attempts<input type="number" min={1} max={8} value={attempts} onChange={(e) => setAttempts(Number(e.target.value))} /><small>Retries use backoff.</small></label>
          <label>Start after (s)<input type="number" min={0} max={3600} value={delay} onChange={(e) => setDelay(Number(e.target.value))} /><small>0 means as soon as possible.</small></label>
        </div>
        {candidates.length > 0 && (
          <fieldset className="after">
            <legend>Run after these jobs succeed <small>(optional, makes a chain)</small></legend>
            <div className="after-list">
              {candidates.map((j) => (
                <label key={j.id} className={after.includes(j.id) ? "on" : ""}>
                  <input type="checkbox" checked={after.includes(j.id)} onChange={() => setAfter(after.includes(j.id) ? after.filter((x) => x !== j.id) : [...after, j.id])} />
                  <StatusBadge status={j.status} compact /><b>{typeTitle(j.type)}</b><em>{shortId(j.id)}</em>
                </label>
              ))}
            </div>
          </fieldset>
        )}
        {error && <div className="form-error" role="alert">{error}</div>}
        <div className="form-foot"><button type="button" className="btn" onClick={close}>Cancel</button><button className="btn primary" disabled={busy || !f.spec}>{busy ? "Queuing…" : "Queue job"}</button></div>
      </form>
    </Modal>
  );
}
