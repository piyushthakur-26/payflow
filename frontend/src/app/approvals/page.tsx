"use client";

import * as Dialog from "@radix-ui/react-dialog";
import { ArrowRight, Check, CheckCircle2, HelpCircle, KeyRound, Loader2, Users, X } from "lucide-react";
import Link from "next/link";
import * as React from "react";

import { DecisionBadge, ReasonChip } from "@/components/badges";
import { EmptyState, ErrorState } from "@/components/states";
import { Button, Card, Input, PageHeader, Skeleton, Textarea } from "@/components/ui/primitives";
import { ApiError, type Approver, type InboxItem, type RunResult, postJson } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { formatInr, humanStatus, notPostedReason, timeAgo } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";

export default function ApprovalsPage() {
  const { session } = useAuth();
  const inbox = useApi<InboxItem[]>("/approvals");
  const [loginOpen, setLoginOpen] = React.useState(false);

  return (
    <>
      <PageHeader
        title="Approvals"
        description="Invoices the rules would not pay on their own. Amounts above ₹10 lakh need two different people."
        action={
          session ? null : (
            <Button onClick={() => setLoginOpen(true)} data-testid="sign-in">
              <KeyRound /> Sign in as an approver
            </Button>
          )
        }
      />
      <LoginDialog open={loginOpen} onOpenChange={setLoginOpen} />

      {inbox.error ? (
        <ErrorState error={inbox.error} onRetry={inbox.reload} />
      ) : !inbox.data ? (
        <div className="space-y-3">
          {Array.from({ length: 3 }).map((_, i) => (
            <Skeleton key={i} className="h-40" />
          ))}
        </div>
      ) : inbox.data.length === 0 ? (
        <Card>
          <EmptyState
            icon={CheckCircle2}
            title="Nothing waiting"
            body="Every processed invoice has been decided. Process the bank-change or overbilling sample to see one land here."
            action={
              <Button asChild variant="secondary">
                <Link href="/process?sample=bank_change">
                  Process the bank-change sample <ArrowRight />
                </Link>
              </Button>
            }
          />
        </Card>
      ) : (
        <div className="space-y-3" data-testid="inbox">
          {inbox.data.map((item) => (
            <InboxCard
              key={item.run_id}
              item={item}
              onDone={inbox.reload}
              onNeedLogin={() => setLoginOpen(true)}
            />
          ))}
        </div>
      )}
    </>
  );
}

function InboxCard({
  item,
  onDone,
  onNeedLogin,
}: {
  item: InboxItem;
  onDone: () => void;
  onNeedLogin: () => void;
}) {
  const { session, signOut } = useAuth();
  const [comment, setComment] = React.useState("");
  const [busy, setBusy] = React.useState<string | null>(null);
  const [error, setError] = React.useState<unknown>(null);
  const [outcome, setOutcome] = React.useState<RunResult | null>(null);
  const already = session ? item.approved_by.includes(session.approver.username) : false;

  const act = async (action: "approve" | "reject" | "request_info") => {
    if (!session) return onNeedLogin();
    if (action !== "approve" && !comment.trim()) {
      setError(new Error("Add a short comment so the next person knows why."));
      return;
    }
    setBusy(action);
    setError(null);
    try {
      const res = await postJson<RunResult>(
        `/approvals/${item.run_id}`,
        { action, comment: comment.trim() || null },
        session.token,
      );
      setOutcome(res);
      setTimeout(onDone, 1800);
    } catch (e) {
      if (e instanceof ApiError && e.isUnauthorized) signOut();
      setError(e);
    } finally {
      setBusy(null);
    }
  };

  return (
    <Card className={cn("transition-opacity", outcome && "opacity-70")}>
      <div className="flex flex-wrap items-start justify-between gap-4 px-5 pt-4">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <Link
              href={`/invoices/${item.run_id}`}
              className="text-[15px] font-semibold text-fg hover:underline"
            >
              {item.invoice_number ?? item.file_name ?? item.run_id.slice(0, 8)}
            </Link>
            <DecisionBadge decision={item.decision} />
            <span className="text-xs text-faint">{humanStatus(item.status)}</span>
          </div>
          <p className="mt-0.5 text-sm text-muted">
            {item.vendor_name ?? "Unknown vendor"} · {timeAgo(item.created_at)}
          </p>
        </div>
        <div className="text-right">
          <div className="num text-lg font-semibold text-fg">{formatInr(item.total)}</div>
          <div className="mt-0.5 inline-flex items-center gap-1 text-xs text-muted">
            <Users className="size-3.5" />
            {item.approved_by.length} of {item.required_approvers} approvals
            {item.approved_by.length ? ` (${item.approved_by.join(", ")})` : ""}
          </div>
        </div>
      </div>
      <div className="space-y-3 px-5 py-4">
        <div className="flex flex-wrap gap-1.5">
          {item.reasons.map((r) => (
            <ReasonChip key={r} code={r} />
          ))}
        </div>
        {item.explanation ? (
          <p className="line-clamp-4 text-[13.5px] leading-relaxed text-fg">{item.explanation}</p>
        ) : null}
        {outcome ? (
          <p
            className="flex items-center gap-2 rounded-lg bg-good-soft px-3 py-2 text-sm text-good-fg"
            role="status"
          >
            <Check className="size-4" />
            {outcome.status === "scheduled"
              ? `Re-checked and scheduled for payment (${String((outcome.posting as { invoice_id?: string } | null)?.invoice_id ?? "")}).`
              : outcome.status === "approved"
                ? `Approved after a fresh re-check against the ERP. ${notPostedReason(outcome.posting) ?? ""}`
                : outcome.status === "awaiting_approval"
                  ? "Recorded. It now needs one more, different approver."
                  : `Recorded: ${humanStatus(outcome.status)}.`}
          </p>
        ) : (
          <>
            <Textarea
              rows={2}
              value={comment}
              onChange={(e) => setComment(e.target.value)}
              placeholder={
                session
                  ? "Comment (required to reject or ask for information)"
                  : "Sign in to approve, reject or ask a question"
              }
              disabled={!session || already}
              maxLength={2000}
              aria-label="Comment"
            />
            {error ? <ErrorState error={error} compact /> : null}
            <div className="flex flex-wrap gap-2">
              <Button
                variant="good"
                size="sm"
                onClick={() => act("approve")}
                disabled={!!busy || already}
                data-testid="approve"
              >
                {busy === "approve" ? <Loader2 className="animate-spin" /> : <Check />} Approve
              </Button>
              <Button
                variant="secondary"
                size="sm"
                onClick={() => act("request_info")}
                disabled={!!busy || already}
              >
                {busy === "request_info" ? <Loader2 className="animate-spin" /> : <HelpCircle />} Ask for
                information
              </Button>
              <Button variant="bad" size="sm" onClick={() => act("reject")} disabled={!!busy || already}>
                {busy === "reject" ? <Loader2 className="animate-spin" /> : <X />} Reject
              </Button>
              {already ? (
                <span className="self-center text-xs text-muted">
                  You already approved this. A different person must give the second approval.
                </span>
              ) : null}
            </div>
          </>
        )}
      </div>
    </Card>
  );
}

function LoginDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  const { signIn } = useAuth();
  const demo = useApi<{ approvers: Approver[]; password: string }>(open ? "/auth/demo" : null);
  const [username, setUsername] = React.useState("");
  const [password, setPassword] = React.useState("");
  const [error, setError] = React.useState<unknown>(null);
  const [busy, setBusy] = React.useState(false);

  const submit = async (u = username, p = password) => {
    setBusy(true);
    setError(null);
    try {
      await signIn(u, p);
      onOpenChange(false);
      setUsername("");
      setPassword("");
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-black/50 backdrop-blur-sm" />
        <Dialog.Content className="fixed top-1/2 left-1/2 z-50 w-[min(92vw,420px)] -translate-x-1/2 -translate-y-1/2 rounded-xl border border-border-strong bg-surface p-5 shadow-card">
          <Dialog.Title className="text-base font-semibold text-fg">Sign in as an approver</Dialog.Title>
          <Dialog.Description className="mt-1 text-[13px] text-muted">
            Demo accounts with different roles. Two-person approvals need both of them.
          </Dialog.Description>
          <div className="mt-4 space-y-2">
            {demo.loading && !demo.data ? <Skeleton className="h-24" /> : null}
            {demo.data?.approvers.map((a) => (
              <button
                key={a.username}
                type="button"
                onClick={() => submit(a.username, demo.data!.password)}
                disabled={busy}
                className="flex w-full items-center justify-between rounded-lg border border-border px-3 py-2.5 text-left hover:border-border-strong hover:bg-surface-2"
                data-testid={`demo-${a.username}`}
              >
                <span>
                  <span className="block text-sm text-fg">{a.name}</span>
                  <span className="block text-xs text-muted">{a.role}</span>
                </span>
                <ArrowRight className="size-4 text-faint" />
              </button>
            ))}
          </div>
          <form
            className="mt-4 space-y-2 border-t border-border pt-4"
            onSubmit={(e) => {
              e.preventDefault();
              void submit();
            }}
          >
            <Input
              placeholder="Username"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              autoComplete="username"
            />
            <Input
              placeholder="Password"
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete="current-password"
            />
            {error ? <ErrorState error={error} compact /> : null}
            <div className="flex justify-end gap-2 pt-1">
              <Dialog.Close asChild>
                <Button variant="ghost" type="button">
                  Cancel
                </Button>
              </Dialog.Close>
              <Button type="submit" disabled={busy || !username || !password}>
                {busy ? <Loader2 className="animate-spin" /> : null} Sign in
              </Button>
            </div>
          </form>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
