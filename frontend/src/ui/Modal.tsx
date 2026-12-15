import { ReactNode, useEffect, useRef } from "react";
import { Icon } from "./Icon";

interface Props { title: string; subtitle?: string; onClose: () => void; children: ReactNode; side?: boolean; wide?: boolean }

/** One component for centred dialogs and the side drawer. Closes on Escape and on a click outside; focus moves inside. */
export function Modal({ title, subtitle, onClose, children, side, wide }: Props) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const prev = document.activeElement as HTMLElement | null;
    ref.current?.focus();
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => { window.removeEventListener("keydown", onKey); prev?.focus?.(); };
  }, [onClose]);

  return (
    <div className="scrim" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div ref={ref} tabIndex={-1} role="dialog" aria-modal="true" aria-label={title} className={`sheet ${side ? "side" : "center"} ${wide ? "wide" : ""}`}>
        <header className="sheet-head">
          <div><h2>{title}</h2>{subtitle && <p>{subtitle}</p>}</div>
          <button className="icon-btn" onClick={onClose} aria-label="Close"><Icon name="x" /></button>
        </header>
        <div className="sheet-body">{children}</div>
      </div>
    </div>
  );
}
