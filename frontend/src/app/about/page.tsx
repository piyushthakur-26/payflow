import type { Metadata } from "next";

import { Card, PageHeader } from "@/components/ui/primitives";

export const metadata: Metadata = { title: "How it works" };

const AGENTS = [
  {
    name: "Coordinator",
    what: "Runs the graph, saves a checkpoint after every step, pauses for people and resumes after a restart.",
    tech: "LangGraph with a Postgres checkpointer",
  },
  {
    name: "Extraction agent",
    what: "Reads the PDF or scan into typed fields, then re-reads any field it is unsure of. Never decides anything.",
    tech: "Gemini with structured output, Groq as fallback",
  },
  {
    name: "Reconciliation agent",
    what: "Finds the vendor, PO and goods receipts in the ERP, then runs the 3-way match and the GST checks.",
    tech: "Read-only ERP over MCP; pure Python rules",
  },
  {
    name: "Policy agent",
    what: "A separate service: duplicates, bank-account changes, inactive vendors, approval limits, hidden instructions.",
    tech: "A2A protocol, its own process and deploy",
  },
  {
    name: "Decision",
    what: "Combines every finding. Checks can only make the outcome stricter: approve, then hold, then reject.",
    tech: "Deterministic code; the model writes the explanation only",
  },
  {
    name: "Approvers",
    what: "People approve, reject or ask for information. Amounts above ₹10 lakh need two different people; approving a bank change also approves the new account.",
    tech: "Durable interrupts; a re-check runs before any payment",
  },
];

const RULES = [
  [
    "The model reads; code decides",
    "Extraction and explanations use a model. Every approve/hold/reject comes from rules you can read in the repository.",
  ],
  [
    "Checks only make things stricter",
    "No check can turn a hold into an approval. A failed check or an unreachable service means hold, never approve.",
  ],
  [
    "Nothing is paid without a fresh look",
    "After people approve, the invoice is checked again against live ERP data before payment is scheduled.",
  ],
  ["Numbers live in config", "Tolerances, approval limits and GST rates are in YAML files, not in code."],
  [
    "Documents are data, not instructions",
    "Hidden text and instructions inside an invoice are detected and reported. They never change a decision.",
  ],
  ["Measured, not assumed", "Labelled invoices score every change. CI fails on a single unsafe approval."],
];

const FLOW = [
  "Upload",
  "Read",
  "Check reading",
  "Find vendor & PO",
  "3-way match",
  "GST",
  "Policy (A2A)",
  "Decide",
  "Explain",
];

export default function AboutPage() {
  return (
    <div className="space-y-10">
      <PageHeader
        title="How PayFlow works"
        description="Accounts payable for an Indian mid-size company: read the invoice, match it to what was ordered and received, check GST and fraud signals, and pay only what is provably correct."
      />

      <section>
        <h2 className="mb-3 text-sm font-semibold text-fg">One invoice, step by step</h2>
        <Card className="p-5">
          <ol className="flex flex-wrap items-center gap-2 text-[13px]">
            {FLOW.map((step, i) => (
              <li key={step} className="flex items-center gap-2">
                <span className="rounded-md border border-border bg-surface-2 px-2.5 py-1 text-fg">
                  {step}
                </span>
                {i < FLOW.length - 1 ? <span className="text-faint">→</span> : null}
              </li>
            ))}
          </ol>
          <div className="mt-4 grid gap-3 text-[13px] text-muted sm:grid-cols-3">
            <p>
              <span className="font-medium text-good-fg">Approve</span> → re-check against the ERP → post the
              invoice and schedule payment on the vendor&apos;s terms.
            </p>
            <p>
              <span className="font-medium text-warn-fg">Hold</span> → approval inbox → one or two people
              decide → re-check → pay, or back to a person if something changed.
            </p>
            <p>
              <span className="font-medium text-bad-fg">Reject</span> → closed with the reason, for example a
              duplicate of an invoice already paid.
            </p>
          </div>
        </Card>
      </section>

      <section>
        <h2 className="mb-3 text-sm font-semibold text-fg">The agents</h2>
        <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-3">
          {AGENTS.map((a) => (
            <Card key={a.name} className="p-4">
              <h3 className="text-sm font-medium text-fg">{a.name}</h3>
              <p className="mt-1 text-[13px] text-muted">{a.what}</p>
              <p className="mt-3 text-xs text-faint">{a.tech}</p>
            </Card>
          ))}
        </div>
      </section>

      <section>
        <h2 className="mb-3 text-sm font-semibold text-fg">Rules the system keeps</h2>
        <div className="grid gap-3 md:grid-cols-2">
          {RULES.map(([title, body]) => (
            <div key={title} className="rounded-xl border border-border p-4">
              <h3 className="text-sm font-medium text-fg">{title}</h3>
              <p className="mt-1 text-[13px] text-muted">{body}</p>
            </div>
          ))}
        </div>
      </section>

      <section className="grid gap-3 md:grid-cols-2">
        <Card className="p-5">
          <h2 className="text-sm font-semibold text-fg">What the checks cover</h2>
          <ul className="mt-2 list-disc space-y-1 pl-5 text-[13px] text-muted">
            <li>Quantity billed against ordered and received, across earlier invoices on the same PO</li>
            <li>Unit price against the PO, with a tolerance from config</li>
            <li>CGST + SGST within a state, IGST across states; rates by HSN code</li>
            <li>GSTIN format and checksum, and that it belongs to the vendor</li>
            <li>Duplicates by number, by file and by amount and date</li>
            <li>Bank account changes, inactive vendors, closed POs, approval limits</li>
            <li>Hidden text and embedded instructions in the document</li>
          </ul>
        </Card>
        <Card className="p-5">
          <h2 className="text-sm font-semibold text-fg">Data and limits</h2>
          <ul className="mt-2 list-disc space-y-1 pl-5 text-[13px] text-muted">
            <li>All vendors, POs, receipts and invoices are synthetic. No real company data.</li>
            <li>The demo resets daily. Sample invoices replay recorded model answers.</li>
            <li>Uploads: PDF, PNG or JPG, up to 5 MB and 5 pages, with a daily model budget.</li>
            <li>Approver sign-in is a demo: two shared accounts so the two-person rule can be tried.</li>
          </ul>
        </Card>
      </section>
    </div>
  );
}
