"use client";

import * as React from "react";

import { getJson } from "@/lib/api";

export interface ApiState<T> {
  data: T | undefined;
  error: unknown;
  loading: boolean;
  reload: () => void;
}

interface Settled<T> {
  key: string;
  data?: T;
  error?: unknown;
}

/** Fetch JSON on mount and whenever `path` changes; a `null` path means "not yet". The last good data stays on
 * screen while a refresh is in flight, so lists do not flash empty. */
export function useApi<T>(path: string | null, refreshMs?: number): ApiState<T> {
  const [tick, setTick] = React.useState(0);
  const [settled, setSettled] = React.useState<Settled<T> | null>(null);
  const [lastGood, setLastGood] = React.useState<T>();
  const key = path === null ? null : `${path}#${tick}`;

  React.useEffect(() => {
    if (path === null || key === null) return;
    let live = true;
    getJson<T>(path).then(
      (data) => {
        if (!live) return;
        setSettled({ key, data });
        setLastGood(data);
      },
      (error) => live && setSettled({ key, error }),
    );
    return () => {
      live = false;
    };
  }, [path, key]);

  React.useEffect(() => {
    if (!refreshMs || path === null) return;
    const id = setInterval(() => setTick((t) => t + 1), refreshMs);
    return () => clearInterval(id);
  }, [refreshMs, path]);

  const reload = React.useCallback(() => setTick((t) => t + 1), []);
  const current = settled && settled.key === key ? settled : null;
  return {
    data: current?.data ?? lastGood,
    error: current?.error ?? null,
    loading: key !== null && current === null,
    reload,
  };
}
