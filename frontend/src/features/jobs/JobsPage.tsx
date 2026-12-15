import { useEffect, useRef, useState } from "react";
import { ago, ms, shortId } from "../../lib/format";
import { STATUS_LABEL } from "../../lib/status";
import { FINAL, STATUSES } from "../../lib/types";
import type { Job } from "../../lib/types";
import { useNow } from "../../lib/useNow";
import { useRelay } from "../../state/RelayProvider";
import { Icon } from "../../ui/Icon";
import { StatusBadge } from "../../ui/StatusBadge";

function Row({ job, now }: { job: Job; now: number }) {
  const { typeTitle, openJob, cancel, retry } = useRelay();
  const [flash, setFlash] = useState(false);
  const prev = useRef(job.status);
  useEffect(() => {
    if (prev.current !== job.status) { prev.current = job.status; setFlash(true); const t = window.setTimeout(() => setFlash(false), 1100); return () => window.clearTimeout(t); }
  }, [job.status]);
  const live = !FINAL.includes(job.status);
  return (
    <tr className={flash ? "flash" : ""} onClick={() => openJob(job.id)}>
      <td><span key={job.status} className="pop"><StatusBadge status={job.status} /></span></td>
      <td>
        <div className="job-name">
          <b>{typeTitle(job.type)}</b>
          {job.depends_on.length > 0 && <span className="tag" title={`Waits for ${job.depends_on.length} job(s)`}><Icon name="link" size={12} />{job.depends_on.length}</span>}
          {job.schedule_id && <span className="tag" title="Created by a schedule"><Icon name="schedules" size={12} />schedule</span>}
        </div>
        <span className="id">{shortId(job.id)}</span>
      </td>
      <td className="num"><span className="prio" title={`Priority ${job.priority}`}>{Array.from({ length: 5 }, (_, i) => <i key={i} className={i < Math.ceil(job.priority / 2) ? "on" : ""} />)}</span></td>
      <td className="num">{job.attempts}/{job.max_attempts}</td>
      <td className="num">{ms(job.duration_ms)}</td>
      <td className="num muted">{ago(job.created_at, now)}</td>
      <td className="act" onClick={(e) => e.stopPropagation()}>
        {live && !job.cancel_requested && <button className="chip-btn" onClick={() => cancel(job.id)}><Icon name="stop" size={12} />Cancel</button>}
        {(job.status === "dead" || job.status === "cancelled") && <button className="chip-btn primary" onClick={() => retry(job.id)}><Icon name="retry" size={12} />Retry</button>}
      </td>
    </tr>
  );
}

export function JobsPage() {
  const { jobs, filter, setFilter, types, metrics, hasMore, loading, loadMore, clearFinished, setNewJobOpen } = useRelay();
  const now = useNow(1000);
  const [q, setQ] = useState(filter.q);
  useEffect(() => { const t = window.setTimeout(() => q !== filter.q && setFilter({ ...filter, q }), 300); return () => window.clearTimeout(t); }, [q]); // eslint-disable-line react-hooks/exhaustive-deps
  const counts = metrics?.counts;
  return (
    <div className="page">
      <header className="page-head">
        <div><h1>Jobs</h1><p>{metrics ? `${metrics.total} in total` : "Loading"}. Click a row for its full timeline.</p></div>
        <div className="head-actions">
          <button className="btn" onClick={clearFinished}><Icon name="trash" size={16} />Clear finished</button>
          <button className="btn primary" onClick={() => setNewJobOpen(true)}><Icon name="plus" size={16} />New job</button>
        </div>
      </header>
      <div className="filters">
        <div className="seg" role="tablist" aria-label="Filter by status">
          <button role="tab" aria-selected={!filter.status} className={!filter.status ? "on" : ""} onClick={() => setFilter({ ...filter, status: "" })}>All</button>
          {STATUSES.map((s) => (
            <button key={s} role="tab" aria-selected={filter.status === s} className={filter.status === s ? "on" : ""} onClick={() => setFilter({ ...filter, status: s })}>
              <i className={`dot s-${s}`} />{STATUS_LABEL[s]}{counts && counts[s] > 0 && <em>{counts[s]}</em>}
            </button>
          ))}
        </div>
        <div className="search"><Icon name="search" size={16} /><input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search id, type or error" aria-label="Search jobs" /></div>
        <select value={filter.type} onChange={(e) => setFilter({ ...filter, type: e.target.value })} aria-label="Filter by type">
          <option value="">All types</option>
          {types.filter((t) => t.name !== "noop").map((t) => <option key={t.name} value={t.name}>{t.title}</option>)}
        </select>
      </div>
      <section className="panel table-wrap">
        <table>
          <thead><tr><th>Status</th><th>Job</th><th className="num">Priority</th><th className="num">Attempts</th><th className="num">Run time</th><th className="num">Created</th><th /></tr></thead>
          <tbody>{jobs.map((j) => <Row key={j.id} job={j} now={now} />)}</tbody>
        </table>
        {jobs.length === 0 && !loading && (
          <div className="empty big"><b>No jobs match.</b><span>Change the filter, or start one with “New job”.</span></div>
        )}
        {hasMore && <div className="more"><button className="btn" onClick={loadMore} disabled={loading}>{loading ? "Loading…" : "Load more"}</button></div>}
      </section>
    </div>
  );
}
