"use client";

import type { EvalsLatest } from "@/lib/api";
import { formatPct } from "@/lib/format";
import { useApi } from "@/lib/use-api";

/** The test-split headline: unsafe approvals and accuracy, agents against the single-prompt baseline. */
export function EvalHeadline() {
  const { data } = useApi<EvalsLatest>("/evals/latest");
  const runs = data?.runs ?? [];
  const find = (pipeline: string, config: string) =>
    runs
      .filter(
        (r) =>
          r.meta.split === "test" &&
          r.meta.pipeline === pipeline &&
          r.meta.config === config &&
          r.meta.llm !== "fake",
      )
      .sort((a, b) => b.meta.date.localeCompare(a.meta.date))[0];
  const agent = find("agent", "full");
  const base = find("baseline", "baseline");
  if (!agent || !base) return <div className="mt-10 h-[76px]" aria-hidden />;
  const stats = [
    {
      value: String(agent.metrics.unsafe_approvals),
      label: "unsafe approvals",
      note: `baseline: ${base.metrics.unsafe_approvals}`,
    },
    {
      value: formatPct(agent.metrics.decision_accuracy, 0),
      label: "decisions right",
      note: `baseline: ${formatPct(base.metrics.decision_accuracy, 0)}`,
    },
    {
      value: String(agent.metrics.n),
      label: "held-out test invoices",
      note: "labelled, synthetic",
    },
  ];
  return (
    <dl className="mt-10 grid max-w-2xl grid-cols-3 gap-6 border-t border-border pt-6">
      {stats.map((s) => (
        <div key={s.label}>
          <dt className="sr-only">{s.label}</dt>
          <dd className="text-2xl font-semibold tracking-tight text-fg">{s.value}</dd>
          <dd className="text-[13px] text-muted">{s.label}</dd>
          <dd className="text-xs text-faint">{s.note}</dd>
        </div>
      ))}
    </dl>
  );
}
