import { useEffect, useState } from "react";
import { api } from "../../lib/api";
import { ago, every, until } from "../../lib/format";
import type { Schedule } from "../../lib/types";
import { useNow } from "../../lib/useNow";
import { useRelay } from "../../state/RelayProvider";
import { Icon } from "../../ui/Icon";
import { Switch } from "../../ui/Switch";
import { NewScheduleModal } from "./NewScheduleModal";

function Item({ s, now }: { s: Schedule; now: number }) {
  const { typeTitle, act, refreshSchedules, openJob, toast } = useRelay();
  const left = new Date(s.next_run_at).getTime() - now;
  const soon = s.enabled && left < 5000;
  return (
    <li className={`sched ${s.enabled ? "" : "paused"}`}>
      <div className="sched-main">
        <h3>{s.name}</h3>
        <p>{typeTitle(s.type)} · {s.kind === "cron" ? <code>{s.cron}</code> : every(s.interval_seconds ?? 0)}{s.allow_overlap ? " · may overlap" : ""}</p>
      </div>
      <div className="sched-next"><span>Next run</span><b className={soon ? "soon" : ""}>{s.enabled ? until(s.next_run_at, now) : "Paused"}</b></div>
      <div className="sched-last">
        <span>Last run</span>
        {s.last_job_id ? <button onClick={() => openJob(s.last_job_id)}>{ago(s.last_run_at, now)}</button> : <b>Never</b>}
        <small>{s.run_count} run{s.run_count === 1 ? "" : "s"}{s.skipped_count ? `, ${s.skipped_count} skipped` : ""}</small>
      </div>
      <div className="sched-actions">
        <button className="chip-btn" onClick={() => act(async () => { await api.runSchedule(s.id); toast("info", `Ran “${s.name}” now`); refreshSchedules(); })}><Icon name="play" size={12} />Run now</button>
        <button className="icon-btn" aria-label={`Delete ${s.name}`} onClick={() => act(async () => { await api.deleteSchedule(s.id); refreshSchedules(); }, "Schedule deleted")}><Icon name="trash" size={16} /></button>
        <Switch checked={s.enabled} label={`${s.enabled ? "Pause" : "Resume"} ${s.name}`} onChange={(v) => act(async () => { await api.setSchedule(s.id, { enabled: v }); refreshSchedules(); })} />
      </div>
    </li>
  );
}

export function SchedulesPage() {
  const { schedules, refreshSchedules } = useRelay();
  const [creating, setCreating] = useState(false);
  const now = useNow(1000);
  useEffect(() => { refreshSchedules(); const t = window.setInterval(refreshSchedules, 8000); return () => window.clearInterval(t); }, [refreshSchedules]);
  return (
    <div className="page">
      <header className="page-head">
        <div><h1>Schedules</h1><p>Jobs that start by themselves, on an interval or a cron timetable (UTC).</p></div>
        <div className="head-actions"><button className="btn primary" onClick={() => setCreating(true)}><Icon name="plus" size={16} />New schedule</button></div>
      </header>
      {schedules === null ? <div className="skeleton" style={{ height: 120 }} /> : schedules.length === 0 ? (
        <section className="panel empty big"><b>No schedules yet.</b><span>Create one to run a job every minute, every hour, or at 09:00 on weekdays.</span>
          <button className="btn primary" onClick={() => setCreating(true)}><Icon name="plus" size={16} />New schedule</button></section>
      ) : (
        <section className="panel"><ul className="sched-list">{schedules.map((s) => <Item key={s.id} s={s} now={now} />)}</ul></section>
      )}
      {creating && <NewScheduleModal onClose={() => setCreating(false)} />}
    </div>
  );
}
