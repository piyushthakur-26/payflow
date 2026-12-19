"use client";

import { ArrowUp, Database, Loader2, Sparkles } from "lucide-react";
import Link from "next/link";
import * as React from "react";

import { DecisionBadge } from "@/components/badges";
import { ErrorState } from "@/components/states";
import { Button, Card, Input, PageHeader } from "@/components/ui/primitives";
import { type AskAnswer, type Decision, postJson } from "@/lib/api";
import { formatInr, humanCode } from "@/lib/format";

const EXAMPLES = [
  "Why was the bank-change invoice held?",
  "Which vendors had the most problems this month?",
  "What are the top reasons for holds?",
  "How much money did we hold back in the last 30 days?",
  "Show rejected invoices",
];

interface Turn {
  question: string;
  answer?: AskAnswer;
  error?: unknown;
}

function Cell({ k, v }: { k: string; v: unknown }) {
  if (v == null) return <>—</>;
  if (k === "decision") return <DecisionBadge decision={v as Decision} />;
  if (k === "total" || k.endsWith("_inr")) return <span className="num">{formatInr(v as string)}</span>;
  if (k === "reasons" && Array.isArray(v)) return <>{v.map((c) => humanCode(String(c))).join(", ") || "—"}</>;
  if (k === "code") return <>{humanCode(String(v))}</>;
  if (typeof v === "object") return <>{JSON.stringify(v)}</>;
  return <>{String(v)}</>;
}

const HIDDEN = new Set([
  "run_id",
  "explanation",
  "source",
  "sample_id",
  "file_name",
  "updated_at",
  "cost_inr",
  "latency_ms",
]);

function Rows({ rows }: { rows: Record<string, unknown>[] }) {
  if (!rows.length) return null;
  const cols = Object.keys(rows[0])
    .filter((k) => !HIDDEN.has(k))
    .slice(0, 6);
  return (
    <div className="mt-3 overflow-x-auto rounded-lg border border-border">
      <table className="num w-full text-[12.5px]">
        <thead className="bg-surface-2 text-muted">
          <tr>
            {cols.map((c) => (
              <th key={c} className="px-3 py-1.5 text-left font-medium">
                {humanCode(c)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.slice(0, 20).map((r, i) => (
            <tr key={i} className="border-t border-border">
              {cols.map((c) => (
                <td key={c} className="px-3 py-1.5 text-fg">
                  {c === "invoice_number" && typeof r.run_id === "string" ? (
                    <Link href={`/invoices/${r.run_id}`} className="hover:underline">
                      <Cell k={c} v={r[c]} />
                    </Link>
                  ) : (
                    <Cell k={c} v={r[c]} />
                  )}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default function AskPage() {
  const [question, setQuestion] = React.useState("");
  const [turns, setTurns] = React.useState<Turn[]>([]);
  const [busy, setBusy] = React.useState(false);
  const end = React.useRef<HTMLDivElement>(null);

  const ask = async (q: string) => {
    const text = q.trim();
    if (text.length < 3 || busy) return;
    setQuestion("");
    setBusy(true);
    setTurns((t) => [...t, { question: text }]);
    try {
      const answer = await postJson<AskAnswer>("/ask", { question: text });
      setTurns((t) => t.map((turn, i) => (i === t.length - 1 ? { ...turn, answer } : turn)));
    } catch (error) {
      setTurns((t) => t.map((turn, i) => (i === t.length - 1 ? { ...turn, error } : turn)));
    } finally {
      setBusy(false);
      setTimeout(() => end.current?.scrollIntoView({ behavior: "smooth", block: "end" }), 50);
    }
  };

  return (
    <div className="mx-auto max-w-3xl">
      <PageHeader
        title="Ask PayFlow"
        description="Questions about invoices and decisions. The model picks one of a few read-only queries; the numbers come from the database, not from the model."
      />

      {turns.length === 0 ? (
        <div className="mb-6 flex flex-wrap gap-2">
          {EXAMPLES.map((e) => (
            <button
              key={e}
              type="button"
              onClick={() => ask(e)}
              className="rounded-full border border-border bg-surface px-3 py-1.5 text-[13px] text-muted hover:border-border-strong hover:text-fg"
            >
              {e}
            </button>
          ))}
        </div>
      ) : null}

      <div className="space-y-5">
        {turns.map((turn, i) => (
          <div key={i} className="space-y-2">
            <div className="flex justify-end">
              <p className="max-w-[80%] rounded-2xl rounded-br-md bg-accent-soft px-4 py-2 text-sm text-fg">
                {turn.question}
              </p>
            </div>
            {turn.answer ? (
              <Card className="p-4" data-testid="answer">
                <p className="text-sm leading-relaxed whitespace-pre-line text-fg">{turn.answer.answer}</p>
                <Rows rows={turn.answer.rows} />
                {turn.answer.links.length ? (
                  <div className="mt-3 flex flex-wrap gap-1.5">
                    {turn.answer.links.slice(0, 8).map((l) => (
                      <Link
                        key={l.run_id}
                        href={`/invoices/${l.run_id}`}
                        className="rounded-md border border-border px-2 py-0.5 text-xs text-muted hover:border-border-strong hover:text-fg"
                      >
                        {l.label}
                      </Link>
                    ))}
                  </div>
                ) : null}
                <p className="mt-3 flex items-center gap-1.5 text-[11.5px] text-faint">
                  {turn.answer.source === "model" ? (
                    <Sparkles className="size-3" />
                  ) : (
                    <Database className="size-3" />
                  )}
                  {turn.answer.source === "model"
                    ? "Planned by the model"
                    : "Keyword routing (no model call)"}{" "}
                  · query: {turn.answer.tool}
                </p>
              </Card>
            ) : turn.error ? (
              <ErrorState error={turn.error} compact onRetry={() => ask(turn.question)} />
            ) : (
              <Card className="flex items-center gap-2 p-4 text-sm text-muted">
                <Loader2 className="size-4 animate-spin" /> Looking it up…
              </Card>
            )}
          </div>
        ))}
        <div ref={end} />
      </div>

      <form
        className="sticky bottom-4 mt-6 flex gap-2 rounded-xl border border-border-strong bg-surface p-2 shadow-card"
        onSubmit={(e) => {
          e.preventDefault();
          void ask(question);
        }}
      >
        <Input
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder="Ask about an invoice, a vendor or a reason…"
          maxLength={300}
          className="border-0 focus:border-0"
          aria-label="Question"
        />
        <Button type="submit" size="icon" disabled={busy || question.trim().length < 3} aria-label="Ask">
          {busy ? <Loader2 className="animate-spin" /> : <ArrowUp />}
        </Button>
      </form>
    </div>
  );
}
