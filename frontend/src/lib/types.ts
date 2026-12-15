export type Status = "waiting" | "queued" | "running" | "retrying" | "succeeded" | "dead" | "cancelled";
export const STATUSES: Status[] = ["waiting", "queued", "running", "retrying", "succeeded", "dead", "cancelled"];
export const FINAL: Status[] = ["succeeded", "dead", "cancelled"];

export interface JobEvent { at: string; kind: string; message: string }

export interface Job {
  id: string; type: string; payload: Record<string, unknown>; priority: number; status: Status;
  attempts: number; max_attempts: number; run_at: string; created_at: string;
  started_at: string | null; finished_at: string | null; duration_ms: number | null;
  result: Record<string, unknown> | null; error: string | null; worker: string | null;
  cancel_requested: boolean; depends_on: string[]; schedule_id: string | null; events?: JobEvent[];
}

export interface FieldSpec {
  name: string; label: string; type: "number" | "text" | "textarea";
  default: number | string; min?: number; max?: number; step?: number;
}
export interface JobType { name: string; title: string; description: string; fields: FieldSpec[] }

export interface Metrics {
  counts: Record<Status, number>; queue_depth: number; running: number; total: number;
  success_rate: number | null; throughput_per_min: number; window_minutes: number;
  latency_ms: { p50: number | null; p95: number | null; p99: number | null };
  series: { t: string; succeeded: number; failed: number }[];
  pool: { workers: number; busy: number; processed: number; uptime_s: number; instance: string; database: "sqlite" | "postgresql"; embedded: boolean };
  connections: number;
}

export interface Schedule {
  id: string; name: string; type: string; payload: Record<string, unknown>; priority: number; max_attempts: number;
  kind: "interval" | "cron"; interval_seconds: number | null; cron: string | null; enabled: boolean; allow_overlap: boolean;
  next_run_at: string; last_run_at: string | null; last_job_id: string | null; run_count: number; skipped_count: number; created_at: string;
}

export interface ScheduleInput {
  name: string; type: string; payload: Record<string, unknown>; priority: number; max_attempts: number;
  interval_seconds: number | null; cron: string | null; allow_overlap: boolean;
}

export interface JobInput {
  type: string; payload: Record<string, unknown>; priority: number; max_attempts: number; delay_seconds: number; depends_on: string[];
}

export interface User { id: string; email: string }
export interface JobPage { items: Job[]; next_cursor: string | null }

/** A job moved between two stages of the relay line. `from === null` means it was just submitted. */
export interface Transition { id: number; job: Job; from: Status | null; to: Status }
