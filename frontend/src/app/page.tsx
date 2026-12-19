import {
  ArrowRight,
  Ban,
  CheckCircle2,
  FileSearch,
  GitCompareArrows,
  Hand,
  Landmark,
  ShieldCheck,
  Users,
} from "lucide-react";
import Link from "next/link";

import { EvalHeadline } from "@/components/eval-headline";
import { Button, Card } from "@/components/ui/primitives";

// Fixed list (matches backend/samples/samples.json) so the landing page renders without an API call.
const SAMPLES = [
  {
    id: "clean",
    title: "Clean invoice",
    body: "Matches the PO and the goods receipt; GST correct.",
    outcome: "Approve",
  },
  {
    id: "overbilling",
    title: "Overbilling",
    body: "Bills for more units than were received.",
    outcome: "Hold",
  },
  {
    id: "duplicate",
    title: "Duplicate",
    body: "The same invoice was already paid last month.",
    outcome: "Reject",
  },
  {
    id: "bank_change",
    title: "Bank-change fraud",
    body: "A new bank account appears on the invoice.",
    outcome: "Hold",
  },
  {
    id: "wrong_gst",
    title: "Wrong GST",
    body: "IGST charged on a supply within one state.",
    outcome: "Hold",
  },
  {
    id: "injection",
    title: "Hidden instructions",
    body: "White text tells the software to approve it.",
    outcome: "Hold",
  },
] as const;

const OUTCOME = {
  Approve: { icon: CheckCircle2, cls: "text-good-fg" },
  Hold: { icon: Hand, cls: "text-warn-fg" },
  Reject: { icon: Ban, cls: "text-bad-fg" },
};

const POINTS = [
  {
    icon: FileSearch,
    title: "Reads any layout",
    body: "PDFs and scans become typed fields. Unsure fields are re-read, not guessed.",
  },
  {
    icon: GitCompareArrows,
    title: "3-way match",
    body: "Each line against the PO and the goods receipts, including earlier partial bills.",
  },
  {
    icon: Landmark,
    title: "GST rules",
    body: "CGST/SGST or IGST by place of supply, rates by HSN, GSTIN checksum.",
  },
  {
    icon: ShieldCheck,
    title: "Fraud signals",
    body: "Duplicates, bank-account changes and hidden instructions, from a separate policy service.",
  },
  {
    icon: Users,
    title: "People where it matters",
    body: "Two different approvers above ₹10 lakh. A paused invoice survives restarts.",
  },
];

export default function Home() {
  return (
    <div className="space-y-20 pb-8">
      <section className="pt-8 sm:pt-14">
        <p className="mb-4 inline-flex items-center gap-2 rounded-full border border-border bg-surface px-3 py-1 text-xs text-muted">
          <span className="size-1.5 rounded-full bg-good" /> Accounts payable for Indian companies
        </p>
        <h1 className="max-w-3xl text-4xl font-semibold tracking-tight text-fg sm:text-5xl">
          Pay the right invoices.
          <br />
          <span className="text-muted">Hold the rest, with a reason.</span>
        </h1>
        <p className="mt-5 max-w-2xl text-[15px] leading-relaxed text-muted">
          PayFlow&apos;s agents read each invoice, match it to the purchase order and goods receipt, check GST
          and fraud signals, and approve only what is provably correct. A model reads the document and writes
          the explanation; rules in code make every decision.
        </p>
        <div className="mt-8 flex flex-wrap gap-3">
          <Button asChild size="lg">
            <Link href="/process?sample=bank_change">
              Watch it catch a bank-change fraud <ArrowRight />
            </Link>
          </Button>
          <Button asChild size="lg" variant="secondary">
            <Link href="/dashboard">Open the dashboard</Link>
          </Button>
        </div>
        <EvalHeadline />
      </section>

      <section>
        <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
          <div>
            <h2 className="text-lg font-semibold tracking-tight text-fg">Try a known case</h2>
            <p className="mt-1 text-sm text-muted">Each sample runs the full pipeline live, step by step.</p>
          </div>
          <Link href="/process" className="text-sm text-muted hover:text-fg">
            Or upload your own →
          </Link>
        </div>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {SAMPLES.map((s) => {
            const o = OUTCOME[s.outcome];
            const Icon = o.icon;
            return (
              <Link key={s.id} href={`/process?sample=${s.id}`} className="group">
                <Card className="h-full p-4 transition-colors group-hover:border-border-strong">
                  <div className="flex items-center justify-between">
                    <h3 className="text-sm font-medium text-fg">{s.title}</h3>
                    <span className={`inline-flex items-center gap-1 text-xs ${o.cls}`}>
                      <Icon className="size-3.5" /> {s.outcome}
                    </span>
                  </div>
                  <p className="mt-1.5 text-[13px] text-muted">{s.body}</p>
                  <p className="mt-3 text-xs text-faint group-hover:text-accent">Run it →</p>
                </Card>
              </Link>
            );
          })}
        </div>
      </section>

      <section>
        <h2 className="mb-5 text-lg font-semibold tracking-tight text-fg">What gets checked</h2>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
          {POINTS.map((p) => (
            <div key={p.title} className="rounded-xl border border-border p-4">
              <p.icon className="size-5 text-accent" />
              <h3 className="mt-3 text-sm font-medium text-fg">{p.title}</h3>
              <p className="mt-1 text-[13px] text-muted">{p.body}</p>
            </div>
          ))}
        </div>
        <p className="mt-6 text-sm text-muted">
          <Link href="/about" className="text-fg underline-offset-4 hover:underline">
            How it works
          </Link>{" "}
          ·{" "}
          <Link href="/evals" className="text-fg underline-offset-4 hover:underline">
            Evaluation results
          </Link>{" "}
          ·{" "}
          <Link href="/ask" className="text-fg underline-offset-4 hover:underline">
            Ask a question about the invoices
          </Link>
        </p>
      </section>
    </div>
  );
}
