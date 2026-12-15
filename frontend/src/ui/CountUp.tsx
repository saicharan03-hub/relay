import { useEffect, useRef, useState } from "react";

const reduce = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

/** Counts from the previous value to the new one, and pulses once when it changes. */
export function CountUp({ value, ms = 650, decimals = 0, suffix = "" }: { value: number | null | undefined; ms?: number; decimals?: number; suffix?: string }) {
  const target = value ?? 0;
  const [shown, setShown] = useState(reduce() ? target : 0);
  const from = useRef(shown);
  const [pulse, setPulse] = useState(0);

  useEffect(() => {
    if (reduce()) { setShown(target); return; }
    const start = from.current, t0 = performance.now();
    let raf = 0;
    const tick = (now: number) => {
      const p = Math.min(1, (now - t0) / ms);
      const eased = 1 - Math.pow(1 - p, 3);
      const v = start + (target - start) * eased;
      from.current = v;
      setShown(v);
      if (p < 1) raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    if (start !== target) setPulse((n) => n + 1);
    return () => cancelAnimationFrame(raf);
  }, [target, ms]);

  if (value == null) return <span>–</span>;
  return <span key={pulse} className={pulse ? "tick" : undefined}>{shown.toFixed(decimals)}{suffix}</span>;
}
