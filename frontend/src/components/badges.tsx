import { CheckCircle2, CircleDashed, Clock3, Hand, Loader2, OctagonX, ShieldAlert } from "lucide-react";

import type { Decision } from "@/lib/api";
import { humanCode, humanStatus } from "@/lib/format";
import { cn } from "@/lib/utils";

// Decisions are states, so they use the reserved status colours, always with an icon and a word.
const DECISION = {
  APPROVE: {
    label: "Approve",
    icon: CheckCircle2,
    cls: "bg-good-soft text-good-fg",
  },
  HOLD: { label: "Hold", icon: Hand, cls: "bg-warn-soft text-warn-fg" },
  REJECT: { label: "Reject", icon: OctagonX, cls: "bg-bad-soft text-bad-fg" },
} as const;

export function DecisionBadge({
  decision,
  size = "sm",
}: {
  decision: Decision | null | undefined;
  size?: "sm" | "lg";
}) {
  if (!decision)
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-surface-2 px-2 py-0.5 text-xs text-muted">
        <CircleDashed className="size-3.5" /> Pending
      </span>
    );
  const d = DECISION[decision];
  const Icon = d.icon;
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 rounded-full font-medium",
        d.cls,
        size === "lg" ? "px-3 py-1 text-sm" : "px-2 py-0.5 text-xs",
      )}
    >
      <Icon className={size === "lg" ? "size-4" : "size-3.5"} aria-hidden />
      {d.label}
    </span>
  );
}

export function StatusBadge({ status }: { status: string }) {
  const icon =
    status === "processing" ? (
      <Loader2 className="size-3.5 animate-spin" />
    ) : status === "awaiting_approval" || status === "info_requested" ? (
      <Clock3 className="size-3.5" />
    ) : status === "scheduled" || status === "approved" ? (
      <CheckCircle2 className="size-3.5" />
    ) : status === "rejected" || status === "failed" ? (
      <OctagonX className="size-3.5" />
    ) : null;
  return (
    <span className="inline-flex items-center gap-1 text-xs text-muted">
      {icon}
      {humanStatus(status)}
    </span>
  );
}

export function ReasonChip({ code, className }: { code: string; className?: string }) {
  return (
    <span
      title={code}
      className={cn(
        "inline-flex items-center gap-1 rounded-md border border-border bg-surface-2 px-1.5 py-0.5 text-[11.5px] text-muted",
        className,
      )}
    >
      <ShieldAlert className="size-3 shrink-0" aria-hidden />
      {humanCode(code)}
    </span>
  );
}

export function ReasonList({ codes, max = 3 }: { codes: string[]; max?: number }) {
  if (!codes.length) return <span className="text-xs text-faint">—</span>;
  return (
    <span className="flex flex-wrap gap-1">
      {codes.slice(0, max).map((c) => (
        <ReasonChip key={c} code={c} />
      ))}
      {codes.length > max ? <span className="text-xs text-faint">+{codes.length - max}</span> : null}
    </span>
  );
}
