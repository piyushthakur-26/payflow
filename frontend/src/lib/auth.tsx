"use client";

import * as React from "react";

import { type Approver, postJson } from "@/lib/api";

// The approver token lives in sessionStorage: closing the tab signs the demo approver out,
// and nothing outlives the browser session.
const KEY = "payflow.approver";

interface Session {
  token: string;
  approver: Approver;
  expiresAt: number;
}

interface AuthValue {
  session: Session | null;
  signIn: (username: string, password: string) => Promise<Session>;
  signOut: () => void;
}

const AuthContext = React.createContext<AuthValue | null>(null);

// sessionStorage as an external store: the raw string is the snapshot, so React re-renders only when it changes.
const listeners = new Set<() => void>();
const subscribe = (fn: () => void) => {
  listeners.add(fn);
  return () => listeners.delete(fn);
};
const snapshot = () => sessionStorage.getItem(KEY);
const serverSnapshot = () => null;

function write(value: Session | null) {
  if (value) sessionStorage.setItem(KEY, JSON.stringify(value));
  else sessionStorage.removeItem(KEY);
  listeners.forEach((fn) => fn());
}

function parse(raw: string | null): Session | null {
  if (!raw) return null;
  try {
    const s = JSON.parse(raw) as Session;
    return s.expiresAt > Date.now() ? s : null;
  } catch {
    return null;
  }
}

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const raw = React.useSyncExternalStore(subscribe, snapshot, serverSnapshot);
  const session = React.useMemo(() => parse(raw), [raw]);

  const signIn = React.useCallback(async (username: string, password: string) => {
    const res = await postJson<{
      token: string;
      approver: Approver;
      expires_in_s: number;
    }>("/auth/login", { username, password });
    const s = {
      token: res.token,
      approver: res.approver,
      expiresAt: Date.now() + res.expires_in_s * 1000,
    };
    write(s);
    return s;
  }, []);

  const signOut = React.useCallback(() => write(null), []);

  const value = React.useMemo(() => ({ session, signIn, signOut }), [session, signIn, signOut]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthValue {
  const ctx = React.useContext(AuthContext);
  if (!ctx) throw new Error("useAuth outside AuthProvider");
  return ctx;
}
