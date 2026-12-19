"use client";

import { AlertTriangle, Inbox, KeyRound, RefreshCw, Timer, WifiOff } from "lucide-react";
import * as React from "react";

import { Button } from "@/components/ui/primitives";
import { ApiError } from "@/lib/api";
import { cn } from "@/lib/utils";

export function EmptyState({
  title,
  body,
  action,
  icon: Icon = Inbox,
}: {
  title: string;
  body?: React.ReactNode;
  action?: React.ReactNode;
  icon?: React.ComponentType<{ className?: string }>;
}) {
  return (
    <div className="flex flex-col items-center justify-center gap-2 px-6 py-14 text-center">
      <div className="mb-1 rounded-full bg-surface-2 p-3">
        <Icon className="size-5 text-muted" />
      </div>
      <p className="text-sm font-medium text-fg">{title}</p>
      {body ? <p className="max-w-sm text-[13px] text-muted">{body}</p> : null}
      {action ? <div className="mt-3">{action}</div> : null}
    </div>
  );
}

/** One place that turns API errors into something a reader can act on. */
export function ErrorState({
  error,
  onRetry,
  className,
  compact,
}: {
  error: unknown;
  onRetry?: () => void;
  className?: string;
  compact?: boolean;
}) {
  const e = error instanceof ApiError ? error : null;
  let Icon = AlertTriangle;
  let title = "Something went wrong";
  let body = error instanceof Error ? error.message : "Unexpected error.";
  if (e?.isOffline) {
    Icon = WifiOff;
    title = "The API is not reachable";
    body = "It may be starting up after a quiet spell, which takes a few seconds. Try again in a moment.";
  } else if (e?.isRateLimit) {
    Icon = Timer;
    title = "Slow down a little";
    body = `${e.message}${e.retryAfter ? ` You can try again in about ${e.retryAfter} s.` : ""}`;
  } else if (e?.isBudget) {
    Icon = Timer;
    title = "Today's model budget is used up";
    body = `${e.message} The demo samples still work: they replay recorded model answers.`;
  } else if (e?.isUnauthorized) {
    Icon = KeyRound;
    title = "Sign in needed";
    body = e.message;
  }
  return (
    <div
      role="alert"
      className={cn(
        "flex gap-3 rounded-xl border border-border bg-surface-2/60",
        compact ? "items-center p-3" : "flex-col items-center px-6 py-10 text-center",
        className,
      )}
    >
      <Icon className={cn("shrink-0 text-warn", compact ? "size-4" : "size-6")} />
      <div className={compact ? "flex-1" : ""}>
        <p className="text-sm font-medium text-fg">{title}</p>
        <p className="mt-0.5 text-[13px] text-muted">{body}</p>
      </div>
      {onRetry ? (
        <Button variant="secondary" size="sm" onClick={onRetry} className={compact ? "" : "mt-2"}>
          <RefreshCw /> Try again
        </Button>
      ) : null}
    </div>
  );
}

/** Shown while any request has been waiting more than a couple of seconds (a server waking from zero). */
export function ColdStartNotice() {
  const [slow, setSlow] = React.useState(false);
  React.useEffect(() => {
    const onSlow = () => setSlow(true);
    const onReady = () => setSlow(false);
    window.addEventListener("payflow:slow", onSlow);
    window.addEventListener("payflow:ready", onReady);
    return () => {
      window.removeEventListener("payflow:slow", onSlow);
      window.removeEventListener("payflow:ready", onReady);
    };
  }, []);
  if (!slow) return null;
  return (
    <div
      role="status"
      className="fixed bottom-4 left-1/2 z-50 flex -translate-x-1/2 items-center gap-2 rounded-full border border-border-strong bg-surface px-4 py-2 text-[13px] text-muted shadow-card"
    >
      <span className="relative flex size-2">
        <span className="absolute inline-flex size-full animate-ping rounded-full bg-accent opacity-60" />
        <span className="relative inline-flex size-2 rounded-full bg-accent" />
      </span>
      Waking the server up — the first request after a quiet spell takes a few seconds.
    </div>
  );
}
