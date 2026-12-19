"use client";

import { AlertCircle, Bot, CheckCircle2, Clock3, Cpu, Loader2, ShieldCheck, User } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";

import type { StepEvent } from "@/lib/api";
import { formatCost, formatMs } from "@/lib/format";
import { cn } from "@/lib/utils";

const AGENT_LABEL: Record<string, string> = {
  coordinator: "Coordinator",
  extraction: "Extraction agent",
  reconciliation: "Reconciliation agent",
  policy: "Policy agent (A2A)",
  decision: "Decision",
  human: "Approver",
};

export interface TimelineStep extends StepEvent {
  key: string;
}

/** Merge a step event into the list: a "running" event opens a row, the finished event for that node closes it. */
export function mergeStep(steps: TimelineStep[], event: StepEvent): TimelineStep[] {
  if (event.status === "running") {
    return [...steps, { ...event, key: `${event.node}-${steps.length}` }];
  }
  for (let i = steps.length - 1; i >= 0; i--) {
    if (steps[i].node === event.node && steps[i].status === "running") {
      const next = steps.slice();
      next[i] = { ...steps[i], ...event, key: steps[i].key };
      return next;
    }
  }
  return [...steps, { ...event, key: `${event.node}-${steps.length}` }];
}

function AgentIcon({ agent }: { agent: string }) {
  const cls = "size-3.5";
  if (agent === "human") return <User className={cls} />;
  if (agent === "policy") return <ShieldCheck className={cls} />;
  if (agent === "coordinator") return <Cpu className={cls} />;
  return <Bot className={cls} />;
}

function detailLine(step: TimelineStep): string | null {
  const d = step.detail ?? {};
  if (typeof d.error === "string") return d.error;
  if (typeof d.skipped === "string") return `skipped: ${d.skipped}`;
  const parts: string[] = [];
  const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;
  if (typeof d.pages === "number") parts.push(plural(d.pages, "page"));
  if (typeof d.hidden_spans === "number" && d.hidden_spans) parts.push(plural(d.hidden_spans, "hidden span"));
  if (typeof d.injection_hits === "number" && d.injection_hits)
    parts.push(plural(d.injection_hits, "injected instruction"));
  if (typeof d.fields === "number" && step.node === "extract") parts.push(plural(d.fields, "field"));
  if (typeof d.lines === "number") parts.push(plural(d.lines, "line"));
  if (typeof d.vendor === "string") parts.push(d.vendor);
  if (typeof d.po === "string") parts.push(d.po);
  if (typeof d.tax_type === "string") parts.push(`${d.tax_type} tax`);
  if (typeof d.transport === "string") parts.push(`via ${d.transport}`);
  if (typeof d.decision === "string") parts.push(d.decision);
  if (Array.isArray(d.findings)) parts.push(d.findings.length ? d.findings.join(", ") : "no findings");
  if (typeof d.passed === "boolean") parts.push(d.passed ? "still passes" : "new problems found");
  if (typeof d.approver === "string") parts.push(`${d.approver}: ${String(d.action ?? "")}`);
  if (typeof d.source === "string")
    parts.push(d.source === "template" ? "template text (model unavailable)" : "written by the model");
  return parts.length ? parts.join(" · ") : null;
}

export function Timeline({ steps, live }: { steps: TimelineStep[]; live?: boolean }) {
  return (
    <ol className="relative space-y-1" aria-live={live ? "polite" : undefined}>
      <AnimatePresence initial={false}>
        {steps.map((step, i) => {
          const tokens = (step.tokens_in ?? 0) + (step.tokens_out ?? 0);
          // a step still "running" once the stream has ended is the approval pause, not a hung step
          const paused = step.status === "running" && !live && step.node === "approval";
          const extra = paused ? "paused until someone acts in the approval inbox" : detailLine(step);
          return (
            <motion.li
              key={step.key}
              initial={{ opacity: 0, y: 6 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.18 }}
              className="relative flex gap-3 rounded-lg px-2 py-2"
            >
              {i < steps.length - 1 ? (
                <span
                  aria-hidden
                  className="absolute top-8 bottom-[-6px] left-[19px] w-px bg-border-strong"
                />
              ) : null}
              <span
                className={cn(
                  "relative z-10 mt-0.5 grid size-6 shrink-0 place-items-center rounded-full border",
                  step.status === "running" && !paused && "border-accent bg-accent-soft text-accent",
                  paused && "border-warn/40 bg-warn-soft text-warn-fg",
                  step.status === "ok" && "border-good/40 bg-good-soft text-good-fg",
                  step.status === "error" && "border-bad/40 bg-bad-soft text-bad-fg",
                )}
              >
                {paused ? (
                  <Clock3 className="size-3.5" />
                ) : step.status === "running" ? (
                  <Loader2 className="size-3.5 animate-spin" />
                ) : step.status === "ok" ? (
                  <CheckCircle2 className="size-3.5" />
                ) : (
                  <AlertCircle className="size-3.5" />
                )}
                <span className="sr-only">{paused ? "paused" : step.status}</span>
              </span>
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-baseline justify-between gap-x-3">
                  <span className="text-sm font-medium text-fg">{step.label ?? step.node}</span>
                  <span className="num flex gap-3 text-xs text-faint">
                    {step.duration_ms != null ? <span>{formatMs(step.duration_ms)}</span> : null}
                    {tokens ? <span>{tokens.toLocaleString("en-IN")} tok</span> : null}
                    {step.cost_inr ? <span>{formatCost(step.cost_inr)}</span> : null}
                  </span>
                </div>
                <div className="mt-0.5 flex flex-wrap items-center gap-x-2 text-xs text-muted">
                  <span className="inline-flex items-center gap-1">
                    <AgentIcon agent={step.agent} />
                    {AGENT_LABEL[step.agent] ?? step.agent}
                  </span>
                  {extra ? <span className="truncate text-faint">· {extra}</span> : null}
                </div>
              </div>
            </motion.li>
          );
        })}
      </AnimatePresence>
    </ol>
  );
}

// Same labels the API puts on live events; stored steps carry only the node name.
export const STEP_LABELS: Record<string, string> = {
  ingest: "Reading the document",
  extract: "Extracting fields",
  check_extraction: "Checking extraction",
  reread: "Re-reading unclear fields",
  resolve: "Finding vendor and PO",
  match: "3-way match",
  gst: "GST checks",
  policy: "Policy & fraud (A2A)",
  decide: "Decision",
  explain: "Explanation",
  request_approval: "Waiting for approval",
  approval: "Waiting for a person",
  recheck: "Re-check before payment",
  schedule: "Scheduling payment",
  finalize: "Closing",
  reopen: "Re-deciding",
};
