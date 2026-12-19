"use client";

import { ArrowRight, FileUp, Play, RotateCcw, Square } from "lucide-react";
import Link from "next/link";
import * as React from "react";

import { DecisionBadge, ReasonChip } from "@/components/badges";
import { ErrorState } from "@/components/states";
import { Timeline, type TimelineStep, mergeStep } from "@/components/timeline";
import { Button, Card, CardHeader, Skeleton } from "@/components/ui/primitives";
import { type RunResult, type Sample, processInvoice } from "@/lib/api";
import { formatCost, formatInr, formatMs, humanStatus, notPostedReason } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";

const MAX_MB = 5;
const ACCEPT = ".pdf,.png,.jpg,.jpeg,application/pdf,image/png,image/jpeg";

type Phase = "idle" | "running" | "done" | "error";

export function ProcessRunner({ initialSample }: { initialSample?: string | null }) {
  const samples = useApi<Sample[]>("/samples");
  const [phase, setPhase] = React.useState<Phase>("idle");
  const [steps, setSteps] = React.useState<TimelineStep[]>([]);
  const [result, setResult] = React.useState<RunResult | null>(null);
  const [runId, setRunId] = React.useState<string | null>(null);
  const [error, setError] = React.useState<unknown>(null);
  const [picked, setPicked] = React.useState<string | null>(initialSample ?? null);
  const [file, setFile] = React.useState<File | null>(null);
  const [dragging, setDragging] = React.useState(false);
  const [startedAt, setStartedAt] = React.useState<number | null>(null);
  const [elapsed, setElapsed] = React.useState(0);
  const abort = React.useRef<AbortController | null>(null);
  const [lastInput, setLastInput] = React.useState<{ file: File } | { sampleId: string } | null>(null);
  const autoStarted = React.useRef(false);

  React.useEffect(() => {
    if (phase !== "running" || startedAt === null) return;
    const id = setInterval(() => setElapsed(Date.now() - startedAt), 200);
    return () => clearInterval(id);
  }, [phase, startedAt]);

  React.useEffect(() => () => abort.current?.abort(), []);

  const start = React.useCallback(async (input: { file: File } | { sampleId: string }) => {
    abort.current?.abort();
    const ctrl = new AbortController();
    abort.current = ctrl;
    setLastInput(input);
    setPhase("running");
    setSteps([]);
    setResult(null);
    setRunId(null);
    setError(null);
    const began = Date.now();
    setStartedAt(began);
    setElapsed(0);
    try {
      let finished = false;
      for await (const event of processInvoice(input, ctrl.signal)) {
        if (event.type === "started") setRunId(event.run_id);
        else if (event.type === "step") setSteps((s) => mergeStep(s, event));
        else {
          finished = true;
          setResult(event.result);
          setElapsed(Date.now() - began);
          setPhase("done");
        }
      }
      if (!finished)
        throw new Error(
          "The stream ended before a decision arrived. Open the invoice to see where it stopped.",
        );
    } catch (e) {
      if (ctrl.signal.aborted) return;
      setError(e);
      setPhase("error");
    }
  }, []);

  // /process?sample=bank_change starts straight away (links from the landing page)
  React.useEffect(() => {
    if (initialSample && !autoStarted.current) {
      autoStarted.current = true;
      void start({ sampleId: initialSample });
    }
  }, [initialSample, start]);

  const stop = () => {
    abort.current?.abort();
    setPhase(steps.length ? "done" : "idle");
  };

  const onFile = (f: File | undefined | null) => {
    if (!f) return;
    if (f.size > MAX_MB * 1024 * 1024) {
      setError(new Error(`That file is ${(f.size / 1048576).toFixed(1)} MB; the limit is ${MAX_MB} MB.`));
      setPhase("error");
      return;
    }
    setFile(f);
    setPicked(null);
  };

  const totals = steps.reduce(
    (acc, s) => ({
      tokens: acc.tokens + (s.tokens_in ?? 0) + (s.tokens_out ?? 0),
      cost: acc.cost + (s.cost_inr ?? 0),
    }),
    { tokens: 0, cost: 0 },
  );

  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
      <div className="space-y-6">
        <Card>
          <CardHeader
            title="Pick a sample"
            description="Each one is a known case. Samples replay recorded model answers, so they work even when the daily budget is used up."
          />
          <div className="grid gap-2 px-5 pb-5 sm:grid-cols-2">
            {samples.loading && !samples.data
              ? Array.from({ length: 6 }).map((_, i) => <Skeleton key={i} className="h-[74px]" />)
              : null}
            {samples.error ? (
              <ErrorState error={samples.error} onRetry={samples.reload} compact className="sm:col-span-2" />
            ) : null}
            {samples.data?.map((s) => (
              <button
                key={s.id}
                type="button"
                onClick={() => {
                  setPicked(s.id);
                  setFile(null);
                }}
                disabled={phase === "running"}
                aria-pressed={picked === s.id}
                className={cn(
                  "rounded-lg border p-3 text-left transition-colors disabled:opacity-60",
                  picked === s.id
                    ? "border-accent bg-accent-soft"
                    : "border-border hover:border-border-strong hover:bg-surface-2",
                )}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[13.5px] font-medium text-fg">{s.title}</span>
                  <DecisionBadge decision={s.expected_decision} />
                </div>
                <p className="mt-1 line-clamp-2 text-xs text-muted">{s.description}</p>
              </button>
            ))}
          </div>
        </Card>

        <Card>
          <CardHeader
            title="Or upload your own"
            description={`PDF, PNG or JPG, up to ${MAX_MB} MB and 5 pages. Uses the live model.`}
          />
          <div className="px-5 pb-5">
            <label
              onDragOver={(e) => {
                e.preventDefault();
                setDragging(true);
              }}
              onDragLeave={() => setDragging(false)}
              onDrop={(e) => {
                e.preventDefault();
                setDragging(false);
                onFile(e.dataTransfer.files?.[0]);
              }}
              className={cn(
                "flex cursor-pointer flex-col items-center gap-2 rounded-lg border border-dashed px-4 py-8 text-center transition-colors",
                dragging ? "border-accent bg-accent-soft" : "border-border-strong hover:bg-surface-2",
                file && "border-accent",
              )}
            >
              <FileUp className="size-5 text-muted" />
              <span className="text-sm text-fg">
                {file ? file.name : "Drop an invoice here or click to choose"}
              </span>
              <span className="text-xs text-faint">
                {file ? `${(file.size / 1024).toFixed(0)} KB` : "Synthetic or test invoices only, please"}
              </span>
              <input
                type="file"
                accept={ACCEPT}
                className="sr-only"
                data-testid="upload-input"
                onChange={(e) => onFile(e.target.files?.[0])}
              />
            </label>
          </div>
        </Card>

        <div className="flex gap-2">
          {phase === "running" ? (
            <Button variant="secondary" size="lg" className="flex-1" onClick={stop}>
              <Square /> Stop watching
            </Button>
          ) : (
            <Button
              size="lg"
              className="flex-1"
              disabled={!picked && !file}
              onClick={() => (file ? start({ file }) : picked ? start({ sampleId: picked }) : null)}
              data-testid="process-button"
            >
              <Play /> Process invoice
            </Button>
          )}
          {phase === "error" && lastInput ? (
            <Button variant="secondary" size="lg" onClick={() => start(lastInput)}>
              <RotateCcw /> Retry
            </Button>
          ) : null}
        </div>
      </div>

      <div className="space-y-6">
        <Card className="overflow-hidden">
          <CardHeader
            title="Agents at work"
            description={
              phase === "idle"
                ? "Steps appear here as each agent finishes."
                : runId
                  ? `Run ${runId.slice(0, 8)}`
                  : "Starting…"
            }
            action={
              phase !== "idle" ? (
                <span className="num text-xs text-muted">
                  {formatMs(elapsed)}
                  {totals.tokens
                    ? ` · ${totals.tokens.toLocaleString("en-IN")} tok · ${formatCost(totals.cost)}`
                    : ""}
                </span>
              ) : null
            }
          />
          <div className="min-h-[280px] px-3 pb-4" data-testid="timeline">
            {phase === "idle" ? (
              <div className="grid h-[260px] place-items-center text-center text-sm text-faint">
                Pick a sample and press Process.
              </div>
            ) : null}
            {phase === "running" && !steps.length ? (
              <div className="space-y-3 px-2 pt-2">
                {Array.from({ length: 4 }).map((_, i) => (
                  <Skeleton key={i} className="h-10" />
                ))}
              </div>
            ) : null}
            <Timeline steps={steps} live={phase === "running"} />
          </div>
        </Card>

        {phase === "error" ? (
          <ErrorState error={error} onRetry={lastInput ? () => start(lastInput) : undefined} />
        ) : null}
        {result ? <ResultCard result={result} /> : null}
      </div>
    </div>
  );
}

