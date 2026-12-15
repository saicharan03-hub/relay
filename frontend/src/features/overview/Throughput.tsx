import { useState } from "react";
import { useRelay } from "../../state/RelayProvider";

export function Throughput() {
  const { metrics } = useRelay();
  const [hover, setHover] = useState<number | null>(null);
  const series = metrics?.series ?? [];
  const max = Math.max(3, ...series.map((p) => p.succeeded + p.failed));
  const t = (i: number) => new Date(series[i].t).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  const h = hover != null ? series[hover] : null;
  const done = series.reduce((a, p) => a + p.succeeded, 0), bad = series.reduce((a, p) => a + p.failed, 0);
  return (
    <section className="panel chart">
      <header>
        <h2>Finished per minute</h2>
        <span>{h ? `${t(hover!)}: ${h.succeeded} succeeded, ${h.failed} dead-lettered` : `last ${metrics?.window_minutes ?? 30} minutes`}</span>
      </header>
      {!metrics ? <div className="skeleton" style={{ height: 150 }} /> : (
        <div role="img" aria-label={`${done} jobs succeeded and ${bad} failed in the last ${metrics.window_minutes} minutes`} className="bars" onMouseLeave={() => setHover(null)}>
          <span className="ymax">{max}</span>
          {series.map((p, i) => (
            <div key={p.t} className={`bar ${hover === i ? "on" : ""}`} onMouseEnter={() => setHover(i)}>
              <i className="ok" style={{ height: `${(p.succeeded / max) * 100}%`, minHeight: p.succeeded ? 4 : 0 }} />
              <i className="bad" style={{ height: `${(p.failed / max) * 100}%`, minHeight: p.failed ? 4 : 0 }} />
            </div>
          ))}
        </div>
      )}
      {series.length > 0 && <footer><span>{t(0)}</span><span>{t(Math.floor(series.length / 2))}</span><span>{t(series.length - 1)}</span></footer>}
    </section>
  );
}
