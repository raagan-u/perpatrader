import type { ReactNode } from "react";

import { Button } from "./ui";

export function ConfirmDialog({
  open,
  eyebrow,
  title,
  description,
  details,
  confirmLabel,
  confirmTone = "primary",
  busy = false,
  onConfirm,
  onClose,
}: {
  open: boolean;
  eyebrow: string;
  title: string;
  description: string;
  details?: ReactNode;
  confirmLabel: string;
  confirmTone?: "primary" | "danger";
  busy?: boolean;
  onConfirm: () => void;
  onClose: () => void;
}) {
  if (!open) return null;
  return (
    <div className="animate-fade-in fixed inset-0 z-50 grid place-items-center bg-black/70 p-4 backdrop-blur-sm" role="presentation" onMouseDown={(event) => event.target === event.currentTarget && onClose()}>
      <section className="animate-scale-in w-full max-w-md rounded-2xl border border-line-strong bg-panel p-6 shadow-2xl" role="dialog" aria-modal="true" aria-labelledby="confirm-title">
        <p className="text-[9px] font-extrabold tracking-[0.12em] text-warning uppercase">{eyebrow}</p>
        <h2 className="mt-2 text-xl font-semibold tracking-[-0.03em]" id="confirm-title">{title}</h2>
        <p className="mt-3 text-xs leading-5 text-muted">{description}</p>
        {details && <div className="mt-4 rounded-lg border border-line bg-canvas p-3 text-xs text-ink-soft">{details}</div>}
        <div className="mt-5 grid grid-cols-2 gap-2">
          <Button variant="ghost" onClick={onClose} disabled={busy}>Back</Button>
          <Button variant={confirmTone} onClick={onConfirm} disabled={busy}>{busy ? "Working…" : confirmLabel}</Button>
        </div>
      </section>
    </div>
  );
}
