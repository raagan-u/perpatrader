import type { ButtonHTMLAttributes, ReactNode } from "react";

type ButtonVariant = "primary" | "secondary" | "danger" | "ghost";

export function Button({
  variant = "secondary",
  className = "",
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: ButtonVariant }) {
  const variants: Record<ButtonVariant, string> = {
    primary: "border-positive bg-positive text-canvas hover:bg-[#a5e6bf]",
    secondary: "border-line-strong bg-panel-soft text-ink hover:border-muted hover:bg-[#2c2e35]",
    danger: "border-negative/50 bg-negative/10 text-negative hover:bg-negative/20",
    ghost: "border-transparent bg-transparent text-muted hover:bg-panel-soft hover:text-ink",
  };
  return (
    <button
      className={`inline-flex min-h-10 items-center justify-center gap-2 rounded-lg border px-4 py-2 text-xs font-bold transition focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-positive disabled:cursor-not-allowed disabled:opacity-50 ${variants[variant]} ${className}`.trim()}
      {...props}
    />
  );
}

export function Badge({
  children,
  tone = "neutral",
}: {
  children: ReactNode;
  tone?: "positive" | "negative" | "warning" | "neutral" | "info";
}) {
  const tones = {
    positive: "border-positive/30 bg-positive/10 text-positive",
    negative: "border-negative/30 bg-negative/10 text-negative",
    warning: "border-warning/30 bg-warning/10 text-warning",
    neutral: "border-line-strong bg-panel-soft text-ink-soft",
    info: "border-info/30 bg-info/10 text-info",
  };
  return (
    <span className={`inline-flex items-center rounded-md border px-2 py-1 text-[10px] font-extrabold tracking-[0.08em] ${tones[tone]}`}>
      {children}
    </span>
  );
}

export function ScreenHeader({
  eyebrow,
  title,
  description,
  actions,
}: {
  eyebrow?: string;
  title: string;
  description: string;
  actions?: ReactNode;
}) {
  return (
    <div className="mb-7 flex flex-wrap items-end justify-between gap-6">
      <div>
        {eyebrow && <p className="mb-2 text-[10px] font-extrabold tracking-[0.16em] text-positive uppercase">{eyebrow}</p>}
        <h1 className="m-0 text-3xl font-semibold tracking-[-0.045em] text-ink sm:text-4xl">{title}</h1>
        <p className="mt-2 max-w-2xl text-sm leading-6 text-muted">{description}</p>
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

export function Surface({
  children,
  className = "",
  title,
  meta,
}: {
  children: ReactNode;
  className?: string;
  title?: ReactNode;
  meta?: ReactNode;
}) {
  return (
    <section className={`overflow-hidden rounded-xl border border-line bg-panel shadow-panel ${className}`.trim()}>
      {(title || meta) && (
        <header className="flex min-h-14 items-center justify-between gap-4 border-b border-line px-5 py-3">
          <div>{title}</div>
          {meta && <div className="text-xs text-muted">{meta}</div>}
        </header>
      )}
      {children}
    </section>
  );
}

export function Metric({
  label,
  value,
  detail,
  tone,
}: {
  label: string;
  value: ReactNode;
  detail?: ReactNode;
  tone?: "positive" | "negative" | "warning";
}) {
  return (
    <div className="min-w-0 bg-panel px-5 py-4">
      <span className="mb-2 block text-[10px] font-semibold tracking-[0.1em] text-muted uppercase">{label}</span>
      <strong className={`block truncate text-xl font-semibold tracking-[-0.025em] tabular-nums ${tone === "positive" ? "text-positive" : tone === "negative" ? "text-negative" : tone === "warning" ? "text-warning" : "text-ink"}`}>{value}</strong>
      {detail && <small className="mt-1 block text-[11px] leading-4 text-muted">{detail}</small>}
    </div>
  );
}

export function EmptyState({
  title,
  body,
  action,
}: {
  title: string;
  body: string;
  action?: ReactNode;
}) {
  return (
    <div className="grid min-h-52 place-items-center content-center gap-2 px-6 py-12 text-center text-muted">
      <span className="mb-1 grid size-9 place-items-center rounded-full border border-line-strong text-sm" aria-hidden>
        ◇
      </span>
      <strong className="text-sm text-ink">{title}</strong>
      <p className="m-0 max-w-md text-xs leading-5">{body}</p>
      {action}
    </div>
  );
}

export function InlineNotice({
  title,
  children,
  tone = "info",
}: {
  title: string;
  children: ReactNode;
  tone?: "info" | "warning" | "danger" | "success";
}) {
  return (
    <div className={`flex gap-3 rounded-lg border p-3 text-xs ${tone === "danger" ? "border-negative/40 bg-negative/10" : tone === "warning" ? "border-warning/40 bg-warning/10" : tone === "success" ? "border-positive/40 bg-positive/10" : "border-info/40 bg-info/10"}`} role={tone === "danger" ? "alert" : "status"}>
      <span className="grid size-5 shrink-0 place-items-center rounded-full border border-current" aria-hidden>{tone === "danger" ? "!" : tone === "success" ? "✓" : "i"}</span>
      <div>
        <strong className="block text-ink">{title}</strong>
        <p className="mt-1 leading-5 text-ink-soft">{children}</p>
      </div>
    </div>
  );
}

export function LoadingBlock({ label = "Loading" }: { label?: string }) {
  return (
    <div className="flex min-h-52 items-center justify-center gap-3 text-xs text-muted" role="status">
      <span className="size-4 animate-spin rounded-full border-2 border-line-strong border-t-positive" aria-hidden />
      <span>{label}</span>
    </div>
  );
}