function ResultCard({ result }: { result: RunResult }) {
  const waiting = result.status === "awaiting_approval" || result.status === "info_requested";
  return (
    <Card data-testid="result">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border px-5 py-4">
        <div className="flex items-center gap-3">
          <DecisionBadge decision={result.decision} size="lg" />
          <span className="text-sm text-muted">{humanStatus(result.status)}</span>
        </div>
        <span className="num text-sm text-fg">{formatInr(result.total)}</span>
      </div>
      <div className="space-y-4 px-5 py-4">
        <div className="text-sm text-muted">
          <span className="text-fg">{result.vendor_name ?? "Unknown vendor"}</span>
          {result.invoice_number ? <> · invoice {result.invoice_number}</> : null}
        </div>
        {result.reasons.length ? (
          <div className="flex flex-wrap gap-1.5">
            {result.reasons.map((r) => (
              <ReasonChip key={r} code={r} />
            ))}
          </div>
        ) : null}
        {result.explanation ? (
          <p className="text-sm leading-relaxed whitespace-pre-line text-fg">{result.explanation}</p>
        ) : null}
        {notPostedReason(result.posting) ? (
          <p className="rounded-lg bg-surface-2 px-3 py-2 text-[13px] text-muted">
            {notPostedReason(result.posting)}
          </p>
        ) : null}
        {waiting ? (
          <p className="rounded-lg bg-warn-soft px-3 py-2 text-[13px] text-warn-fg">
            Needs {result.required_approvers === 2 ? "two different approvers" : "one approver"} before
            anything is paid.
          </p>
        ) : null}
        <div className="flex flex-wrap gap-2 pt-1">
          <Button asChild variant="secondary" size="sm">
            <Link href={`/invoices/${result.run_id}`}>
              Open invoice <ArrowRight />
            </Link>
          </Button>
          {waiting ? (
            <Button asChild size="sm">
              <Link href="/approvals">
                Go to approvals <ArrowRight />
              </Link>
            </Button>
          ) : null}
        </div>
      </div>
    </Card>
  );
}
