// Client for the PayFlow API. Every page talks to the backend through these helpers so that errors,
// the cold-start notice and the approver token are handled in one place.

export const API_URL = (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000").replace(/\/$/, "");

export type Decision = "APPROVE" | "HOLD" | "REJECT";
export type RunStatus =
  "processing" | "awaiting_approval" | "info_requested" | "approved" | "scheduled" | "rejected" | "failed";

export interface InvoiceSummary {
  run_id: string;
  source: string;
  sample_id: string | null;
  file_name: string | null;
  status: RunStatus;
  decision: Decision | null;
  reasons: string[];
  required_approvers: number;
  vendor_id: string | null;
  vendor_name: string | null;
  invoice_number: string | null;
  invoice_date: string | null;
  total: string | null;
  cost_inr: number;
  latency_ms: number | null;
  created_at: string | null;
  updated_at: string | null;
}

export interface StepRecord {
  node: string;
  agent: string;
  status: string;
  started_at: string;
  duration_ms: number | null;
  tokens_in: number;
  tokens_out: number;
  cost_inr: number;
  detail: Record<string, unknown> | null;
}

export interface Finding {
  code: string;
  severity: "info" | "hold" | "reject";
  message: string;
  source: string;
  evidence?: Record<string, unknown>;
}

export interface LineMatch {
  invoice_line: number;
  description: string;
  sku: string | null;
  po_line_no: number | null;
  matched_by: string | null;
  billed_qty: string;
  ordered_qty: string | null;
  received_qty: string | null;
  previously_billed_qty: string | null;
  available_qty: string | null;
  invoice_price: string;
  po_price: string | null;
  amount: string;
  problems: string[];
}

export interface GstLine {
  line: number;
  hsn: string | null;
  printed_rate: string | null;
  expected_rate: string | null;
  rate_source: string | null;
}

export interface InvoiceDetail extends InvoiceSummary {
  explanation: string | null;
  extracted: Record<string, unknown> | null;
  extraction_qa: Record<string, unknown> | null;
  vendor: Record<string, unknown> | null;
  po: Record<string, unknown> | null;
  match: {
    po_number: string | null;
    lines: LineMatch[];
    findings: Finding[];
  } | null;
  gst: {
    supplier_state: string | null;
    place_of_supply: string | null;
    expected_tax_type: string | null;
    printed_tax_type: string | null;
    expected_tax: string | null;
    printed_tax: string;
    lines: GstLine[];
    findings: Finding[];
  } | null;
  policy: {
    checks_run?: string[];
    findings?: Finding[];
    policy_version?: number;
    [key: string]: unknown;
  } | null;
  scan: {
    hidden: { kind: string; text: string; page: number }[];
    injection_hits: string[];
    pressure_hits: string[];
  } | null;
  findings: Finding[];
  recheck: Record<string, unknown> | null;
  posting: Record<string, unknown> | null;
  approval: { round: number; required: number; approved_by: string[] };
  steps: StepRecord[];
  audit: {
    at: string;
    actor: string;
    event: string;
    payload: Record<string, unknown> | null;
  }[];
  approvals: {
    at: string;
    approver: string;
    role: string;
    action: string;
    comment: string | null;
    round: number;
  }[];
}

export interface InboxItem extends InvoiceSummary {
  explanation: string | null;
  approved_by: string[];
  waiting_for: number;
}

export interface Sample {
  id: string;
  title: string;
  description: string;
  invoice_id: string;
  expected_decision: Decision;
}

export interface Metrics {
  days: number;
  processed: number;
  auto_approved: number;
  auto_approved_rate: number | null;
  held: number;
  rejected: number;
  approved: number;
  waiting: number;
  protected_inr: string;
  avg_processing_ms: number | null;
  trend: { day: string; APPROVE: number; HOLD: number; REJECT: number }[];
  top_reasons: { code: string; count: number }[];
  vendors_with_issues: { vendor: string; count: number }[];
}

export interface EvalMetrics {
  n: number;
  decision_accuracy: number | null;
  unsafe_approvals: number;
  exception_recall: number | null;
  false_hold_rate: number | null;
  reason_f1: number | null;
  field_f1: number | null;
  injection_catch_rate: number | null;
  cost_inr_per_invoice: number | null;
  latency_ms_p50: number | null;
  latency_ms_p95: number | null;
  errors?: number;
  [key: string]: unknown;
}

export interface EvalRun {
  meta: {
    date: string;
    split: string;
    pipeline: string;
    config: string;
    llm: string;
    git: string;
  };
  metrics: EvalMetrics;
}

export interface EvalsLatest {
  runs: EvalRun[];
  ablation_labels: Record<string, string>;
  gate_reference: Record<string, unknown> | null;
}

export interface Approver {
  username: string;
  name: string;
  role: string;
}

export interface AskAnswer {
  answer: string;
  tool: string;
  links: { label: string; run_id: string }[];
  rows: Record<string, unknown>[];
  source: "model" | "rules";
}

export interface StepEvent {
  type: "step";
  node: string;
  agent: string;
  status: "running" | "ok" | "error";
  label: string;
  started_at?: string;
  duration_ms?: number;
  tokens_in?: number;
  tokens_out?: number;
  cost_inr?: number;
  llm_calls?: string[];
  detail?: Record<string, unknown>;
}

export interface RunResult {
  run_id: string;
  status: RunStatus;
  decision: Decision | null;
  reasons: string[];
  required_approvers: number;
  explanation: string | null;
  invoice_number: string | null;
  vendor_name: string | null;
  total: string | null;
  posting: Record<string, unknown> | null;
}

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly retryAfter: number | null = null,
  ) {
    super(message);
  }

  get isRateLimit() {
    return this.status === 429;
  }
  get isBudget() {
    return this.code === "daily_budget_reached";
  }
  get isUnauthorized() {
    return this.status === 401;
  }
  get isOffline() {
    return this.status === 0;
  }
}

