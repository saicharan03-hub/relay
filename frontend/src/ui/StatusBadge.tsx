import { STATUS_HINT, STATUS_LABEL } from "../lib/status";
import type { Status } from "../lib/types";

export function StatusBadge({ status, compact }: { status: Status; compact?: boolean }) {
  return (
    <span className={`badge s-${status}`} title={STATUS_HINT[status]}>
      <i className={status === "running" ? "pulse" : undefined} />
      {compact ? null : STATUS_LABEL[status]}
    </span>
  );
}
