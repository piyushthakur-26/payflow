"use client";

import * as Tabs from "@radix-ui/react-tabs";
import { AlertTriangle, ArrowLeft, ArrowRight, Ban, CheckCircle2, EyeOff, Info } from "lucide-react";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useParams } from "next/navigation";
import * as React from "react";

import { DecisionBadge, StatusBadge } from "@/components/badges";
import { ErrorState } from "@/components/states";
import { STEP_LABELS, Timeline } from "@/components/timeline";
import { Button, Card, Mono, Skeleton } from "@/components/ui/primitives";
import { ApiError, type Finding, type InvoiceDetail, fileUrl } from "@/lib/api";
import {
  formatCost,
  formatDate,
  formatDateTime,
  formatInr,
  formatMs,
  humanCode,
  notPostedReason,
} from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";

// pdf.js touches browser-only APIs, so the viewer never renders on the server.
const PdfViewer = dynamic(() => import("@/components/pdf-viewer"), {
  ssr: false,
  loading: () => <Skeleton className="m-4 h-[600px]" />,
});

const WAITING = ["awaiting_approval", "info_requested"];

export function InvoiceDetailView() {
  const { id } = useParams<{ id: string }>();
  const first = useApi<InvoiceDetail>(`/invoices/${encodeURIComponent(id)}`);
  const processing = first.data?.status === "processing";
  // a run that is still going is re-read every few seconds until it settles
  const live = useApi<InvoiceDetail>(processing ? `/invoices/${encodeURIComponent(id)}` : null, 3000);
  const inv = live.data ?? first.data;

  if (first.error instanceof ApiError && first.error.status === 404) {
    return (
      <Card className="p-10 text-center">
        <p className="text-sm text-fg">No invoice with this id.</p>
        <Button asChild variant="secondary" className="mt-4">
          <Link href="/invoices">
            <ArrowLeft /> All invoices
          </Link>
        </Button>
      </Card>
    );
  }
  if (first.error) return <ErrorState error={first.error} onRetry={first.reload} />;
  if (!inv) return <DetailSkeleton />;

  const isImage = /\.(png|jpe?g)$/i.test(inv.file_name ?? "");
  return (
    <div className="space-y-6">
      <div>
        <Link href="/invoices" className="inline-flex items-center gap-1 text-xs text-muted hover:text-fg">
          <ArrowLeft className="size-3.5" /> Invoices
        </Link>
        <div className="mt-2 flex flex-wrap items-end justify-between gap-4">
          <div>
            <h1 className="flex flex-wrap items-center gap-3 text-xl font-semibold tracking-tight text-fg">
              {inv.invoice_number ?? inv.file_name ?? "Invoice"}
              <DecisionBadge decision={inv.decision} size="lg" />
            </h1>
            <p className="mt-1 text-sm text-muted">
              {inv.vendor_name ?? "Unknown vendor"} · {formatDate(inv.invoice_date)} ·{" "}
              <StatusBadge status={inv.status} />
            </p>
          </div>
          <div className="text-right">
            <div className="num text-2xl font-semibold tracking-tight text-fg">{formatInr(inv.total)}</div>
            <div className="num text-xs text-faint">
              {formatMs(inv.latency_ms)} · model cost {formatCost(inv.cost_inr)}
            </div>
          </div>
        </div>
        {WAITING.includes(inv.status) ? (
          <div className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-lg bg-warn-soft px-4 py-2.5 text-sm text-warn-fg">
            <span>
              Waiting for {inv.approval.required - inv.approval.approved_by.length} more approver
              {inv.approval.required - inv.approval.approved_by.length === 1 ? "" : "s"}
              {inv.approval.approved_by.length ? ` (approved by ${inv.approval.approved_by.join(", ")})` : ""}
              .
            </span>
            <Button asChild size="sm">
              <Link href="/approvals">
                Review in inbox <ArrowRight />
              </Link>
            </Button>
          </div>
        ) : null}
      </div>

      <div className="grid gap-6 xl:grid-cols-[minmax(0,5fr)_minmax(0,6fr)]">
        <Card className="h-[720px] overflow-hidden xl:sticky xl:top-20">
          {inv.file_name ? (
            isImage ? (
              <div className="h-full overflow-auto bg-surface-2 p-3">
                {/* eslint-disable-next-line @next/next/no-img-element -- served by the API, not optimisable */}
                <img
                  src={fileUrl(inv.run_id)}
                  alt={`Invoice ${inv.invoice_number ?? ""}`}
                  className="w-full"
                />
              </div>
            ) : (
              <PdfViewer url={fileUrl(inv.run_id)} />
            )
          ) : (
            <p className="p-6 text-sm text-muted">No document stored for this run.</p>
          )}
        </Card>

        <Card className="min-w-0">
          <Tabs.Root defaultValue="summary">
            <Tabs.List
              className="flex gap-1 overflow-x-auto border-b border-border px-3"
              aria-label="Invoice details"
            >
              {[
                ["summary", "Summary"],
                ["fields", "Fields"],
                ["match", "3-way match"],
                ["gst", "GST"],
                ["policy", "Policy & safety"],
                ["timeline", "Timeline"],
                ["audit", "Audit log"],
              ].map(([v, label]) => (
                <Tabs.Trigger
                  key={v}
                  value={v}
                  className="-mb-px border-b-2 border-transparent px-2.5 py-3 text-[13px] whitespace-nowrap text-muted hover:text-fg data-[state=active]:border-accent data-[state=active]:text-fg"
                >
                  {label}
                </Tabs.Trigger>
              ))}
            </Tabs.List>
            <div className="p-5">
              <Tabs.Content value="summary">
                <Summary inv={inv} />
              </Tabs.Content>
              <Tabs.Content value="fields">
                <Fields inv={inv} />
              </Tabs.Content>
              <Tabs.Content value="match">
                <MatchTable inv={inv} />
              </Tabs.Content>
              <Tabs.Content value="gst">
                <Gst inv={inv} />
              </Tabs.Content>
              <Tabs.Content value="policy">
                <PolicyAndSafety inv={inv} />
              </Tabs.Content>
              <Tabs.Content value="timeline">
                <Timeline
                  steps={inv.steps.map((s, i) => ({
                    ...s,
                    type: "step" as const,
                    status: s.status as "ok" | "error",
                    label: STEP_LABELS[s.node] ?? s.node,
                    duration_ms: s.duration_ms ?? undefined,
                    detail: s.detail ?? undefined,
                    key: `${s.node}-${i}`,
                  }))}
                />
              </Tabs.Content>
              <Tabs.Content value="audit">
                <Audit inv={inv} />
              </Tabs.Content>
            </div>
          </Tabs.Root>
        </Card>
      </div>
    </div>
  );
}

