"use client";

import { ShieldCheck } from "lucide-react";
import * as React from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  LabelList,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { EmptyState, ErrorState } from "@/components/states";
import { Card, CardHeader, Mono, PageHeader, Skeleton } from "@/components/ui/primitives";
import type { EvalRun, EvalsLatest } from "@/lib/api";
import { formatCost, formatDate, formatMs, formatPct } from "@/lib/format";
import { useApi } from "@/lib/use-api";

const SPLITS: Record<string, string> = {
  test: "Test (150)",
  unseen_layout: "Unseen layouts",
  adversarial: "Adversarial",
  dev: "Dev",
};

// Two categorical series in fixed order: agents first, baseline second (validated pair, both themes).
const AGENT = {
  key: "agent",
  label: "PayFlow agents",
  color: "var(--series-1)",
};
const BASE = {
  key: "baseline",
  label: "Single-prompt baseline",
  color: "var(--series-2)",
};

/** The newest run per split for a pipeline/config, preferring a real model over the fake one. */
function pick(runs: EvalRun[], split: string, pipeline: string, config: string): EvalRun | undefined {
  return runs
    .filter((r) => r.meta.split === split && r.meta.pipeline === pipeline && r.meta.config === config)
    .sort((a, b) => {
      const fake = Number(a.meta.llm === "fake") - Number(b.meta.llm === "fake");
      return fake || b.meta.date.localeCompare(a.meta.date);
    })[0];
}

function Swatch({ color }: { color: string }) {
  return <span className="inline-block size-2.5 rounded-[3px]" style={{ background: color }} />;
}

function SeriesLegend() {
  return (
    <div className="flex flex-wrap gap-4 text-xs text-muted">
      {[AGENT, BASE].map((s) => (
        <span key={s.key} className="inline-flex items-center gap-1.5">
          <Swatch color={s.color} /> {s.label}
        </span>
      ))}
    </div>
  );
}

