"use client";

import { ArrowRight, ChevronLeft, ChevronRight, FileText, Search, X } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import * as React from "react";

import { DecisionBadge, ReasonList, StatusBadge } from "@/components/badges";
import { EmptyState, ErrorState } from "@/components/states";
import { Button, Card, Input, PageHeader, Skeleton } from "@/components/ui/primitives";
import type { InvoiceSummary } from "@/lib/api";
import { formatInr, humanCode, timeAgo } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";

const PAGE = 25;
const DECISIONS = ["", "APPROVE", "HOLD", "REJECT"] as const;
const STATUSES = [
  ["", "Any status"],
  ["awaiting_approval,info_requested", "Waiting for people"],
  ["scheduled", "Payment scheduled"],
  ["rejected", "Rejected"],
  ["processing", "Processing"],
] as const;

function InvoiceList() {
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const decision = params.get("decision") ?? "";
  const status = params.get("status") ?? "";
  const reason = params.get("reason") ?? "";
  const q = params.get("q") ?? "";
  const offset = Number(params.get("offset") ?? 0) || 0;
  const [search, setSearch] = React.useState(q);

  const set = React.useCallback(
    (patch: Record<string, string | number | null>) => {
      const next = new URLSearchParams(params.toString());
      for (const [k, v] of Object.entries(patch)) {
        if (v === null || v === "" || v === 0) next.delete(k);
        else next.set(k, String(v));
      }
      if (!("offset" in patch)) next.delete("offset");
      router.replace(`${pathname}${next.size ? `?${next}` : ""}`, {
        scroll: false,
      });
    },
    [params, pathname, router],
  );

  // search as you type, without a request per keystroke
  React.useEffect(() => {
    if (search === q) return;
    const id = setTimeout(() => set({ q: search.trim() }), 300);
    return () => clearTimeout(id);
  }, [search, q, set]);

  const query = new URLSearchParams({
    limit: String(PAGE),
    offset: String(offset),
  });
  if (decision) query.set("decision", decision);
  if (status) query.set("status", status);
  if (reason) query.set("reason", reason);
  if (q) query.set("q", q);
  const { data, error, loading, reload } = useApi<{
    total: number;
    items: InvoiceSummary[];
  }>(`/invoices?${query}`);
  const filtered = Boolean(decision || status || reason || q);

  return (
    <>
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <div className="relative min-w-[220px] flex-1">
          <Search className="pointer-events-none absolute top-2.5 left-3 size-4 text-faint" />
          <Input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Invoice number, vendor or file"
            className="pl-9"
            aria-label="Search invoices"
          />
        </div>
        <div
          className="flex rounded-lg border border-border bg-surface p-0.5"
          role="group"
          aria-label="Decision"
        >
          {DECISIONS.map((d) => (
            <button
              key={d || "all"}
              type="button"
              onClick={() => set({ decision: d })}
              aria-pressed={decision === d}
              className={cn(
                "rounded-md px-3 py-1 text-xs",
                decision === d ? "bg-surface-2 text-fg" : "text-muted hover:text-fg",
              )}
            >
              {d ? humanCode(d) : "All"}
            </button>
          ))}
        </div>
        <select
          value={status}
          onChange={(e) => set({ status: e.target.value })}
          className="h-9 rounded-lg border border-border-strong bg-surface px-2 text-xs text-fg"
          aria-label="Status"
        >
          {STATUSES.map(([v, label]) => (
            <option key={v} value={v}>
              {label}
            </option>
          ))}
        </select>
        {reason ? (
          <button
            type="button"
            onClick={() => set({ reason: null })}
            className="inline-flex h-9 items-center gap-1 rounded-lg border border-accent bg-accent-soft px-3 text-xs text-fg"
          >
            {humanCode(reason)} <X className="size-3.5" />
          </button>
        ) : null}
      </div>

      <Card className="overflow-hidden">
        {error ? (
          <ErrorState error={error} onRetry={reload} className="m-4" />
        ) : !data && loading ? (
          <div className="space-y-2 p-4">
            {Array.from({ length: 8 }).map((_, i) => (
              <Skeleton key={i} className="h-11" />
            ))}
          </div>
        ) : data && data.items.length === 0 ? (
          <EmptyState
            icon={FileText}
            title={filtered ? "No invoices match these filters" : "No invoices yet"}
            body={filtered ? "Try a wider filter." : "Process a sample and it shows up here."}
            action={
              filtered ? (
                <Button variant="secondary" onClick={() => router.replace(pathname)}>
                  Clear filters
                </Button>
              ) : (
                <Button asChild>
                  <Link href="/process">
                    Process a sample <ArrowRight />
                  </Link>
                </Button>
              )
            }
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm" data-testid="invoice-table">
              <thead className="border-b border-border bg-surface-2/50 text-xs text-muted">
                <tr>
                  <th className="px-4 py-2.5 text-left font-medium">Invoice</th>
                  <th className="px-4 py-2.5 text-left font-medium">Vendor</th>
                  <th className="px-4 py-2.5 text-right font-medium">Amount</th>
                  <th className="px-4 py-2.5 text-left font-medium">Decision</th>
                  <th className="px-4 py-2.5 text-left font-medium">Reasons</th>
                  <th className="px-4 py-2.5 text-left font-medium">Status</th>
                  <th className="px-4 py-2.5 text-right font-medium">When</th>
                </tr>
              </thead>
              <tbody className={cn(loading && "opacity-60")}>
                {data?.items.map((inv) => (
                  <tr
                    key={inv.run_id}
                    className="cursor-pointer border-b border-border last:border-0 hover:bg-surface-2/60"
                    onClick={() => router.push(`/invoices/${inv.run_id}`)}
                  >
                    <td className="px-4 py-2.5">
                      <Link
                        href={`/invoices/${inv.run_id}`}
                        className="font-medium text-fg hover:underline"
                        onClick={(e) => e.stopPropagation()}
                      >
                        {inv.invoice_number ?? inv.file_name ?? inv.run_id.slice(0, 8)}
                      </Link>
                      {inv.source === "sample" ? (
                        <span className="ml-2 rounded bg-surface-2 px-1.5 py-0.5 text-[10.5px] text-faint">
                          sample
                        </span>
                      ) : null}
                    </td>
                    <td className="max-w-[220px] truncate px-4 py-2.5 text-muted">
                      {inv.vendor_name ?? "—"}
                    </td>
                    <td className="num px-4 py-2.5 text-right text-fg">{formatInr(inv.total)}</td>
                    <td className="px-4 py-2.5">
                      <DecisionBadge decision={inv.decision} />
                    </td>
                    <td className="px-4 py-2.5">
                      <ReasonList codes={inv.reasons} max={2} />
                    </td>
                    <td className="px-4 py-2.5">
                      <StatusBadge status={inv.status} />
                    </td>
                    <td className="px-4 py-2.5 text-right text-xs whitespace-nowrap text-faint">
                      {timeAgo(inv.created_at)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {data && data.total > PAGE ? (
          <div className="flex items-center justify-between border-t border-border px-4 py-2.5 text-xs text-muted">
            <span className="num">
              {offset + 1}–{Math.min(offset + PAGE, data.total)} of {data.total}
            </span>
            <div className="flex gap-1">
              <Button
                variant="ghost"
                size="sm"
                disabled={offset === 0}
                onClick={() => set({ offset: Math.max(0, offset - PAGE) })}
                aria-label="Previous page"
              >
                <ChevronLeft />
              </Button>
              <Button
                variant="ghost"
                size="sm"
                disabled={offset + PAGE >= data.total}
                onClick={() => set({ offset: offset + PAGE })}
                aria-label="Next page"
              >
                <ChevronRight />
              </Button>
            </div>
          </div>
        ) : null}
      </Card>
    </>
  );
}

export default function InvoicesPage() {
  return (
    <>
      <PageHeader title="Invoices" description="Every invoice the agents have processed, newest first." />
      <React.Suspense fallback={<Skeleton className="h-96" />}>
        <InvoiceList />
      </React.Suspense>
    </>
  );
}