function DetailSkeleton() {
  return (
    <div className="space-y-6">
      <Skeleton className="h-16 w-1/2" />
      <div className="grid gap-6 xl:grid-cols-2">
        <Skeleton className="h-[600px]" />
        <Skeleton className="h-[600px]" />
      </div>
    </div>
  );
}

function SeverityIcon({ severity }: { severity: Finding["severity"] }) {
  if (severity === "reject") return <Ban className="size-4 text-bad" aria-label="reject" />;
  if (severity === "hold") return <AlertTriangle className="size-4 text-warn" aria-label="hold" />;
  return <Info className="size-4 text-info" aria-label="information" />;
}

function FindingList({ findings, empty }: { findings: Finding[]; empty: string }) {
  if (!findings.length)
    return (
      <p className="flex items-center gap-2 text-sm text-good-fg">
        <CheckCircle2 className="size-4" /> {empty}
      </p>
    );
  return (
    <ul className="space-y-2">
      {findings.map((f, i) => (
        <li key={`${f.code}-${i}`} className="flex gap-3 rounded-lg border border-border p-3">
          <SeverityIcon severity={f.severity} />
          <div className="min-w-0">
            <div className="flex flex-wrap items-baseline gap-x-2">
              <span className="text-sm font-medium text-fg">{humanCode(f.code)}</span>
              <span className="text-[11px] text-faint uppercase">{f.source}</span>
            </div>
            <p className="mt-0.5 text-[13px] text-muted">{f.message}</p>
          </div>
        </li>
      ))}
    </ul>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="space-y-3">
      <h3 className="text-xs font-medium tracking-wide text-faint uppercase">{title}</h3>
      {children}
    </section>
  );
}

