// Indian formatting: lakh/crore digit grouping (₹1,23,456.00), IST dates.

const inr = new Intl.NumberFormat("en-IN", {
  style: "currency",
  currency: "INR",
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});
const inrWhole = new Intl.NumberFormat("en-IN", {
  style: "currency",
  currency: "INR",
  maximumFractionDigits: 0,
});
const num = new Intl.NumberFormat("en-IN");

const toNumber = (v: string | number | null | undefined) =>
  v === null || v === undefined || v === "" ? null : Number(v);

/** ₹1,23,456.00 — for invoice amounts, where paise matter. */
export function formatInr(value: string | number | null | undefined): string {
  const n = toNumber(value);
  return n === null || Number.isNaN(n) ? "—" : inr.format(n);
}

/** ₹12.4 L / ₹3.1 Cr — for headline totals. */
export function formatInrShort(value: string | number | null | undefined): string {
  const n = toNumber(value);
  if (n === null || Number.isNaN(n)) return "—";
  const abs = Math.abs(n);
  if (abs >= 1e7) return `₹${(n / 1e7).toFixed(abs >= 1e8 ? 0 : 1)} Cr`;
  if (abs >= 1e5) return `₹${(n / 1e5).toFixed(abs >= 1e6 ? 0 : 1)} L`;
  return inrWhole.format(n);
}

/** Model cost in rupees: tiny amounts keep enough digits to be meaningful. */
export function formatCost(value: number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  if (value === 0) return "₹0";
  return value < 1 ? `₹${value.toFixed(3)}` : inr.format(value);
}

export const formatNumber = (n: number | null | undefined) => (n == null ? "—" : num.format(n));

export function formatPct(value: number | null | undefined, digits = 1): string {
  return value == null ? "—" : `${(value * 100).toFixed(digits)}%`;
}

export function formatMs(ms: number | null | undefined): string {
  if (ms == null) return "—";
  if (ms < 1000) return `${Math.round(ms)} ms`;
  return `${(ms / 1000).toFixed(ms < 10_000 ? 1 : 0)} s`;
}

const dateFmt = new Intl.DateTimeFormat("en-IN", {
  day: "numeric",
  month: "short",
  year: "numeric",
  timeZone: "Asia/Kolkata",
});
const dateTimeFmt = new Intl.DateTimeFormat("en-IN", {
  day: "numeric",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
  timeZone: "Asia/Kolkata",
});

export function formatDate(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso.length === 10 ? `${iso}T00:00:00+05:30` : iso);
  return Number.isNaN(d.getTime()) ? iso : dateFmt.format(d);
}

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : `${dateTimeFmt.format(d)} IST`;
}

export function timeAgo(iso: string | null | undefined, now = Date.now()): string {
  if (!iso) return "—";
  const s = Math.round((now - new Date(iso).getTime()) / 1000);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return `${Math.floor(s / 86400)} d ago`;
}

/** BANK_DETAILS_CHANGED → Bank details changed */
export function humanCode(code: string): string {
  const text = code.toLowerCase().replace(/_/g, " ");
  return text
    .charAt(0)
    .toUpperCase()
    .concat(text.slice(1))
    .replace(/\bgst\b/gi, "GST")
    .replace(/\bpo\b/gi, "PO")
    .replace(/\bgrn\b/gi, "GRN")
    .replace(/\bmsme\b/gi, "MSME")
    .replace(/\bgstin\b/gi, "GSTIN")
    .replace(/\bigst\b/gi, "IGST")
    .replace(/\bcgst\b/gi, "CGST")
    .replace(/\bsgst\b/gi, "SGST")
    .replace(/\bhsn\b/gi, "HSN")
    .replace(/\btds\b/gi, "TDS");
}

export function humanStatus(status: string): string {
  return (
    {
      processing: "Processing",
      awaiting_approval: "Awaiting approval",
      info_requested: "Information requested",
      approved: "Approved",
      scheduled: "Payment scheduled",
      rejected: "Rejected",
      failed: "Failed",
    }[status] ?? humanCode(status)
  );
}

/** Why an approved invoice was not posted to the ledger, in words a reader understands. */
export function notPostedReason(posting: Record<string, unknown> | null | undefined): string | null {
  const why = posting && typeof posting.skipped === "string" ? posting.skipped : null;
  if (!why) return null;
  // sample runs get no ledger on purpose, so the demo can be replayed without filling the ERP
  if (why === "no ledger configured")
    return "Demo samples are never posted to the ledger, so they can be replayed.";
  return `Not posted to the ledger: ${why}.`;
}
