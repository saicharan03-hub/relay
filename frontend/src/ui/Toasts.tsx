import { useRelay } from "../state/RelayProvider";
import { Icon } from "./Icon";

export function Toasts() {
  const { toasts, dismissToast } = useRelay();
  return (
    <div className="toasts" aria-live="polite">
      {toasts.map((t) => (
        <div key={t.id} className={`toast ${t.kind}`} role="status">
          <Icon name={t.kind === "error" ? "alert" : "check"} size={16} />
          <span>{t.text}</span>
          <button onClick={() => dismissToast(t.id)} aria-label="Dismiss"><Icon name="x" size={14} /></button>
        </div>
      ))}
    </div>
  );
}
