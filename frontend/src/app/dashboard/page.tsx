"use client";

import { ArrowRight, Clock3, Gauge, Hand, Layers, ShieldCheck, Users } from "lucide-react";
import Link from "next/link";
import * as React from "react";

import { BarList, TrendChart } from "@/components/charts";
import { EmptyState, ErrorState } from "@/components/states";
import { Button, Card, CardHeader, PageHeader, Skeleton } from "@/components/ui/primitives";
import type { Metrics } from "@/lib/api";
import { formatInrShort, formatMs, formatNumber, formatPct, humanCode } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";

const RANGES = [7, 30, 90] as const;

function Tile({
  label,
  value,
  hint,
  icon: Icon,
  loading,
  href,
}: {
  label: string;
  value: React.ReactNode;
  hint?: React.ReactNode;
  icon: React.ComponentType<{ className?: string }>;
  loading?: boolean;
  href?: string;
}) {
  const body = (
    <Card className={cn("h-full p-4", href && "transition-colors hover:border-border-strong")}>
      <div className="flex items-center gap-1.5 text-xs text-muted">
        <Icon className="size-3.5" /> {label}
      </div>
      {loading ? (
        <Skeleton className="mt-2 h-7 w-24" />
      ) : (
        <div className="mt-1.5 text-2xl font-semibold tracking-tight text-fg">{value}</div>
      )}
      {hint ? <div className="mt-1 text-xs text-faint">{hint}</div> : null}
    </Card>
  );
  return href ? <Link href={href}>{body}</Link> : body;
}

export default function DashboardPage() {
  const [days, setDays] = React.useState<(typeof RANGES)[number]>(30);
  const { data, error, loading, reload } = useApi<Metrics>(`/dashboard/metrics?days=${days}`);
  const m = data;
  const busy = loading && !m;

  return (
    <>
      <PageHeader
        title="Dashboard"
        description="What the agents decided, what they held back and why."
        action={
          <div
            className="flex rounded-lg border border-border bg-surface p-0.5"
            role="group"
            aria-label="Date range"
          >
            {RANGES.map((r) => (
              <button
                key={r}
                type="button"
                onClick={() => setDays(r)}
                aria-pressed={days === r}
                className={cn(
                  "rounded-md px-3 py-1 text-xs",
                  days === r ? "bg-surface-2 text-fg" : "text-muted hover:text-fg",
                )}
              >
                Last {r} days
              </button>
            ))}
          </div>
        }
      />

      {error ? (
        <ErrorState error={error} onRetry={reload} />
      ) : m && m.processed === 0 ? (
        <Card>
          <EmptyState
            title={`No invoices processed in the last ${days} days`}
            body="Process a sample invoice and the numbers start here."
            action={
              <Button asChild>
                <Link href="/process">
                  Process a sample <ArrowRight />
                </Link>
              </Button>
            }
          />
        </Card>
      ) : (
        <div className="space-y-6">
          <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
            <Tile icon={Layers} label="Processed" value={formatNumber(m?.processed)} loading={busy} />
            <Tile
              icon={Gauge}
              label="Auto-approved"
              value={formatPct(m?.auto_approved_rate, 0)}
              hint={m ? `${m.auto_approved} without a person` : undefined}
              loading={busy}
            />
            <Tile
              icon={Hand}
              label="Held"
              value={formatNumber(m?.held)}
              hint={m ? `${m.rejected} rejected` : undefined}
              loading={busy}
            />
            <Tile
              icon={ShieldCheck}
              label="Money protected"
              value={formatInrShort(m?.protected_inr)}
              hint="held or rejected for a real problem"
              loading={busy}
            />
            <Tile
              icon={Clock3}
              label="Avg. processing"
              value={formatMs(m?.avg_processing_ms)}
              hint="upload to decision"
              loading={busy}
            />
            <Tile
              icon={Users}
              label="Waiting for people"
              value={formatNumber(m?.waiting)}
              hint="open the inbox"
              loading={busy}
              href="/approvals"
            />
          </div>

          <div className="grid gap-6 lg:grid-cols-3">
            <Card className="lg:col-span-2">
              <CardHeader
                title="Decisions per day"
                description="Every processed invoice, by the decision the rules reached."
              />
              <div className="px-5 pb-5">
                {busy ? <Skeleton className="h-72" /> : <TrendChart data={m?.trend ?? []} />}
              </div>
            </Card>
            <Card>
              <CardHeader title="Top reasons" description="Why invoices were held or rejected." />
              <div className="px-5 pb-5">
                {busy ? (
                  <Skeleton className="h-60" />
                ) : m?.top_reasons.length ? (
                  <BarList
                    items={m.top_reasons.map((r) => ({
                      key: r.code,
                      label: humanCode(r.code),
                      value: r.count,
                    }))}
                    renderLabel={(item) => (
                      <Link href={`/invoices?reason=${item.key}`} className="hover:underline">
                        {item.label}
                      </Link>
                    )}
                  />
                ) : (
                  <p className="py-8 text-center text-sm text-faint">Nothing held yet.</p>
                )}
              </div>
            </Card>
          </div>

          <Card>
            <CardHeader
              title="Vendors with issues"
              description="Vendors whose invoices were held or rejected most often."
            />
            <div className="px-5 pb-5">
              {busy ? (
                <Skeleton className="h-32" />
              ) : m?.vendors_with_issues.length ? (
                <div className="grid gap-x-10 md:grid-cols-2">
                  <BarList
                    items={m.vendors_with_issues.map((v) => ({
                      key: v.vendor,
                      label: v.vendor,
                      value: v.count,
                    }))}
                    renderLabel={(item) => (
                      <Link
                        href={`/invoices?q=${encodeURIComponent(item.label)}`}
                        className="hover:underline"
                      >
                        {item.label}
                      </Link>
                    )}
                  />
                </div>
              ) : (
                <p className="py-6 text-center text-sm text-faint">No vendor problems in this period.</p>
              )}
            </div>
          </Card>
        </div>
      )}
    </>
  );
}