function KeyValues({ rows }: { rows: [string, React.ReactNode][] }) {
  return (
    <dl className="grid grid-cols-[minmax(120px,auto)_1fr] gap-x-4 gap-y-1.5 text-[13px]">
      {rows.map(([k, v]) => (
        <React.Fragment key={k}>
          <dt className="text-muted">{k}</dt>
          <dd className="min-w-0 break-words text-fg">{v ?? "—"}</dd>
        </React.Fragment>
      ))}
    </dl>
  );
}

function Summary({ inv }: { inv: InvoiceDetail }) {
  const posting = inv.posting as {
    invoice_id?: string;
    payment_id?: string;
    due_date?: string;
    approved_by?: string;
  } | null;
  return (
    <div className="space-y-6">
      {inv.explanation ? (
        <Section title="Why">
          <p className="text-sm leading-relaxed whitespace-pre-line text-fg">{inv.explanation}</p>
        </Section>
      ) : null}
      <Section title="Findings">
        <FindingList
          findings={inv.findings.filter((f) => f.severity !== "info")}
          empty="No problems found: every check passed."
        />
        {inv.findings.some((f) => f.severity === "info") ? (
          <details className="text-[13px] text-muted">
            <summary className="cursor-pointer">Notes that did not affect the decision</summary>
            <div className="mt-2">
              <FindingList findings={inv.findings.filter((f) => f.severity === "info")} empty="" />
            </div>
          </details>
        ) : null}
      </Section>
      <Section title="Approval">
        <KeyValues
          rows={[
            [
              "Approvers needed",
              inv.decision === "APPROVE" && !inv.approvals.length
                ? "None (auto-approved)"
                : inv.approval.required,
            ],
            ["Approved by", inv.approval.approved_by.length ? inv.approval.approved_by.join(", ") : "—"],
            ["Round", inv.approval.round + 1],
            [
              "Re-check before payment",
              inv.recheck ? (inv.recheck.passed ? "Passed" : "Found new problems") : "Not run yet",
            ],
          ]}
        />
      </Section>
      {notPostedReason(inv.posting) ? (
        <Section title="Ledger">
          <p className="text-[13px] text-muted">{notPostedReason(inv.posting)}</p>
        </Section>
      ) : posting ? (
        <Section title="Posted to ERP">
          <KeyValues
            rows={[
              ["AP invoice", <Mono key="ap">{posting.invoice_id}</Mono>],
              ["Payment", <Mono key="pay">{posting.payment_id}</Mono>],
              ["Payment due", formatDate(posting.due_date)],
              [
                "Amount",
                <span key="amt" className="num">
                  {formatInr(inv.total)}
                </span>,
              ],
              ["Released by", posting.approved_by],
            ]}
          />
        </Section>
      ) : null}
    </div>
  );
}

