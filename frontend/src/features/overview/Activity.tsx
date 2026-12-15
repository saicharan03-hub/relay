import { STATUS_LABEL } from "../../lib/status";
import { ago, shortId } from "../../lib/format";
import { useNow } from "../../lib/useNow";
import { useRelay } from "../../state/RelayProvider";

export function Activity() {
  const { activity, typeTitle, openJob } = useRelay();
  const now = useNow(2000);
  return (
    <section className="panel activity">
      <header><h2>Live activity</h2><span>newest first</span></header>
      {activity.length === 0 ? <p className="empty">Nothing yet. Submit a job or run a demo and it shows up here the instant it moves.</p> : (
        <ol>
          {activity.map((a) => (
            <li key={a.id}>
              <button onClick={() => openJob(a.job.id)}>
                <i className={`dot s-${a.to}`} />
                <span><b>{typeTitle(a.job.type)}</b> <em>{shortId(a.job.id)}</em><br />
                  {a.from ? `${STATUS_LABEL[a.from]} → ` : "Submitted → "}<strong>{STATUS_LABEL[a.to]}</strong></span>
                <time>{ago(new Date(a.at).toISOString(), now)}</time>
              </button>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
