import { useEffect, useRef, useState } from "react";
import { useRelay } from "../../state/RelayProvider";
import { Icon } from "../../ui/Icon";
import { Activity } from "./Activity";
import { Lanes } from "./Lanes";
import { RelayLine } from "./RelayLine";
import { Stats } from "./Stats";
import { Throughput } from "./Throughput";

function DemoMenu() {
  const { burst, pipeline } = useRelay();
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const close = (e: MouseEvent) => { if (!ref.current?.contains(e.target as Node)) setOpen(false); };
    window.addEventListener("mousedown", close);
    return () => window.removeEventListener("mousedown", close);
  }, []);
  return (
    <div className="menu" ref={ref}>
      <button className="btn" onClick={() => setOpen(!open)} aria-expanded={open}><Icon name="bolt" size={16} />Run a demo</button>
      {open && (
        <div className="menu-pop" role="menu">
          <button role="menuitem" onClick={() => { burst(); setOpen(false); }}><b>Burst of 12 jobs</b><span>A mix of types, priorities and a few that fail</span></button>
          <button role="menuitem" onClick={() => { pipeline(); setOpen(false); }}><b>Pipeline of 4 chained jobs</b><span>Fetch, then crunch and hash in parallel, then report</span></button>
        </div>
      )}
    </div>
  );
}

export function Overview() {
  const { metrics, setNewJobOpen } = useRelay();
  const m = metrics;
  const summary = !m ? "Connecting to the queue" : m.running + m.queue_depth + m.counts.waiting === 0
    ? "The track is clear. Submit a job to start a run." : `${m.running} running, ${m.queue_depth} in line${m.counts.waiting ? `, ${m.counts.waiting} waiting on other jobs` : ""}`;
  return (
    <div className="page overview">
      <header className="page-head">
        <div><h1>Overview</h1><p>{summary}</p></div>
        <div className="head-actions"><DemoMenu /><button className="btn primary" onClick={() => setNewJobOpen(true)}><Icon name="plus" size={16} />New job</button></div>
      </header>
      <section className="panel hero" aria-label="Job flow"><RelayLine /></section>
      <Stats />
      <Lanes />
      <div className="two-col"><Throughput /><Activity /></div>
    </div>
  );
}