// A free host may have put the API to sleep, so the first request after a quiet spell can take a while.
// Pages show a notice instead of looking frozen.
const SLOW_AFTER_MS = 2500;
let pending = 0;
let slowTimer: ReturnType<typeof setTimeout> | null = null;

function emit(name: "payflow:slow" | "payflow:ready") {
  if (typeof window !== "undefined") window.dispatchEvent(new Event(name));
}

function begin() {
  pending += 1;
  if (pending === 1) slowTimer = setTimeout(() => emit("payflow:slow"), SLOW_AFTER_MS);
}

function end() {
  pending = Math.max(0, pending - 1);
  if (pending === 0) {
    if (slowTimer) clearTimeout(slowTimer);
    slowTimer = null;
    emit("payflow:ready");
  }
}

async function toError(res: Response): Promise<ApiError> {
  let code = "http_error";
  let message = `The server answered ${res.status}.`;
  try {
    const body = await res.json();
    code = body.error ?? code;
    message = body.message ?? body.detail ?? message;
  } catch {
    // not JSON: keep the generic message
  }
  const retry = Number(res.headers.get("Retry-After"));
  return new ApiError(res.status, code, message, Number.isFinite(retry) && retry > 0 ? retry : null);
}

export async function apiFetch(path: string, init: RequestInit = {}): Promise<Response> {
  begin();
  try {
    let res: Response;
    try {
      res = await fetch(`${API_URL}${path}`, init);
    } catch {
      throw new ApiError(0, "offline", "Could not reach the PayFlow API. Check that it is running.");
    }
    if (!res.ok) throw await toError(res);
    return res;
  } finally {
    end();
  }
}

export async function getJson<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await apiFetch(path, init);
  return (await res.json()) as T;
}

export async function postJson<T>(path: string, body: unknown, token?: string | null): Promise<T> {
  return getJson<T>(path, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: JSON.stringify(body),
  });
}

export const fileUrl = (runId: string) => `${API_URL}/invoices/${encodeURIComponent(runId)}/file`;

export type ProcessEvent =
  { type: "started"; run_id: string } | StepEvent | { type: "result"; result: RunResult };

/** Process an upload or a sample and yield the agents' steps as they happen (server-sent events over POST). */
export async function* processInvoice(
  input: { file: File } | { sampleId: string },
  signal?: AbortSignal,
): AsyncGenerator<ProcessEvent> {
  const form = new FormData();
  if ("file" in input) form.append("file", input.file);
  else form.append("sample_id", input.sampleId);
  const res = await apiFetch("/invoices", {
    method: "POST",
    body: form,
    signal,
    headers: { Accept: "text/event-stream" },
  });
  if (!res.body) throw new ApiError(0, "no_stream", "The browser did not return a response stream.");
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += value.replace(/\r\n/g, "\n");
    let cut: number;
    while ((cut = buffer.indexOf("\n\n")) >= 0) {
      const block = buffer.slice(0, cut);
      buffer = buffer.slice(cut + 2);
      const event = parseSse(block);
      if (event) yield event;
    }
  }
}

function parseSse(block: string): ProcessEvent | null {
  let name = "message";
  const data: string[] = [];
  for (const line of block.split("\n")) {
    if (line.startsWith(":")) continue; // keep-alive ping
    if (line.startsWith("event:")) name = line.slice(6).trim();
    else if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
  }
  if (!data.length) return null;
  const payload = JSON.parse(data.join("\n"));
  if (name === "started") return { type: "started", run_id: payload.run_id };
  if (name === "step") return { ...payload, type: "step" } as StepEvent;
  if (name === "result") return { type: "result", result: payload as RunResult };
  return null;
}
