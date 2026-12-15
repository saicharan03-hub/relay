import { ms } from "../../lib/format";
import { CountUp } from "../../ui/CountUp";
import { useRelay } from "../../state/RelayProvider";

export function Stats() {
  const { metrics: m } = useRelay();
  const lat = m?.latency_ms;
  return (
    <section className="stats" aria-label="Key numbers">
      <div><span>Success rate</span><b><CountUp value={m?.success_rate} decimals={m?.success_rate === 100 ? 0 : 1} suffix="%" /></b><small>of finished jobs</small></div>
      <div><span>Throughput</span><b><CountUp value={m?.throughput_per_min} decimals={1} /></b><small>jobs per minute</small></div>
      <div><span>Typical run</span><b>{ms(lat?.p50)}</b><small>p95 {ms(lat?.p95)} · p99 {ms(lat?.p99)}</small></div>
      <div><span>Workers</span><b>{m?.pool.embedded ? `${m.pool.busy}/${m.pool.workers}` : "external"}</b>
        <small>{m ? `${m.pool.database === "postgresql" ? "PostgreSQL" : "SQLite"} · ${m.connections} live ${m.connections === 1 ? "tab" : "tabs"}` : "–"}</small></div>
    </section>
  );
}