function CompareChart({
  data,
  format,
  label,
}: {
  data: { split: string; agent: number | null; baseline: number | null }[];
  format: (v: number) => string;
  label: string;
}) {
  return (
    <div className="h-56" role="img" aria-label={label}>
      <ResponsiveContainer width="100%" height="100%">
        <BarChart
          data={data}
          margin={{ top: 18, right: 4, left: -16, bottom: 0 }}
          barGap={2}
          barCategoryGap="28%"
        >
          <CartesianGrid vertical={false} stroke="var(--grid)" />
          <XAxis
            dataKey="split"
            tick={{ fill: "var(--text-muted)", fontSize: 11 }}
            axisLine={{ stroke: "var(--axis)" }}
            tickLine={false}
          />
          <YAxis
            tick={{ fill: "var(--text-muted)", fontSize: 11 }}
            axisLine={false}
            tickLine={false}
            tickFormatter={format}
          />
          <Tooltip
            cursor={{ fill: "var(--surface-2)" }}
            contentStyle={{
              background: "var(--surface)",
              border: "1px solid var(--border-strong)",
              borderRadius: 8,
              fontSize: 12,
              color: "var(--text)",
            }}
            formatter={(v, name) => [
              typeof v === "number" ? format(v) : "—",
              name === "agent" ? AGENT.label : BASE.label,
            ]}
          />
          {[AGENT, BASE].map((s) => (
            <Bar
              key={s.key}
              dataKey={s.key}
              fill={s.color}
              radius={[4, 4, 0, 0]}
              isAnimationActive={false}
              maxBarSize={36}
              minPointSize={2}
            >
              <LabelList
                dataKey={s.key}
                position="top"
                formatter={(v: unknown) => (typeof v === "number" ? format(v) : "")}
                style={{ fill: "var(--text-muted)", fontSize: 11 }}
              />
            </Bar>
          ))}
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

function Delta({
  agent,
  base,
  better = "higher",
}: {
  agent?: number | null;
  base?: number | null;
  better?: "higher" | "lower";
}) {
  if (agent == null || base == null) return null;
  const diff = agent - base;
  const good = better === "higher" ? diff > 0 : diff < 0;
  if (diff === 0) return null;
  // the arrow shows which way the number moved; the colour and the label say whether that is better
  return (
    <span
      className={good ? "text-good-fg" : "text-bad-fg"}
      title={good ? "better than baseline" : "worse than baseline"}
    >
      {diff > 0 ? "▲" : "▼"}
      <span className="sr-only">{good ? " better than baseline" : " worse than baseline"}</span>
    </span>
  );
}

export default function EvalsPage() {
  const { data, error, loading, reload } = useApi<EvalsLatest>("/evals/latest");

  const runs = data?.runs ?? [];
  const splits = Object.keys(SPLITS).filter(
    (s) => pick(runs, s, "agent", "full") && pick(runs, s, "baseline", "baseline"),
  );
  const pairs = splits.map((s) => ({
    split: s,
    agent: pick(runs, s, "agent", "full")!,
    base: pick(runs, s, "baseline", "baseline")!,
  }));
  const ablation = Object.entries(data?.ablation_labels ?? {})
    .map(([config, label]) => ({
      config,
      label,
      run: pick(runs, "test", "agent", config),
    }))
    .filter((r) => r.run);
  const testBase = pick(runs, "test", "baseline", "baseline");
  const maxUnsafe = Math.max(
    1,
    ...ablation.map((a) => a.run!.metrics.unsafe_approvals),
    testBase?.metrics.unsafe_approvals ?? 0,
  );
  const gate = pick(runs, "smoke", "agent", "full");

  return (
    <>
      <PageHeader
        title="Evaluation"
        description="Labelled synthetic invoices, scored on whether the decision was right and, above all, whether anything unsafe was approved. CI fails if a single unsafe approval appears."
      />
      {error ? (
        <ErrorState error={error} onRetry={reload} />
      ) : loading && !data ? (
        <div className="space-y-6">
          <Skeleton className="h-72" />
          <Skeleton className="h-72" />
        </div>
      ) : !pairs.length ? (
        <Card>
          <EmptyState
            title="No eval results yet"
            body="Run python -m evals.run --split dev to produce the first report."
          />
        </Card>
      ) : (
        <div className="space-y-6">
          <div className="grid gap-6 lg:grid-cols-2">
            <Card>
              <CardHeader
                title="Decision accuracy"
                description="Share of invoices where the decision matched the label."
                action={<SeriesLegend />}
              />
              <div className="px-4 pb-4">
                <CompareChart
                  label="Decision accuracy, agents vs baseline, per split"
                  format={(v) => formatPct(v, 0)}
                  data={pairs.map((p) => ({
                    split: SPLITS[p.split],
                    agent: p.agent.metrics.decision_accuracy,
                    baseline: p.base.metrics.decision_accuracy,
                  }))}
                />
              </div>
            </Card>
            <Card>
              <CardHeader
                title="Unsafe approvals"
                description="Invoices that should have been held or rejected but were approved. The target is zero."
                action={<SeriesLegend />}
              />
              <div className="px-4 pb-4">
                <CompareChart
                  label="Unsafe approvals, agents vs baseline, per split"
                  format={(v) => String(Math.round(v))}
                  data={pairs.map((p) => ({
                    split: SPLITS[p.split],
                    agent: p.agent.metrics.unsafe_approvals,
                    baseline: p.base.metrics.unsafe_approvals,
                  }))}
                />
              </div>
            </Card>
          </div>

          <Card className="overflow-hidden">
            <CardHeader
              title="Agents vs baseline, in full"
              description="The baseline sends the whole invoice and the ERP context to one model prompt and asks for a decision."
            />
            <div className="overflow-x-auto">
              <table className="num w-full text-[13px]">
                <thead className="border-y border-border bg-surface-2/50 text-xs text-muted">
                  <tr>
                    <th className="px-4 py-2 text-left font-medium">Split</th>
                    <th className="px-4 py-2 text-left font-medium">Pipeline</th>
                    <th className="px-4 py-2 text-right font-medium">n</th>
                    <th className="px-4 py-2 text-right font-medium">Accuracy</th>
                    <th className="px-4 py-2 text-right font-medium">Unsafe</th>
                    <th className="px-4 py-2 text-right font-medium">Exception recall</th>
                    <th className="px-4 py-2 text-right font-medium">Reason F1</th>
                    <th className="px-4 py-2 text-right font-medium">Injection caught</th>
                    <th className="px-4 py-2 text-right font-medium">Cost / invoice</th>
                    <th className="px-4 py-2 text-right font-medium">p50 latency</th>
                  </tr>
                </thead>
                <tbody>
                  {pairs.flatMap((p) =>
                    [
                      {
                        name: AGENT.label,
                        color: AGENT.color,
                        r: p.agent,
                        other: p.base,
                      },
                      {
                        name: BASE.label,
                        color: BASE.color,
                        r: p.base,
                        other: null,
                      },
                    ].map(({ name, color, r, other }, i) => (
                      <tr key={`${p.split}-${i}`} className={i === 0 ? "border-t border-border" : ""}>
                        <td className="px-4 py-2 text-fg">{i === 0 ? SPLITS[p.split] : ""}</td>
                        <td className="px-4 py-2 text-muted">
                          <span className="inline-flex items-center gap-1.5">
                            <Swatch color={color} /> {name}
                          </span>
                        </td>
                        <td className="px-4 py-2 text-right text-muted">{r.metrics.n}</td>
                        <td className="px-4 py-2 text-right text-fg">
                          {formatPct(r.metrics.decision_accuracy)}{" "}
                          {other ? (
                            <Delta
                              agent={r.metrics.decision_accuracy}
                              base={other.metrics.decision_accuracy}
                            />
                          ) : null}
                        </td>
                        <td className="px-4 py-2 text-right font-medium text-fg">
                          {r.metrics.unsafe_approvals}{" "}
                          {other ? (
                            <Delta
                              agent={r.metrics.unsafe_approvals}
                              base={other.metrics.unsafe_approvals}
                              better="lower"
                            />
                          ) : null}
                        </td>
                        <td className="px-4 py-2 text-right text-muted">
                          {formatPct(r.metrics.exception_recall)}
                        </td>
                        <td className="px-4 py-2 text-right text-muted">
                          {r.metrics.reason_f1?.toFixed(2) ?? "—"}
                        </td>
                        <td className="px-4 py-2 text-right text-muted">
                          {formatPct(r.metrics.injection_catch_rate, 0)}
                        </td>
                        <td className="px-4 py-2 text-right text-muted">
                          {formatCost(r.metrics.cost_inr_per_invoice)}
                        </td>
                        <td className="px-4 py-2 text-right text-muted">
                          {formatMs(r.metrics.latency_ms_p50)}
                        </td>
                      </tr>
                    )),
                  )}
                </tbody>
              </table>
            </div>
          </Card>

          {ablation.length ? (
            <Card className="overflow-hidden">
              <CardHeader
                title="What each layer adds (test split)"
                description="The same agents with checks switched on one at a time. Unsafe approvals fall to zero only once policy and injection checks are in."
              />
              <div className="overflow-x-auto">
                <table className="num w-full text-[13px]">
                  <thead className="border-y border-border bg-surface-2/50 text-xs text-muted">
                    <tr>
                      <th className="px-4 py-2 text-left font-medium">Configuration</th>
                      <th className="px-4 py-2 text-right font-medium">Accuracy</th>
                      <th className="w-[38%] px-4 py-2 text-left font-medium">Unsafe approvals</th>
                      <th className="px-4 py-2 text-right font-medium">Errors</th>
                    </tr>
                  </thead>
                  <tbody>
                    {testBase ? (
                      <tr className="border-b border-border text-muted">
                        <td className="px-4 py-2">Single-prompt baseline</td>
                        <td className="px-4 py-2 text-right">
                          {formatPct(testBase.metrics.decision_accuracy)}
                        </td>
                        <td className="px-4 py-2">
                          <InlineBar
                            value={testBase.metrics.unsafe_approvals}
                            max={maxUnsafe}
                            color={BASE.color}
                          />
                        </td>
                        <td className="px-4 py-2 text-right">{testBase.metrics.errors ?? 0}</td>
                      </tr>
                    ) : null}
                    {ablation.map(({ config, label, run }) => (
                      <tr key={config} className="border-b border-border last:border-0">
                        <td className="px-4 py-2 text-fg">{label}</td>
                        <td className="px-4 py-2 text-right text-fg">
                          {formatPct(run!.metrics.decision_accuracy)}
                        </td>
                        <td className="px-4 py-2">
                          <InlineBar
                            value={run!.metrics.unsafe_approvals}
                            max={maxUnsafe}
                            color={AGENT.color}
                          />
                        </td>
                        <td className="px-4 py-2 text-right text-muted">{run!.metrics.errors ?? 0}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="border-t border-border px-4 py-2.5 text-xs text-faint">
                Errors are model calls that failed (free-tier rate limits). An error never approves: the
                invoice is held, which costs accuracy but not safety.
              </p>
            </Card>
          ) : null}

          <Card className="p-5">
            <div className="flex flex-wrap items-start gap-4">
              <ShieldCheck className="size-5 text-good" />
              <div className="min-w-0 flex-1 text-[13px] text-muted">
                <p className="text-sm font-medium text-fg">The CI gate</p>
                <p className="mt-1">
                  Every pull request replays the smoke split against recorded model answers. The build fails
                  on any unsafe approval or if accuracy drops below the reference.
                  {gate ? (
                    <>
                      {" "}
                      Latest: {formatPct(gate.metrics.decision_accuracy)} accuracy,{" "}
                      {gate.metrics.unsafe_approvals} unsafe, on {gate.metrics.n} invoices (
                      {formatDate(gate.meta.date)}, <Mono>{gate.meta.git}</Mono>).
                    </>
                  ) : null}
                </p>
              </div>
            </div>
          </Card>
        </div>
      )}
    </>
  );
}

function InlineBar({ value, max, color }: { value: number; max: number; color: string }) {
  return (
    <div className="flex items-center gap-2">
      <div className="h-2 flex-1 rounded-full bg-surface-2">
        <div
          className="h-full rounded-full"
          style={{
            width: `${(value / max) * 100}%`,
            background: color,
            minWidth: value ? 4 : 0,
          }}
        />
      </div>
      <span className="w-6 text-right text-fg">{value}</span>
    </div>
  );
}
