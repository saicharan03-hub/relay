import type { Job, JobInput, JobPage, JobType, Metrics, Schedule, ScheduleInput, User } from "./types";

const TOKEN_KEY = "relay.token";
export const getToken = () => localStorage.getItem(TOKEN_KEY);
export const setToken = (t: string | null) => (t ? localStorage.setItem(TOKEN_KEY, t) : localStorage.removeItem(TOKEN_KEY));

export class ApiError extends Error {
  constructor(public status: number, message: string, public retryAfter?: number) { super(message); }
}

function describe(detail: unknown): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) return detail.map((d) => (d.field ? `${d.field}: ${d.message}` : d.msg ?? JSON.stringify(d))).join("; ");
  return "Something went wrong";
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  const token = getToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (init.body) headers.set("Content-Type", "application/json");
  const res = await fetch(path, { ...init, headers });
  if (!res.ok) {
    let body: { detail?: unknown } = {};
    try { body = await res.json(); } catch { /* not json */ }
    const retry = res.headers.get("Retry-After");
    throw new ApiError(res.status, describe(body.detail), retry ? Number(retry) : undefined);
  }
  return res.json() as Promise<T>;
}

const post = <T>(path: string, body?: unknown, headers?: HeadersInit) =>
  request<T>(path, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body), headers });

export const api = {
  register: (email: string, password: string) => post<{ token: string; user: User }>("/api/auth/register", { email, password }),
  login: (email: string, password: string) => post<{ token: string; user: User }>("/api/auth/login", { email, password }),
  me: () => request<User>("/api/auth/me"),
  jobTypes: () => request<JobType[]>("/api/job-types"),
  metrics: () => request<Metrics>("/api/metrics?minutes=30"),
  jobs: (p: { status?: string; type?: string; q?: string; cursor?: string | null; limit?: number }) => {
    const qs = new URLSearchParams();
    Object.entries(p).forEach(([k, v]) => { if (v) qs.set(k, String(v)); });
    return request<JobPage>(`/api/jobs?${qs}`);
  },
  job: (id: string) => request<Job>(`/api/jobs/${id}`),
  create: (body: JobInput) => post<Job>("/api/jobs", body, { "Idempotency-Key": crypto.randomUUID() }),
  burst: (count: number) => post<{ created: number }>("/api/demo/burst", { count }),
  pipeline: () => post<{ created: number; ids: string[] }>("/api/demo/pipeline"),
  cancel: (id: string) => post<Job>(`/api/jobs/${id}/cancel`),
  retry: (id: string) => post<Job>(`/api/jobs/${id}/retry`),
  clearFinished: () => request<{ deleted: number }>("/api/jobs", { method: "DELETE" }),
  schedules: () => request<{ items: Schedule[] }>("/api/schedules"),
  createSchedule: (body: ScheduleInput) => post<Schedule>("/api/schedules", body),
  setSchedule: (id: string, body: { enabled?: boolean; name?: string }) =>
    request<Schedule>(`/api/schedules/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  deleteSchedule: (id: string) => request<{ deleted: number }>(`/api/schedules/${id}`, { method: "DELETE" }),
  runSchedule: (id: string) => post<Job>(`/api/schedules/${id}/run`),
  cronPreview: (cron: string, count = 3) => request<{ next: string[] }>(`/api/schedules/preview?${new URLSearchParams({ cron, count: String(count) })}`),
};
