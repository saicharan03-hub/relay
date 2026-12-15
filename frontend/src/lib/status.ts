import type { Status } from "./types";

export const STATUS_LABEL: Record<Status, string> = {
  waiting: "Waiting", queued: "Queued", running: "Running", retrying: "Retrying",
  succeeded: "Succeeded", dead: "Dead-letter", cancelled: "Cancelled",
};

export const STATUS_HINT: Record<Status, string> = {
  waiting: "Waiting for other jobs to succeed first",
  queued: "In line for a free worker",
  running: "A worker is running it right now",
  retrying: "Failed, will try again after a backoff delay",
  succeeded: "Finished successfully",
  dead: "Failed every attempt, parked in the dead-letter queue",
  cancelled: "Stopped before it finished",
};