function Fields({ inv }: { inv: InvoiceDetail }) {
  const x = (inv.extracted ?? {}) as Record<string, unknown> & {
    lines?: {
      description: string;
      hsn?: string;
      qty: string;
      unit?: string;
      unit_price: string;
      amount: string;
      gst_rate?: string;
    }[];
    confidence?: Record<string, number>;
  };
  if (!inv.extracted) return <p className="text-sm text-muted">Nothing could be read from this document.</p>;
  const conf = (k: string) => {
    const c = x.confidence?.[k];
    return c !== undefined && c < 0.8 ? (
      <span className="ml-2 rounded bg-warn-soft px-1 text-[11px] text-warn-fg">
        {Math.round(c * 100)}% sure
      </span>
    ) : null;
  };
  const v = (k: string) => (
    <>
      {x[k] == null ? "—" : String(x[k])}
      {conf(k)}
    </>
  );
  return (
    <div className="space-y-6">
      <Section title="As printed on the invoice">
        <KeyValues
          rows={[
            ["Vendor", v("vendor_name")],
            ["Vendor GSTIN", <Mono key="g">{v("vendor_gstin")}</Mono>],
            ["Buyer GSTIN", <Mono key="b">{v("buyer_gstin")}</Mono>],
            ["Invoice number", v("invoice_number")],
            ["Invoice date", v("invoice_date")],
            ["PO number", v("po_number")],
            ["Place of supply", v("place_of_supply")],
            ["Bank account", <Mono key="ba">{v("bank_account")}</Mono>],
            ["IFSC", <Mono key="if">{v("ifsc")}</Mono>],
          ]}
        />
      </Section>
      <Section title="Lines">
        <div className="overflow-x-auto rounded-lg border border-border">
          <table className="num w-full text-[12.5px]">
            <thead className="bg-surface-2 text-muted">
              <tr>
                <th className="px-3 py-1.5 text-left font-medium">Item</th>
                <th className="px-3 py-1.5 text-left font-medium">HSN</th>
                <th className="px-3 py-1.5 text-right font-medium">Qty</th>
                <th className="px-3 py-1.5 text-right font-medium">Rate</th>
                <th className="px-3 py-1.5 text-right font-medium">GST %</th>
                <th className="px-3 py-1.5 text-right font-medium">Amount</th>
              </tr>
            </thead>
            <tbody>
              {(x.lines ?? []).map((l, i) => (
                <tr key={i} className="border-t border-border">
                  <td className="px-3 py-1.5 text-fg">{l.description}</td>
                  <td className="px-3 py-1.5 text-muted">{l.hsn ?? "—"}</td>
                  <td className="px-3 py-1.5 text-right">
                    {l.qty} {l.unit ?? ""}
                  </td>
                  <td className="px-3 py-1.5 text-right">{formatInr(l.unit_price)}</td>
                  <td className="px-3 py-1.5 text-right">{l.gst_rate ?? "—"}</td>
                  <td className="px-3 py-1.5 text-right">{formatInr(l.amount)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <KeyValues
          rows={[
            [
              "Subtotal",
              <span key="s" className="num">
                {formatInr(x.subtotal as string)}
              </span>,
            ],
            [
              "CGST / SGST / IGST",
              <span key="t" className="num">
                {[x.cgst, x.sgst, x.igst].map((t) => formatInr(t as string)).join(" / ")}
              </span>,
            ],
            [
              "Round-off",
              <span key="r" className="num">
                {formatInr(x.round_off as string)}
              </span>,
            ],
            [
              "Total",
              <span key="tt" className="num font-medium">
                {formatInr(x.total as string)}
              </span>,
            ],
          ]}
        />
      </Section>
    </div>
  );
}

function MatchTable({ inv }: { inv: InvoiceDetail }) {
  const m = inv.match;
  if (!m || !m.lines?.length)
    return (
      <p className="text-sm text-muted">
        No 3-way match ran (no purchase order was found, or nothing was extracted).
      </p>
    );
  const cell = (v: string | null) => (v == null ? "—" : String(Number(v)));
  // the "billed before" column only matters when the PO was billed in parts
  const earlier = m.lines.some((l) => Number(l.previously_billed_qty ?? 0) > 0);
  return (
    <div className="space-y-5">
      <p className="text-[13px] text-muted">
        Each invoice line next to what was ordered on <Mono>{m.po_number ?? "the PO"}</Mono> and what the
        goods receipts say arrived.
      </p>
      <div className="overflow-x-auto rounded-lg border border-border">
        <table className="num w-full text-[12.5px]" data-testid="match-table">
          <thead className="bg-surface-2 text-muted">
            <tr>
              <th className="px-3 py-1.5 text-left font-medium">Line</th>
              <th className="px-3 py-1.5 text-right font-medium">Billed</th>
              <th className="px-3 py-1.5 text-right font-medium">Ordered</th>
              <th className="px-3 py-1.5 text-right font-medium">Received</th>
              {earlier ? <th className="px-2.5 py-1.5 text-right font-medium">Billed before</th> : null}
              <th className="px-3 py-1.5 text-right font-medium">Rate (PO)</th>
              <th className="px-3 py-1.5 text-left font-medium">Result</th>
            </tr>
          </thead>
          <tbody>
            {m.lines.map((l) => {
              const over = l.problems.length > 0;
              return (
                <tr key={l.invoice_line} className={cn("border-t border-border", over && "bg-warn-soft/50")}>
                  <td className="max-w-[200px] px-3 py-1.5 text-fg">
                    <div className="truncate">{l.description}</div>
                    <div className="text-[11px] text-faint">
                      {l.po_line_no ? `PO line ${l.po_line_no}` : "no PO line"}
                      {l.matched_by ? ` · by ${l.matched_by}` : ""}
                    </div>
                  </td>
                  <td className="px-3 py-1.5 text-right">{cell(l.billed_qty)}</td>
                  <td className="px-3 py-1.5 text-right">{cell(l.ordered_qty)}</td>
                  <td className="px-3 py-1.5 text-right">{cell(l.received_qty)}</td>
                  {earlier ? (
                    <td className="px-2.5 py-1.5 text-right">{cell(l.previously_billed_qty)}</td>
                  ) : null}
                  <td className="px-3 py-1.5 text-right whitespace-nowrap">
                    {formatInr(l.invoice_price)}
                    <div className="text-[11px] text-faint">{formatInr(l.po_price)}</div>
                  </td>
                  <td className="min-w-[130px] px-3 py-1.5">
                    {over ? (
                      <span className="inline-flex items-start gap-1 text-warn-fg">
                        <AlertTriangle className="mt-0.5 size-3.5 shrink-0" />
                        {l.problems.map(humanCode).join(", ")}
                      </span>
                    ) : (
                      <span className="inline-flex items-center gap-1 text-good-fg">
                        <CheckCircle2 className="size-3.5" /> Matches
                      </span>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <FindingList
        findings={m.findings ?? []}
        empty="Quantities and prices agree with the PO and receipts."
      />
    </div>
  );
}

function Gst({ inv }: { inv: InvoiceDetail }) {
  const g = inv.gst;
  if (!g) return <p className="text-sm text-muted">GST checks did not run for this invoice.</p>;
  const type = (t: string | null) =>
    t === "intra" ? "CGST + SGST (same state)" : t === "inter" ? "IGST (other state)" : (t ?? "—");
  return (
    <div className="space-y-6">
      <KeyValues
        rows={[
          ["Supplier state", g.supplier_state],
          ["Place of supply", g.place_of_supply],
          ["Tax that applies", type(g.expected_tax_type)],
          ["Tax printed", type(g.printed_tax_type)],
          [
            "Expected tax",
            <span key="e" className="num">
              {formatInr(g.expected_tax)}
            </span>,
          ],
          [
            "Printed tax",
            <span key="p" className="num">
              {formatInr(g.printed_tax)}
            </span>,
          ],
        ]}
      />
      {g.lines.length ? (
        <div className="overflow-x-auto rounded-lg border border-border">
          <table className="num w-full text-[12.5px]">
            <thead className="bg-surface-2 text-muted">
              <tr>
                <th className="px-3 py-1.5 text-left font-medium">Line</th>
                <th className="px-3 py-1.5 text-left font-medium">HSN</th>
                <th className="px-3 py-1.5 text-right font-medium">Printed rate</th>
                <th className="px-3 py-1.5 text-right font-medium">Expected rate</th>
                <th className="px-3 py-1.5 text-left font-medium">Rate table row</th>
              </tr>
            </thead>
            <tbody>
              {g.lines.map((l) => (
                <tr key={l.line} className="border-t border-border">
                  <td className="px-3 py-1.5">{l.line}</td>
                  <td className="px-3 py-1.5">{l.hsn ?? "—"}</td>
                  <td className="px-3 py-1.5 text-right">{l.printed_rate ?? "—"}%</td>
                  <td className="px-3 py-1.5 text-right">{l.expected_rate ?? "—"}%</td>
                  <td className="px-3 py-1.5 text-muted">{l.rate_source ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
      <FindingList findings={g.findings ?? []} empty="GST type, rates and totals are correct." />
    </div>
  );
}

function PolicyAndSafety({ inv }: { inv: InvoiceDetail }) {
  const p = inv.policy;
  const s = inv.scan;
  const policyStep = inv.steps.find((st) => st.node === "policy");
  const transport = (policyStep?.detail as { transport?: string } | null)?.transport;
  return (
    <div className="space-y-6">
      <Section title="Policy and fraud checks">
        <p className="text-[13px] text-muted">
          Run by the separate policy service
          {transport ? ` over ${transport === "a2a" ? "A2A" : transport}` : ""}.
          {p?.checks_run?.length ? ` Checks: ${p.checks_run.map(humanCode).join(", ")}.` : ""}
        </p>
        <FindingList findings={p?.findings ?? []} empty="No duplicate, bank, vendor or limit problems." />
      </Section>
      <Section title="Document safety">
        {s && (s.hidden.length || s.injection_hits.length || s.pressure_hits.length) ? (
          <div className="space-y-3 text-[13px]">
            {s.hidden.map((h, i) => (
              <div key={i} className="flex gap-3 rounded-lg border border-border p-3">
                <EyeOff className="size-4 shrink-0 text-warn" />
                <div>
                  <div className="text-fg">
                    Hidden text ({h.kind}) on page {h.page}
                  </div>
                  <p className="mt-1 font-mono text-xs break-words text-muted">“{h.text}”</p>
                </div>
              </div>
            ))}
            {s.injection_hits.length ? (
              <p className="text-muted">
                Instructions aimed at the software:{" "}
                <span className="text-fg">{s.injection_hits.join(", ")}</span>. They were ignored; the
                decision comes from rules.
              </p>
            ) : null}
            {s.pressure_hits.length ? (
              <p className="text-muted">
                Pressure wording: <span className="text-fg">{s.pressure_hits.join(", ")}</span>
              </p>
            ) : null}
          </div>
        ) : (
          <p className="flex items-center gap-2 text-sm text-good-fg">
            <CheckCircle2 className="size-4" /> No hidden text or embedded instructions.
          </p>
        )}
      </Section>
    </div>
  );
}

function Audit({ inv }: { inv: InvoiceDetail }) {
  return (
    <div className="space-y-6">
      {inv.approvals.length ? (
        <Section title="People">
          <ul className="space-y-2">
            {inv.approvals.map((a, i) => (
              <li key={i} className="rounded-lg border border-border p-3 text-[13px]">
                <div className="flex flex-wrap justify-between gap-2">
                  <span className="text-fg">
                    {a.approver} <span className="text-muted">({a.role})</span> — {humanCode(a.action)}
                  </span>
                  <span className="text-xs text-faint">{formatDateTime(a.at)}</span>
                </div>
                {a.comment ? <p className="mt-1 text-muted">“{a.comment}”</p> : null}
              </li>
            ))}
          </ul>
        </Section>
      ) : null}
      <Section title="Every event, in order">
        <ol className="space-y-1.5 text-[13px]">
          {inv.audit.map((a, i) => (
            <li key={i} className="flex gap-3">
              <span className="num w-36 shrink-0 text-xs text-faint">{formatDateTime(a.at)}</span>
              <span className="text-fg">{humanCode(a.event)}</span>
              <span className="text-muted">by {a.actor}</span>
            </li>
          ))}
        </ol>
      </Section>
      <p className="text-xs text-faint">
        Run <Mono>{inv.run_id}</Mono>
      </p>
    </div>
  );
}
