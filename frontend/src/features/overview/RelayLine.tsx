import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { STATUS_HINT } from "../../lib/status";
import type { Metrics, Status, Transition } from "../../lib/types";
import { CountUp } from "../../ui/CountUp";
import { useRelay } from "../../state/RelayProvider";

type NodeKey = "origin" | "queued" | "running" | "succeeded" | "waiting" | "retrying" | "dead";
interface Pt { x: number; y: number }

/** Where each stage sits on the map: grid columns (8 across) and row. */
const LAYOUT: Record<NodeKey, { col: string; row: 1 | 2; label: string }> = {
  origin: { col: "1 / 3", row: 1, label: "Submitted" },
  queued: { col: "3 / 5", row: 1, label: "Queued" },
  running: { col: "5 / 7", row: 1, label: "Running" },
  succeeded: { col: "7 / 9", row: 1, label: "Succeeded" },
  waiting: { col: "2 / 4", row: 2, label: "Waiting" },
  retrying: { col: "4 / 6", row: 2, label: "Retrying" },
  dead: { col: "7 / 9", row: 2, label: "Dead-letter" },
};
const ORDER: NodeKey[] = ["origin", "queued", "running", "succeeded", "waiting", "retrying", "dead"];
const EDGES: [NodeKey, NodeKey][] = [
  ["origin", "queued"], ["origin", "waiting"], ["waiting", "queued"], ["queued", "running"],
  ["running", "succeeded"], ["running", "retrying"], ["retrying", "queued"], ["running", "dead"],
];
const COLOR: Record<NodeKey, string> = {
  origin: "var(--ink-3)", queued: "var(--s-queued)", running: "var(--s-running)", succeeded: "var(--s-succeeded)",
  waiting: "var(--s-waiting)", retrying: "var(--s-retrying)", dead: "var(--s-dead)",
};
const nodeOf = (s: Status | null): NodeKey => (s === null ? "origin" : s === "cancelled" ? "dead" : s);

/** Elbow curves between nodes on different rows, straight lines on the same row. */
function control(a: Pt, b: Pt): Pt | null {
  if (Math.abs(a.y - b.y) < 4) return null;
  return b.y > a.y ? { x: a.x, y: b.y } : { x: b.x, y: a.y };
}
function pathD(a: Pt, b: Pt): string {
  const c = control(a, b);
  return c ? `M${a.x} ${a.y} Q${c.x} ${c.y} ${b.x} ${b.y}` : `M${a.x} ${a.y} L${b.x} ${b.y}`;
}
function along(a: Pt, b: Pt, t: number): Pt {
  const c = control(a, b);
  if (!c) return { x: a.x + (b.x - a.x) * t, y: a.y + (b.y - a.y) * t };
  const u = 1 - t;
  return { x: u * u * a.x + 2 * u * t * c.x + t * t * b.x, y: u * u * a.y + 2 * u * t * c.y + t * t * b.y };
}

function countOf(m: Metrics | null, k: NodeKey): number | null {
  if (!m) return null;
  if (k === "origin") return m.total;
  if (k === "dead") return m.counts.dead + m.counts.cancelled;
  return m.counts[k];
}

const flightsMax = 36;

export function RelayLine() {
  const { metrics, onTransition } = useRelay();
  const wrap = useRef<HTMLDivElement>(null);
  const nodes = useRef<Partial<Record<NodeKey, HTMLElement | null>>>({});
  const [pos, setPos] = useState<Partial<Record<NodeKey, Pt>>>({});
  const live = useRef(0);
  const posRef = useRef(pos); posRef.current = pos;

  useLayoutEffect(() => {
    const measure = () => {
      const box = wrap.current?.getBoundingClientRect();
      if (!box) return;
      const next: Partial<Record<NodeKey, Pt>> = {};
      ORDER.forEach((k) => {
        const el = nodes.current[k]?.querySelector<HTMLElement>(".disc")?.getBoundingClientRect();
        if (el) next[k] = { x: el.left - box.left + el.width / 2, y: el.top - box.top + el.height / 2 };
      });
      setPos(next);
    };
    measure();
    const ro = new ResizeObserver(measure);
    if (wrap.current) ro.observe(wrap.current);
    return () => ro.disconnect();
  }, []);

  // A baton flies along the edge each time a job changes stage.
  useEffect(() => onTransition((t: Transition) => {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const from = nodeOf(t.from), to = nodeOf(t.to);
    const a = posRef.current[from], b = posRef.current[to], host = wrap.current;
    if (!a || !b || !host || from === to || live.current >= flightsMax) return;
    // an edge drawn the other way round (retrying -> running) still follows the drawn curve, reversed
    const reversed = !EDGES.some(([x, y]) => x === from && y === to) && EDGES.some(([x, y]) => x === to && y === from);
    const [p, q] = reversed ? [b, a] : [a, b];
    const dot = document.createElement("i");
    dot.className = "baton";
    dot.style.setProperty("--c", COLOR[to]);
    host.appendChild(dot);
    live.current += 1;
    const frames = Array.from({ length: 13 }, (_, i) => {
      const f = i / 12, pt = along(p, q, reversed ? 1 - f : f);
      return { transform: `translate(${pt.x - 6}px, ${pt.y - 6}px) scale(${Math.sin(f * Math.PI) * 1.25})`, opacity: 1 };   // grows out of one stage, shrinks into the next
    });
    const anim = dot.animate(frames, { duration: 760, easing: "cubic-bezier(.45,.05,.3,1)" });
    anim.onfinish = () => {
      dot.remove(); live.current -= 1;
      const n = nodes.current[to];
      if (n) { n.classList.remove("hit"); void n.offsetWidth; n.classList.add("hit"); }
    };
  }), [onTransition]);

  return (
    <div className="line" ref={wrap}>
      <svg className="edges" aria-hidden="true">
        {EDGES.map(([f, t], i) => pos[f] && pos[t] && (
          <path key={f + t} d={pathD(pos[f]!, pos[t]!)} pathLength={1} style={{ animationDelay: `${180 + i * 90}ms` }} />
        ))}
      </svg>
      {ORDER.map((k, i) => {
        const L = LAYOUT[k], n = countOf(metrics, k);
        const status = k === "origin" ? null : (k as Status);
        return (
          <div key={k} ref={(el) => { nodes.current[k] = el; }} className={`stage st-${k} ${n ? "has" : ""}`}
               style={{ gridColumn: L.col, gridRow: L.row, ["--i" as string]: i, ["--c" as string]: COLOR[k] }}
               title={status ? STATUS_HINT[status] : "Every job you have submitted"}>
            <div className="disc"><b><CountUp value={n} /></b></div>
            <span>{L.label}</span>
            {k === "dead" && metrics && metrics.counts.cancelled > 0 && <small>{metrics.counts.cancelled} cancelled</small>}
          </div>
        );
      })}
    </div>
  );
}
