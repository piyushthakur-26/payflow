"use client";

import { LogOut, Moon, Sun } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { ThemeProvider, useTheme } from "next-themes";
import * as React from "react";

import { ColdStartNotice } from "@/components/states";
import { AuthProvider, useAuth } from "@/lib/auth";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";

const NAV = [
  { href: "/dashboard", label: "Dashboard" },
  { href: "/process", label: "Process" },
  { href: "/invoices", label: "Invoices" },
  { href: "/approvals", label: "Approvals" },
  { href: "/ask", label: "Ask" },
  { href: "/evals", label: "Evals" },
  { href: "/about", label: "How it works" },
];

export function Providers({ children }: { children: React.ReactNode }) {
  return (
    <ThemeProvider attribute="class" defaultTheme="dark" enableSystem={false} disableTransitionOnChange>
      <AuthProvider>{children}</AuthProvider>
    </ThemeProvider>
  );
}

export function Logo({ className }: { className?: string }) {
  return (
    <span className={cn("inline-flex items-center gap-2 font-semibold tracking-tight text-fg", className)}>
      <svg viewBox="0 0 24 24" className="size-6" aria-hidden>
        <rect width="24" height="24" rx="6" fill="var(--accent)" />
        <path
          d="M7 17V7h5.2a3.3 3.3 0 0 1 0 6.6H9.6"
          fill="none"
          stroke="var(--accent-text)"
          strokeWidth="2.2"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
        <path d="M13 17h4" stroke="var(--accent-text)" strokeWidth="2.2" strokeLinecap="round" />
      </svg>
      PayFlow
    </span>
  );
}

const noopSubscribe = () => () => {};

function ThemeToggle() {
  const { resolvedTheme, setTheme } = useTheme();
  // the stored theme is only known in the browser; render the dark icon until then to match the server
  const mounted = React.useSyncExternalStore(
    noopSubscribe,
    () => true,
    () => false,
  );
  const dark = !mounted || resolvedTheme === "dark";
  return (
    <button
      type="button"
      onClick={() => setTheme(dark ? "light" : "dark")}
      className="rounded-lg p-2 text-muted hover:bg-surface-2 hover:text-fg"
      aria-label={dark ? "Switch to light theme" : "Switch to dark theme"}
    >
      {dark ? <Sun className="size-4" /> : <Moon className="size-4" />}
    </button>
  );
}

function WaitingCount() {
  // a light poll so the badge stays roughly right while someone works through the inbox
  const { data } = useApi<unknown[]>("/approvals", 30_000);
  if (!data?.length) return null;
  return (
    <span className="num ml-1 rounded-full bg-warn-soft px-1.5 text-[11px] font-semibold text-warn-fg">
      {data.length}
    </span>
  );
}

function Approver() {
  const { session, signOut } = useAuth();
  if (!session) return null;
  return (
    <span className="hidden items-center gap-2 rounded-lg border border-border px-2 py-1 text-xs text-muted md:inline-flex">
      <span className="grid size-5 place-items-center rounded-full bg-accent-soft text-[10px] font-semibold text-accent">
        {session.approver.name.charAt(0)}
      </span>
      {session.approver.name}
      <button onClick={signOut} className="text-faint hover:text-fg" aria-label="Sign out">
        <LogOut className="size-3.5" />
      </button>
    </span>
  );
}

function NavLinks({ pathname }: { pathname: string | null }) {
  return (
    <>
      {NAV.map((item) => {
        const active = pathname !== null && (pathname === item.href || pathname.startsWith(`${item.href}/`));
        return (
          <Link
            key={item.href}
            href={item.href}
            className={cn(
              "flex items-center rounded-md px-2.5 py-1.5 text-[13.5px] whitespace-nowrap transition-colors",
              active ? "bg-surface-2 text-fg" : "text-muted hover:text-fg",
            )}
            aria-current={active ? "page" : undefined}
          >
            {item.label}
            {item.href === "/approvals" ? <WaitingCount /> : null}
          </Link>
        );
      })}
    </>
  );
}

// The path is only known at request time; the links render without highlight in the static shell.
function ActiveNavLinks() {
  return <NavLinks pathname={usePathname()} />;
}

export function TopNav() {
  return (
    <header className="sticky top-0 z-40 border-b border-border bg-bg/80 backdrop-blur-md">
      <div className="mx-auto flex h-14 max-w-7xl items-center gap-6 px-4 sm:px-6">
        <Link href="/" aria-label="PayFlow home">
          <Logo />
        </Link>
        <nav className="-mx-1 flex flex-1 items-center gap-0.5 overflow-x-auto" aria-label="Main">
          <React.Suspense fallback={<NavLinks pathname={null} />}>
            <ActiveNavLinks />
          </React.Suspense>
        </nav>
        <div className="flex items-center gap-2">
          <Approver />
          <ThemeToggle />
        </div>
      </div>
    </header>
  );
}

export function AppFrame({ children }: { children: React.ReactNode }) {
  return (
    <>
      <TopNav />
      <main className="mx-auto w-full max-w-7xl flex-1 px-4 py-8 sm:px-6">{children}</main>
      <footer className="border-t border-border">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-2 px-4 py-5 text-xs text-faint sm:px-6">
          <span>PayFlow — accounts payable with checks you can read. Synthetic data only.</span>
          <span>Code decides; the model reads and explains.</span>
        </div>
      </footer>
      <ColdStartNotice />
    </>
  );
}
