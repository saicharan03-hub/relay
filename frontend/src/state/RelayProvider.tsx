import { createContext, ReactNode, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { api, ApiError } from "../lib/api";
import { FINAL } from "../lib/types";
import type { Job, JobInput, JobType, Metrics, Schedule, Status, Transition, User } from "../lib/types";
import { LiveState, useLive } from "./useLive";

export interface Filter { status: string; type: string; q: string }
export interface Toast { id: number; kind: "ok" | "error" | "info"; text: string }
export interface Activity { id: number; job: Job; from: Status | null; to: Status; at: number }

interface Store {
  user: User; logout: () => void; live: LiveState;
  types: JobType[]; typeTitle: (name: string) => string;
  metrics: Metrics | null;
  running: Job[];
  jobs: Job[]; filter: Filter; setFilter: (f: Filter) => void; hasMore: boolean; loading: boolean; loadMore: () => void;
  recent: Job[];
  activity: Activity[];
  schedules: Schedule[] | null; refreshSchedules: () => void;
  toasts: Toast[]; toast: (kind: Toast["kind"], text: string) => void; dismissToast: (id: number) => void;
  onTransition: (fn: (t: Transition) => void) => () => void;
  openId: string | null; openJob: (id: string | null) => void; openVersion: number;
  newJobOpen: boolean; setNewJobOpen: (v: boolean) => void;
  act: (fn: () => Promise<unknown>, ok?: string) => Promise<void>;
  createJob: (input: JobInput) => Promise<Job>;
  cancel: (id: string) => void; retry: (id: string) => void; clearFinished: () => void;
  burst: () => void; pipeline: () => void;
}

const Ctx = createContext<Store | null>(null);
export const useRelay = (): Store => {
  const s = useContext(Ctx);
  if (!s) throw new Error("useRelay must be used inside <RelayProvider>");
  return s;
};

function matches(j: Job, f: Filter): boolean {
  if (f.status && j.status !== f.status) return false;
  if (f.type && j.type !== f.type) return false;
  if (f.q && !(j.id.includes(f.q) || j.type.includes(f.q) || (j.error ?? "").includes(f.q))) return false;
  return true;
}

export function RelayProvider({ token, user, logout, children }: { token: string; user: User; logout: () => void; children: ReactNode }) {
  const [types, setTypes] = useState<JobType[]>([]);
  const [metrics, setMetrics] = useState<Metrics | null>(null);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [filter, setFilter] = useState<Filter>({ status: "", type: "", q: "" });
  const [running, setRunning] = useState<Job[]>([]);
  const [recent, setRecent] = useState<Job[]>([]);
  const [activity, setActivity] = useState<Activity[]>([]);
  const [schedules, setSchedules] = useState<Schedule[] | null>(null);
  const [toasts, setToasts] = useState<Toast[]>([]);
  const [openId, setOpenId] = useState<string | null>(null);
  const [openVersion, setOpenVersion] = useState(0);
  const [newJobOpen, setNewJobOpen] = useState(false);

  const filterRef = useRef(filter); filterRef.current = filter;
  const openRef = useRef(openId); openRef.current = openId;
  const seq = useRef(0);
  const lastStatus = useRef(new Map<string, Status>());          // id -> last status we saw, to detect transitions
  const listeners = useRef(new Set<(t: Transition) => void>());

  const toast = useCallback((kind: Toast["kind"], text: string) => {
    const id = ++seq.current;
    setToasts((t) => [...t.slice(-3), { id, kind, text }]);
    window.setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), 4200);
  }, []);
  const dismissToast = useCallback((id: number) => setToasts((t) => t.filter((x) => x.id !== id)), []);

  const remember = (list: Job[]) => list.forEach((j) => { if (!lastStatus.current.has(j.id)) lastStatus.current.set(j.id, j.status); });

  // ------------------------------------------------------------------ data loading
  const refreshMetrics = useCallback(() => api.metrics().then(setMetrics).catch(() => undefined), []);
  const metricsTimer = useRef<number>();
  const scheduleMetrics = useCallback(() => {                      // throttle: a burst of 50 events costs a few refreshes, not 50
    if (metricsTimer.current) return;
    metricsTimer.current = window.setTimeout(() => { metricsTimer.current = undefined; refreshMetrics(); }, 250);
  }, [refreshMetrics]);

  const refreshSchedules = useCallback(() => { api.schedules().then((r) => setSchedules(r.items)).catch(() => undefined); }, []);
  const schedTimer = useRef<number>();
  const scheduleSchedules = useCallback(() => {
    window.clearTimeout(schedTimer.current);
    schedTimer.current = window.setTimeout(refreshSchedules, 500);
  }, [refreshSchedules]);

  const loadJobs = useCallback(async (reset: boolean, from: string | null) => {
    setLoading(true);
    try {
      const f = filterRef.current;
      const page = await api.jobs({ status: f.status, type: f.type, q: f.q, cursor: reset ? null : from, limit: 25 });
      remember(page.items);
      setJobs((prev) => (reset ? page.items : [...prev, ...page.items.filter((i) => !prev.some((p) => p.id === i.id))]));
      setCursor(page.next_cursor);
    } catch (e) { if (e instanceof ApiError && e.status === 401) logout(); } finally { setLoading(false); }
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const loadSides = useCallback(() => {
    api.jobs({ status: "running", limit: 50 }).then((p) => { remember(p.items); setRunning(p.items); }).catch(() => undefined);
    api.jobs({ limit: 8 }).then((p) => { remember(p.items); setRecent(p.items); }).catch(() => undefined);
  }, []);

  useEffect(() => {
    api.jobTypes().then(setTypes).catch(() => undefined);
    refreshMetrics(); loadSides(); refreshSchedules();
    const t = window.setInterval(refreshMetrics, 5000);
    return () => window.clearInterval(t);
  }, [refreshMetrics, loadSides, refreshSchedules]);
  useEffect(() => { loadJobs(true, null); }, [filter, loadJobs]);

  // ------------------------------------------------------------------ live updates
  const onJob = useCallback((job: Job) => {
    const prev = lastStatus.current.get(job.id);
    lastStatus.current.set(job.id, job.status);

    setJobs((list) => {
      const f = filterRef.current, i = list.findIndex((p) => p.id === job.id);
      if (i >= 0) {
        if (!matches(job, f)) return list.filter((p) => p.id !== job.id);
        const next = list.slice(); next[i] = job; return next;
      }
      return matches(job, f) ? [job, ...list] : list;
    });
    setRunning((list) => {
      const rest = list.filter((p) => p.id !== job.id);
      return job.status === "running" ? [job, ...rest] : rest;
    });
    setRecent((list) => {
      const i = list.findIndex((p) => p.id === job.id);
      if (i >= 0) { const next = list.slice(); next[i] = job; return next; }
      return [job, ...list].slice(0, 8);
    });

    // A transition is a real state change, or the first sighting of a job created moments ago ("submitted").
    const fresh = Date.now() - new Date(job.created_at).getTime() < 4000;
    const from: Status | null | undefined = prev ?? (fresh ? null : undefined);
    if (from !== undefined && from !== job.status) {
      const t: Transition = { id: ++seq.current, job, from, to: job.status };
      listeners.current.forEach((fn) => fn(t));
      setActivity((a) => [{ id: t.id, job, from, to: job.status, at: Date.now() }, ...a].slice(0, 14));
    }
    if (job.id === openRef.current) setOpenVersion((v) => v + 1);
    if (job.status === "dead" && prev !== "dead") toast("error", `Job ${job.id.slice(0, 8)} moved to the dead-letter queue`);
    if (job.schedule_id) scheduleSchedules();
    scheduleMetrics();
  }, [scheduleMetrics, scheduleSchedules, toast]);

  const live = useLive(token, onJob);
  // every (re)connect: reload everything, so anything missed while offline is recovered
  useEffect(() => { if (live === "live") { loadJobs(true, null); loadSides(); refreshMetrics(); refreshSchedules(); } }, [live]); // eslint-disable-line react-hooks/exhaustive-deps

  // ------------------------------------------------------------------ actions
  const act = useCallback(async (fn: () => Promise<unknown>, ok?: string) => {
    try { await fn(); if (ok) toast("info", ok); scheduleMetrics(); }
    catch (e) { toast("error", e instanceof ApiError ? (e.status === 429 ? `Rate limited. Try again in ${e.retryAfter ?? 1}s.` : e.message) : "Cannot reach the server"); }
  }, [scheduleMetrics, toast]);

  const store = useMemo<Store>(() => ({
    user, logout, live, types, typeTitle: (n) => types.find((t) => t.name === n)?.title ?? n,
    metrics, running, jobs, filter, setFilter, hasMore: !!cursor, loading, loadMore: () => loadJobs(false, cursor),
    recent, activity, schedules, refreshSchedules, toasts, toast, dismissToast,
    onTransition: (fn) => { listeners.current.add(fn); return () => { listeners.current.delete(fn); }; },
    openId, openJob: setOpenId, openVersion, newJobOpen, setNewJobOpen, act,
    createJob: (input) => api.create(input),
    cancel: (id) => act(() => api.cancel(id)),
    retry: (id) => act(() => api.retry(id), "Job re-queued"),
    clearFinished: () => act(async () => { const r = await api.clearFinished(); toast("info", `Removed ${r.deleted} finished jobs`); loadJobs(true, null); loadSides(); }),
    burst: () => act(async () => { const r = await api.burst(12); toast("info", `Created ${r.created} demo jobs`); }),
    pipeline: () => act(async () => { await api.pipeline(); toast("info", "Started a 4-job pipeline: watch the Waiting stage unlock"); }),
  }), [user, logout, live, types, metrics, running, jobs, filter, cursor, loading, recent, activity, schedules, toasts, openId, openVersion, newJobOpen, // eslint-disable-line react-hooks/exhaustive-deps
      act, toast, dismissToast, loadJobs, loadSides, refreshSchedules]);

  return <Ctx.Provider value={store}>{children}</Ctx.Provider>;
}

export { FINAL };
