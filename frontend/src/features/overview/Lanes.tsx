import { useNow } from "../../lib/useNow";
import type { Job } from "../../lib/types";
import { useRelay } from "../../state/RelayProvider";
import { ms } from "../../lib/format";

function Lane({ n, job, now }: { n: number; job?: Job; now: number }) {
  const { typeTitle, openJob } = useRelay();
  if (!job) return <li className="lane idle"><span className="lane-no">{n}</span><span className="lane-idle">Free</span></li>;
  const elapsed = job.started_at ? now - new Date(job.started_at).getTime() : 0;
  const known = job.type === "sleep" && typeof job.payload.seconds === "number" ? Math.min(1, elapsed / ((job.payload.seconds as number) * 1000)) : null;
  return (
    <li className="lane busy">
      <span className="lane-no">{n}</span>
      <button className="lane-main" onClick={() => openJob(job.id)}>
        <span className="lane-title"><b>{typeTitle(job.type)}</b><em>{job.worker?.split("-").pop()}</em>
          {job.attempts > 1 && <em className="retry">attempt {job.attempts}</em>}</span>
        <span className="track" role="progressbar" aria-label="Running">
          <i className={known === null ? "runner" : "fill"} style={known === null ? undefined : { width: `${known * 100}%` }} />
        </span>
      </button>
      <span className="lane-time">{ms(elapsed)}</span>
    </li>
  );
}

export function Lanes() {
  const { running, metrics } = useRelay();
  const now = useNow(200);
  const total = metrics?.pool.embedded ? Math.max(metrics.pool.workers, running.length) : Math.max(4, running.length);
  const sorted = [...running].sort((a, b) => (a.worker ?? "").localeCompare(b.worker ?? ""));
  return (
    <section className="panel lanes">
      <header><h2>On the track</h2><span>{running.length} of {total} lanes in use</span></header>
      <ol>{Array.from({ length: total }, (_, i) => <Lane key={sorted[i]?.id ?? `idle-${i}`} n={i + 1} job={sorted[i]} now={now} />)}</ol>
    </section>
  );
}
