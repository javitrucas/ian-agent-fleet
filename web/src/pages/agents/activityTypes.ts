/** Forma de `GET /api/agents/<id>/activity` (la usan la flota y la ficha). */
export interface ActivityDay {
  date: string;
  runs: number;
  tool_calls: number;
  errors: number;
  tokens_in: number;
  tokens_out: number;
  cost_usd: number;
  latency_avg_ms: number | null;
  latency_p95_ms: number | null;
}

export interface ToolCallRecord {
  id: number;
  created_at: string;
  channel: string;
  tool_name: string;
  status: string;
  is_error: boolean;
  arguments_preview: string;
  result_preview: string;
}

export interface AgentActivity {
  agent_id: string;
  days: number;
  stats_7d: {
    turns: number;
    tool_calls: number;
    errors: number;
    error_rate_pct: number;
    tokens_in: number;
    tokens_out: number;
    cost_usd: number;
    latency_avg_ms: number | null;
  };
  series: ActivityDay[];
  top_tools: Array<{ name: string; count: number; errors: number }>;
  recent_runs: Array<{
    created_at: string;
    channel: string;
    session_id: string;
    model: string;
    tokens_in: number;
    tokens_out: number;
    summary: string;
  }>;
  recent_tool_calls: ToolCallRecord[];
  background_jobs: Array<{
    job_id: string;
    task: string;
    status: string;
    started_at: string;
    finished_at: string | null;
    reply_preview: string;
    error: string;
  }>;
  schedules: Array<{
    id: string;
    name: string;
    description?: string;
    enabled: number | boolean;
    next_run_local?: string;
    last_run_local?: string;
    last_status?: string;
    running?: boolean;
  }>;
  langfuse_url: string;
}

/** Cifras de «hoy» (último día de la serie, en la zona horaria del servidor). */
export interface TodayStats {
  ok: number;
  errors: number;
  calls: number;
  errorPct: number;
  costUsd: number;
  tokensIn: number;
  tokensOut: number;
  turns: number;
}

export function todayStats(a: AgentActivity | undefined | null): TodayStats {
  const d = a?.series?.[a.series.length - 1];
  const calls = d?.tool_calls || 0;
  const errors = d?.errors || 0;
  return {
    ok: Math.max(0, calls - errors),
    errors,
    calls,
    errorPct: calls ? (100 * errors) / calls : 0,
    costUsd: d?.cost_usd || 0,
    tokensIn: d?.tokens_in || 0,
    tokensOut: d?.tokens_out || 0,
    turns: d?.runs || 0,
  };
}

/** Por qué falló una llamada: lo que dice el resultado (mensaje/error/estado), sin inventar nada. */
export function failureReason(c: Pick<ToolCallRecord, "status" | "result_preview">): string {
  const raw = (c.result_preview || "").trim();
  if (raw) {
    try {
      const j = JSON.parse(raw);
      if (j && typeof j === "object") {
        for (const key of ["message", "error", "detail", "reason", "stderr"]) {
          const v = (j as Record<string, unknown>)[key];
          if (typeof v === "string" && v.trim()) return v.trim();
        }
        const errs = (j as { outcome?: { errors?: unknown[] } }).outcome?.errors;
        if (Array.isArray(errs) && errs.length) return String(typeof errs[0] === "string" ? errs[0] : JSON.stringify(errs[0]));
      }
    } catch {
      /* texto plano: se usa tal cual */
    }
    return raw.length > 220 ? `${raw.slice(0, 220)}…` : raw;
  }
  return c.status || "error";
}
