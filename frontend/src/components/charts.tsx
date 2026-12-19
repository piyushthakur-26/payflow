"use client";

import { CheckCircle2, Hand, OctagonX, Table2 } from "lucide-react";
import * as React from "react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import { formatDate } from "@/lib/format";
import { cn } from "@/lib/utils";

// Decisions are states, so the series use the reserved status colours (with icons in the legend and tooltip).
const SERIES = [
  {
    key: "APPROVE",
    label: "Approved",
    color: "var(--good)",
    icon: CheckCircle2,
  },
  { key: "HOLD", label: "Held", color: "var(--warn)", icon: Hand },
  { key: "REJECT", label: "Rejected", color: "var(--bad)", icon: OctagonX },
] as const;

type TrendRow = { day: string; APPROVE: number; HOLD: number; REJECT: number };

function TrendTooltip({
  active,
  payload,
  label,
}: {
  active?: boolean;
  payload?: ReadonlyArray<{ payload?: unknown }>;
  label?: unknown;
}) {
  if (!active || !payload?.length) return null;
  const row = payload[0].payload as TrendRow;
  const total = row.APPROVE + row.HOLD + row.REJECT;
  return (
    <div className="rounded-lg border border-border-strong bg-surface px-3 py-2 text-xs shadow-card">
      <div className="mb-1 font-medium text-fg">{formatDate(String(label))}</div>
      {SERIES.slice()
        .reverse()
        .map((s) => (
          <div key={s.key} className="flex items-center justify-between gap-6 text-muted">
            <span className="flex items-center gap-1.5">
              <span className="size-2 rounded-[2px]" style={{ background: s.color }} />
              {s.label}
            </span>
            <span className="num text-fg">{row[s.key]}</span>
          </div>
        ))}
      <div className="mt-1 flex justify-between border-t border-border pt-1 text-muted">
        <span>Total</span>
        <span className="num text-fg">{total}</span>
      </div>
    </div>
  );
}

export function Legend() {
  return (
    <div className="flex flex-wrap gap-3 text-xs text-muted">
      {SERIES.map((s) => {
        const Icon = s.icon;
        return (
          <span key={s.key} className="inline-flex items-center gap-1.5">
            <span className="size-2.5 rounded-[3px]" style={{ background: s.color }} />
            <Icon className="size-3" aria-hidden />
            {s.label}
          </span>
        );
      })}
    </div>
  );
}

export function TrendChart({ data }: { data: TrendRow[] }) {
  const [table, setTable] = React.useState(false);
  const short = (d: string) =>
    new Date(`${d}T00:00:00+05:30`).toLocaleDateString("en-IN", {
      day: "numeric",
      month: "short",
    });
  return (
    <div>
      <div className="mb-3 flex items-center justify-between gap-3">
        <Legend />
        <button
          type="button"
          onClick={() => setTable((t) => !t)}
          className={cn(
            "inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs text-muted hover:bg-surface-2 hover:text-fg",
            table && "bg-surface-2 text-fg",
          )}
          aria-pressed={table}
        >
          <Table2 className="size-3.5" /> Table
        </button>
      </div>
      {table ? (
        <div className="max-h-64 overflow-auto rounded-lg border border-border">
          <table className="num w-full text-xs">
            <thead className="sticky top-0 bg-surface-2 text-muted">
              <tr>
                <th className="px-3 py-1.5 text-left font-medium">Day</th>
                {SERIES.map((s) => (
                  <th key={s.key} className="px-3 py-1.5 text-right font-medium">
                    {s.label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {data
                .filter((r) => r.APPROVE + r.HOLD + r.REJECT > 0)
                .map((r) => (
                  <tr key={r.day} className="border-t border-border">
                    <td className="px-3 py-1.5 text-muted">{formatDate(r.day)}</td>
                    {SERIES.map((s) => (
                      <td key={s.key} className="px-3 py-1.5 text-right text-fg">
                        {r[s.key]}
                      </td>
                    ))}
                  </tr>
                ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="h-64" role="img" aria-label="Invoices per day by decision">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={data} margin={{ top: 4, right: 4, left: -20, bottom: 0 }} barCategoryGap="18%">
              <CartesianGrid vertical={false} stroke="var(--grid)" />
              <XAxis
                dataKey="day"
                tickFormatter={short}
                tick={{ fill: "var(--text-muted)", fontSize: 11 }}
                axisLine={{ stroke: "var(--axis)" }}
                tickLine={false}
                minTickGap={24}
              />
              <YAxis
                allowDecimals={false}
                tick={{ fill: "var(--text-muted)", fontSize: 11 }}
                axisLine={false}
                tickLine={false}
              />
              <Tooltip
                content={(p) => <TrendTooltip active={p.active} payload={p.payload} label={p.label} />}
                cursor={{ fill: "var(--surface-2)" }}
              />
              {SERIES.map((s, i) => (
                <Bar
                  key={s.key}
                  dataKey={s.key}
                  stackId="d"
                  fill={s.color}
                  stroke="var(--surface)"
                  strokeWidth={2}
                  radius={i === SERIES.length - 1 ? [4, 4, 0, 0] : 0}
                  isAnimationActive={false}
                />
              ))}
            </BarChart>
          </ResponsiveContainer>
        </div>
      )}
    </div>
  );
}

/** Ranked horizontal bars in plain HTML: one series, so one colour, with the value printed at the end. */
export function BarList({
  items,
  format = (n) => String(n),
  renderLabel,
}: {
  items: { key: string; label: string; value: number; href?: string }[];
  format?: (n: number) => string;
  renderLabel?: (item: { key: string; label: string }) => React.ReactNode;
}) {
  const max = Math.max(1, ...items.map((i) => i.value));
  return (
    <ul className="space-y-2.5">
      {items.map((item) => (
        <li key={item.key} className="group" title={`${item.label}: ${format(item.value)}`}>
          <div className="mb-1 flex items-baseline justify-between gap-3 text-[13px]">
            <span className="truncate text-fg">{renderLabel ? renderLabel(item) : item.label}</span>
            <span className="num shrink-0 text-muted">{format(item.value)}</span>
          </div>
          <div className="h-1.5 rounded-full bg-surface-2">
            <div
              className="h-full rounded-full bg-accent transition-[width] group-hover:bg-accent-strong"
              style={{ width: `${(item.value / max) * 100}%` }}
            />
          </div>
        </li>
      ))}
    </ul>
  );
}
