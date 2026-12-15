import { useEffect, useState } from "react";
import { api } from "../../lib/api";
import { clock, ms, shortId } from "../../lib/format";
import type { Job } from "../../lib/types";
import { useRelay } from "../../state/RelayProvider";
import { Icon } from "../../ui/Icon";
import { Modal } from "../../ui/Modal";
import { StatusBadge } from "../../ui/StatusBadge";

function Upstream({ id }: { id: string }) {
  const { openJob, typeTitle, openVersion } = useRelay();
  const [job, setJob] = useState<Job | null>(null);
  useEffect(() => { api.job(id).then(setJob).catch(() => setJob(null)); }, [id, openVersion]);
  return (
    <button className="upstream" onClick={() => openJob(id)}>
      {job ? <StatusBadge status={job.status} compact /> : <i className="dot" />}
      <b>{job ? typeTitle(job.type) : "Job"}</b><em>{shortId(id)}</em>
    </button>
  );
}

export function JobDrawer() {
  const { openId, openJob, openVersion, typeTitle, cancel, retry } = useRelay();
  const [job, setJob] = useState<Job | null>(null);
  const [missing, setMissing] = useState(false);
  useEffect(() => { setJob(null); setMissing(false); }, [openId]);
  useEffect(() => {
    if (!openId) return;
    let alive = true;
    api.job(openId).then((j) => alive && (setJob(j), setMissing(false))).catch(() => alive && setMissing(true));
    return () => { alive = false; };
  }, [openId, openVersion]);
  if (!openId) return null;

  const active = job && ["waiting", "queued", "retrying", "running"].includes(job.status);
  return (
    <Modal side title={job ? typeTitle(job.type) : "Job"} subtitle={openId} onClose={() => openJob(null)}>
      {missing && <p className="empty">This job no longer exists. It may have been cleared.</p>}
      {!job && !missing && <div className="skeleton" style={{ height: 120 }} />}
      {job && (
        <div className="drawer-body">
          <div className="facts">
            <div><span>Status</span><StatusBadge status={job.status} /></div>
            <div><span>Attempt</span><b>{job.attempts} of {job.max_attempts}</b></div>
            <div><span>Priority</span><b>{job.priority}</b></div>
            <div><span>Run time</span><b>{ms(job.duration_ms)}</b></div>
            <div><span>Worker</span><b>{job.worker ?? "–"}</b></div>
          </div>
          <div className="btns">
            {active && !job.cancel_requested && <button className="btn" onClick={() => cancel(job.id)}><Icon name="stop" size={14} />Cancel job</button>}
            {job.cancel_requested && job.status === "running" && <span className="note">Stopping at the next checkpoint…</span>}
            {(job.status === "dead" || job.status === "cancelled") && <button className="btn primary" onClick={() => retry(job.id)}><Icon name="retry" size={14} />Retry job</button>}
          </div>
          {job.depends_on.length > 0 && (
            <section><h3>Waits for</h3><div className="upstreams">{job.depends_on.map((d) => <Upstream key={d} id={d} />)}</div></section>
          )}
          {job.error && <div className="errbox"><b>Last error</b><code>{job.error}</code></div>}
          <section><h3>Payload</h3><pre>{JSON.stringify(job.payload, null, 2)}</pre></section>
          {job.result && <section><h3>Result</h3><pre>{JSON.stringify(job.result, null, 2)}</pre></section>}
          <section>
            <h3>Timeline</h3>
            <ol className="timeline">
              {(job.events ?? []).map((e, i) => (
                <li key={i} className={`ev ev-${e.kind}`} style={{ ["--n" as string]: i }}>
                  <i /><div><b>{e.kind.replace("_", " ")}</b><span>{e.message}</span></div><time>{clock(e.at)}</time>
                </li>
              ))}
            </ol>
          </section>
        </div>
      )}
    </Modal>
  );
}
