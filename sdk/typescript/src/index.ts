/**
 * @yunxuan/agent-qa — Official TypeScript SDK for Agent QA Gate.
 *
 * Three lines to report an agent trace to your QA platform:
 *
 * ```ts
 * import { QAClient } from "@yunxuan/agent-qa";
 *
 * const qa = new QAClient({ apiKey: process.env.QA_API_KEY! });
 * await qa.trace({
 *   userQuery: "Refund my order #1234",
 *   finalAnswer: "Processing your refund now.",
 *   spans: [{ name: "lookup_order", status: "ok" }],
 * });
 * ```
 *
 * Zero dependencies. Uses the built-in `fetch` (Node 18+).
 */

export interface Span {
  name?: string;
  span_type?: "llm" | "tool" | "thought" | "action" | string;
  input?: Record<string, unknown>;
  output?: unknown;
  latency_ms?: number;
  tokens?: number;
  error?: string;
  sequence?: number;
  [key: string]: unknown;
}

export interface TraceOptions {
  /** The user's original input. */
  userQuery: string;
  /** The agent's final output. */
  finalAnswer?: string;
  /** Execution steps. `sequence` is auto-filled by order if omitted. */
  spans?: Span[];
  /** Your own trace id; idempotent de-dup. Auto-generated if omitted. */
  externalId?: string;
  /** Multi-turn session id. */
  sessionId?: string;
  /** success / failure / error. */
  status?: string;
  /** Model name that produced this trace (used for cross-model compare). */
  model?: string;
  totalTokens?: number;
  totalCostUsd?: number;
  durationMs?: number;
}

export interface GateOptions {
  /** How many recent traces to pull. Default 50. */
  limit?: number;
  /** Minimum pass rate required to go green. Default 1.0. */
  minPassRate?: number;
  /** Optional label for this gate run. */
  name?: string;
}

export interface GateResult {
  go: boolean;
  exit_code: number;
  run_id?: string;
  summary?: Record<string, unknown>;
  reasons?: string[];
  failures?: Array<Record<string, unknown>>;
  [key: string]: unknown;
}

export interface QAClientOptions {
  /** Platform-issued API key (Bearer token). */
  apiKey: string;
  /** Platform base URL. Default http://localhost:8765. */
  baseUrl?: string;
  /** Per-request timeout in ms. Default 10000. */
  timeoutMs?: number;
}

export class QAClient {
  private readonly apiKey: string;
  private readonly baseUrl: string;
  private readonly timeoutMs: number;

  constructor(opts: QAClientOptions) {
    if (!opts.apiKey) throw new Error("apiKey is required");
    this.apiKey = opts.apiKey.trim();
    this.baseUrl = (opts.baseUrl ?? "http://localhost:8765").replace(/\/+$/, "");
    this.timeoutMs = opts.timeoutMs ?? 10000;
  }

  /** Report one full trace. Returns the platform's trace dict. */
  async trace(opts: TraceOptions): Promise<Record<string, unknown>> {
    const externalId = opts.externalId ?? `auto-${Date.now()}`;

    // Auto-fill sequence / defaults per span, mirroring the Python SDK.
    const spans = (opts.spans ?? []).map((s, i) => ({
      sequence: i,
      span_type: "tool",
      name: "unnamed",
      input: {},
      ...s,
    }));

    const body: Record<string, unknown> = {
      external_id: externalId,
      user_query: opts.userQuery,
      final_answer: opts.finalAnswer ?? "",
      status: opts.status ?? "success",
      model: opts.model,
      total_tokens: opts.totalTokens ?? 0,
      total_cost_usd: opts.totalCostUsd ?? 0,
      duration_ms: opts.durationMs,
      spans,
    };
    if (opts.sessionId) body.session_id = opts.sessionId;

    return this.post("/api/v1/traces", body);
  }

  /** Trigger the one-call go/no-go gate. Returns the full gate report. */
  async gate(opts: GateOptions = {}): Promise<GateResult> {
    const body: Record<string, unknown> = {
      limit: opts.limit ?? 50,
      min_pass_rate: opts.minPassRate ?? 1.0,
    };
    if (opts.name) body.name = opts.name;
    return this.post<GateResult>("/api/v1/evaluations/gate/run", body);
  }

  private async post<T = Record<string, unknown>>(
    path: string,
    body: Record<string, unknown>,
  ): Promise<T> {
    const url = `${this.baseUrl}${path}`;
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), this.timeoutMs);

    try {
      const resp = await fetch(url, {
        method: "POST",
        headers: {
          Authorization: `Bearer ${this.apiKey}`,
          "Content-Type": "application/json",
        },
        body: JSON.stringify(body),
        signal: controller.signal,
      });

      const text = await resp.text();
      let parsed: unknown;
      try {
        parsed = text ? JSON.parse(text) : {};
      } catch {
        parsed = { raw: text };
      }

      if (!resp.ok) {
        throw new Error(`QA platform returned ${resp.status}: ${text.slice(0, 200)}`);
      }
      return parsed as T;
    } catch (err) {
      if (err instanceof Error && err.name === "AbortError") {
        throw new Error(`QA platform request timed out after ${this.timeoutMs}ms: ${url}`);
      }
      throw err;
    } finally {
      clearTimeout(timer);
    }
  }
}

export default QAClient;
