import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  ArrowLeft,
  CalendarClock,
  CheckCircle2,
  ExternalLink,
  Loader2,
  RefreshCw,
  Settings2,
  Square,
  Wrench,
} from "lucide-react";
import { ROLE_PROFILES, type AvatarRole } from "../../components/IanFace";
import { AgentOrb } from "./AgentOrb";
import { useReducedMotion } from "../../components/uiMotion";
import {
  DataChart,
  axisTooltip,
  barSeries,
  baseGrid,
  dayAxis,
  legend,
  lineSeries,
  shortDay,
  useChartPalette,
  valueAxis,
} from "../../components/charts/DataChart";
import type { AgentDetailResponse, RuntimeSettingsResponse } from "../../types";
import { humanToolLabel } from "../../utils/toolLabels";
import { absTime, fmtMs, fmtTokens, fmtUsd, relTime, type AgentJobs, type FleetAgent } from "./agentUtils";

interface ActivityDay {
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

interface AgentActivity {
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
  recent_tool_calls: Array<{
    id: number;
    created_at: string;
    channel: string;
    tool_name: string;
    status: string;
    is_error: boolean;
    arguments_preview: string;
    result_preview: string;
  }>;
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

type Tab = "summary" | "activity" | "logs" | "metrics";
const TABS: Array<{ id: Tab; label: string }> = [
  { id: "summary", label: "Resumen" },
  { id: "activity", label: "Actividad" },
  { id: "logs", label: "Herramientas y logs" },
  { id: "metrics", label: "Métricas" },
];

const THINKING_PILLS = [
  { id: "auto", label: "Auto" },
  { id: "none", label: "Off" },
  { id: "low", label: "Low" },
  { id: "medium", label: "Med" },
  { id: "high", label: "High" },
  { id: "xhigh", label: "XHigh" },
];

const CHANNEL_LABEL: Record<string, string> = { web: "Web", telegram: "Telegram", programada: "Programada" };

interface AgentDetailProps {
  agentId: string;
  meta?: FleetAgent;
  jobs?: AgentJobs;
  working: boolean;
  onBack: () => void;
  onInspect: (agentId: string) => void;
  runtimeSettings: RuntimeSettingsResponse | null;
  onUpdateControl: (agentId: string, updates: { model?: string; thinkingLevel?: string }) => Promise<void>;
  onCancelJob: (jobId: string) => Promise<void>;
}

const Panel: React.FC<{ title: string; icon?: React.ReactNode; children: React.ReactNode; className?: string }> = ({
  title,
  icon,
  children,
  className = "",
}) => (
  <section className={`glass-pill rounded-3xl p-4 sm:p-5 space-y-3 ${className}`}>
    <h2 className="flex items-center gap-2 text-xs uppercase tracking-[0.16em] text-slate-400">
      {icon}
      {title}
    </h2>
    {children}
  </section>
);

const Kpi: React.FC<{ label: string; value: string; hint?: string; tone?: "error" }> = ({ label, value, hint, tone }) => (
  <div className="rounded-2xl bg-white/[0.04] px-3 py-2.5 min-w-0">
    <p className="text-[10px] text-slate-400 uppercase tracking-wide">{label}</p>
    <p className={`text-lg font-mono-tabular ${tone === "error" ? "text-rose-200" : "text-slate-100"}`}>{value}</p>
    {hint && <p className="text-[10.5px] text-slate-500 truncate">{hint}</p>}
  </div>
);

const StatusBadge: React.FC<{ status: string; isError?: boolean }> = ({ status, isError }) => {
  const err = isError ?? ["error", "failed", "timeout", "cancelled", "interrupted"].includes(status);
  const ok = ["ok", "done", "success", "completed"].includes(status);
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10.5px] border ${
        err
          ? "bg-rose-500/15 border-rose-400/30 text-rose-200"
          : ok
            ? "bg-emerald-500/10 border-emerald-400/20 text-emerald-200"
            : "bg-white/[0.05] border-white/10 text-slate-300"
      }`}
    >
      {err ? <AlertTriangle className="w-3 h-3" aria-hidden="true" /> : ok ? <CheckCircle2 className="w-3 h-3" aria-hidden="true" /> : null}
      {err ? "Error" : ok ? "OK" : status}
    </span>
  );
};

export const AgentDetail: React.FC<AgentDetailProps> = ({
  agentId,
  meta,
  jobs,
  working,
  onBack,
  onInspect,
  runtimeSettings,
  onUpdateControl,
  onCancelJob,
}) => {
  const [tab, setTab] = useState<Tab>("summary");
  const [detail, setDetail] = useState<AgentDetailResponse | null>(null);
  const [activity, setActivity] = useState<AgentActivity | null>(null);
  const [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState(false);
  const [savingControl, setSavingControl] = useState(false);
  const [toolFilter, setToolFilter] = useState<"all" | "ok" | "error">("all");
  const reducedMotion = useReducedMotion();

  const role = (agentId in ROLE_PROFILES ? agentId : "orchestrator") as AvatarRole;
  const profile = ROLE_PROFILES[role];
  const name = detail?.name || meta?.name || profile.name;
  const profession = detail?.profession || meta?.profession || profile.profession;
  const color = detail?.color || meta?.color || profile.color;

  const load = useCallback(
    async (quiet = false) => {
      if (!quiet) setLoading(true);
      setFailed(false);
      try {
        const [d, a] = await Promise.all([
          fetch(`/api/agents/${encodeURIComponent(agentId)}`),
          fetch(`/api/agents/${encodeURIComponent(agentId)}/activity?days=14`),
        ]);
        if (d.ok) setDetail((await d.json()) as AgentDetailResponse);
        if (a.ok) setActivity((await a.json()) as AgentActivity);
        if (!d.ok && !a.ok) setFailed(true);
      } catch {
        setFailed(true);
      } finally {
        setLoading(false);
      }
    },
    [agentId],
  );

  useEffect(() => {
    setDetail(null);
    setActivity(null);
    setTab("summary");
    load();
    const id = window.setInterval(() => {
      if (document.visibilityState === "visible") load(true);
    }, 30000);
    return () => window.clearInterval(id);
  }, [agentId, load]);

  const updateControl = async (updates: { model?: string; thinkingLevel?: string }) => {
    setSavingControl(true);
    try {
      await onUpdateControl(agentId, updates);
      await load(true);
    } finally {
      setSavingControl(false);
    }
  };

  const running = jobs?.running || [];
  const stats = activity?.stats_7d;
  const currentModel = detail?.model || runtimeSettings?.agent_models?.[agentId] || "";
  const currentThinking = detail?.thinking_level || runtimeSettings?.agent_thinking_levels?.[agentId] || "auto";

  return (
    <div className="relative z-10 flex-1 min-h-0 overflow-y-auto">
      <div className="max-w-6xl mx-auto px-4 sm:px-8 py-4 sm:py-6 space-y-4">
        <div className="flex items-center justify-between gap-2">
          <button
            type="button"
            onClick={onBack}
            className="pressable glass-pill rounded-full px-3 py-1.5 inline-flex items-center gap-1.5 text-sm text-slate-200 hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/70"
          >
            <ArrowLeft className="w-4 h-4" aria-hidden="true" />
            La flota
          </button>
          <div className="flex items-center gap-2">
            <a
              href={activity?.langfuse_url || "https://cloud.langfuse.com/project/cmxjizs1301gkad0j8nsdp1p9/traces"}
              target="_blank"
              rel="noreferrer noopener"
              className="pressable glass-pill rounded-full px-3 py-1.5 inline-flex items-center gap-1.5 text-xs text-slate-300 hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/70"
            >
              <ExternalLink className="w-3.5 h-3.5" aria-hidden="true" />
              Ver en Langfuse
            </a>
            <button
              type="button"
              onClick={() => load()}
              disabled={loading}
              aria-label="Actualizar"
              className="pressable glass-pill rounded-full min-w-[36px] min-h-[36px] flex items-center justify-center text-slate-300 hover:text-white disabled:opacity-60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/70"
            >
              {loading ? <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" /> : <RefreshCw className="w-4 h-4" aria-hidden="true" />}
            </button>
          </div>
        </div>

        <header className="flex flex-col sm:flex-row sm:items-center gap-4">
          <span className="relative inline-flex self-center sm:self-auto">
            <span
              aria-hidden="true"
              className={`absolute inset-[-12%] rounded-full ${working ? "opacity-100" : "opacity-40"} ${working && !reducedMotion ? "animate-pulse" : ""}`}
              style={{ background: `radial-gradient(circle, ${color}55 0%, ${color}1f 45%, transparent 70%)` }}
            />
            <span className="relative">
              <AgentOrb
                role={role}
                color={color}
                ring={profile.ringStyle}
                working={working}
                orbSize="w-24 h-24 sm:w-28 sm:h-28"
                faceSize="w-[66px] h-[48px] sm:w-[78px] sm:h-[56px]"
                reducedMotion={reducedMotion}
              />
            </span>
          </span>
          <div className="min-w-0 text-center sm:text-left">
            <h1 className="font-display text-2xl sm:text-3xl font-semibold text-slate-100">{name}</h1>
            <p className="text-sm text-slate-400">{profession}</p>
            <p className="mt-1.5 text-xs">
              {working ? (
                <span className="text-emerald-200">● Trabajando{running[0] ? `: ${running[0].current_tool ? humanToolLabel(running[0].current_tool) : running[0].task}` : ""}</span>
              ) : (
                <span className="text-slate-500">En calma{jobs?.last ? ` · activo ${relTime(jobs.last.finished_at || jobs.last.started_at)}` : ""}</span>
              )}
            </p>
          </div>
        </header>

        <div role="tablist" aria-label={`Secciones de ${name}`} className="flex gap-1 overflow-x-auto glass-pill rounded-full p-1 w-full sm:w-fit">
          {TABS.map((t) => (
            <button
              key={t.id}
              type="button"
              role="tab"
              aria-selected={tab === t.id}
              onClick={() => setTab(t.id)}
              className={`pressable shrink-0 rounded-full px-3.5 py-1.5 text-xs transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/70 ${
                tab === t.id ? "bg-amber-500/20 text-amber-100" : "text-slate-400 hover:text-slate-200"
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>

        {failed && !detail && !activity && (
          <p className="text-sm text-rose-300 py-6 text-center">No he podido cargar a {name}. Prueba a actualizar.</p>
        )}
        {!failed && !detail && !activity && (
          <div className="flex items-center justify-center py-16 text-slate-400">
            <Loader2 className="w-5 h-5 animate-spin" aria-hidden="true" />
          </div>
        )}

        {tab === "summary" && (detail || activity) && (
          <div className="grid gap-4 grid-cols-1 lg:grid-cols-3">
            <div className="lg:col-span-2 space-y-4">
              {stats && (
                <Panel title="Últimos 7 días">
                  <div className="grid grid-cols-2 sm:grid-cols-5 gap-2">
                    <Kpi label="Turnos" value={String(stats.turns)} />
                    <Kpi label="Herramientas" value={String(stats.tool_calls)} />
                    <Kpi
                      label="Errores"
                      value={String(stats.errors)}
                      hint={stats.tool_calls ? `${stats.error_rate_pct.toLocaleString("es-ES")} % de llamadas` : undefined}
                      tone={stats.errors > 0 ? "error" : undefined}
                    />
                    <Kpi label="Tokens" value={fmtTokens(stats.tokens_in + stats.tokens_out)} hint={`${fmtTokens(stats.tokens_in)} entrada`} />
                    <Kpi label="Coste est." value={fmtUsd(stats.cost_usd)} hint={stats.latency_avg_ms ? `latencia ${fmtMs(stats.latency_avg_ms)}` : undefined} />
                  </div>
                </Panel>
              )}

              {running.length > 0 && (
                <Panel title="Ahora mismo">
                  <ul className="space-y-2">
                    {running.map((j) => (
                      <li key={j.job_id} className="flex items-start justify-between gap-3 rounded-2xl bg-emerald-500/[0.06] border border-emerald-400/15 px-3 py-2">
                        <span className="min-w-0 text-sm">
                          <span className="block text-slate-100 line-clamp-2">{j.task}</span>
                          <span className="block text-[11px] text-slate-400">
                            {j.current_tool ? humanToolLabel(j.current_tool) : "Pensando"} · {fmtMs(j.elapsed_ms)} · {j.mode === "background" ? "segundo plano" : "en vivo"}
                          </span>
                        </span>
                        <button
                          type="button"
                          onClick={() => onCancelJob(j.job_id)}
                          disabled={j.cancel_requested}
                          className="pressable shrink-0 inline-flex items-center gap-1 rounded-full border border-rose-400/30 bg-rose-500/10 px-2.5 py-1 text-[11px] text-rose-200 hover:bg-rose-500/20 disabled:opacity-50"
                        >
                          <Square className="w-3 h-3" aria-hidden="true" />
                          {j.cancel_requested ? "Parando…" : "Parar"}
                        </button>
                      </li>
                    ))}
                  </ul>
                </Panel>
              )}

              {detail && (
                <Panel title="Qué hace">
                  <p className="text-sm text-slate-200 leading-relaxed">{detail.description}</p>
                  {detail.skills.length > 0 && (
                    <div className="flex flex-wrap gap-1.5">
                      {detail.skills.map((s) => (
                        <span key={s} className="rounded-full bg-white/[0.05] border border-white/10 px-2 py-0.5 text-[11px] text-slate-300">
                          {s}
                        </span>
                      ))}
                    </div>
                  )}
                </Panel>
              )}

              {detail && detail.tools.length > 0 && (
                <Panel title={`Herramientas (${detail.tools.length})`} icon={<Wrench className="w-3.5 h-3.5" aria-hidden="true" />}>
                  <ul className="grid grid-cols-1 sm:grid-cols-2 gap-1.5">
                    {detail.tools.map((t) => (
                      <li key={t.name} className="rounded-xl bg-white/[0.03] px-2.5 py-1.5 min-w-0" title={t.description}>
                        <span className="block text-[12px] text-slate-200 truncate first-letter:uppercase">{humanToolLabel(t.name)}</span>
                        <span className="block text-[10.5px] text-slate-500 truncate font-mono">{t.name}</span>
                      </li>
                    ))}
                  </ul>
                </Panel>
              )}
            </div>

            <div className="space-y-4">
              {detail && (
                <Panel title="Modelo y razonamiento" icon={<Settings2 className="w-3.5 h-3.5" aria-hidden="true" />}>
                  {runtimeSettings?.available_models?.length ? (
                    <select
                      aria-label={`Modelo de ${name}`}
                      value={currentModel}
                      disabled={savingControl}
                      onChange={(e) => updateControl({ model: e.target.value })}
                      className="w-full rounded-xl bg-[#18161e] border border-white/12 px-3 py-2 text-xs text-slate-100 focus:outline-none focus:ring-2 focus:ring-amber-400/60"
                    >
                      {!runtimeSettings.available_models.some((m) => m.id === currentModel) && currentModel && (
                        <option value={currentModel}>{currentModel}</option>
                      )}
                      {runtimeSettings.available_models.map((m) => (
                        <option key={m.id} value={m.id}>
                          {m.label}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <p className="text-xs text-slate-300 font-mono">{currentModel}</p>
                  )}
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="text-[10.5px] text-slate-400 mr-1">Thinking:</span>
                    {THINKING_PILLS.map((lvl) => (
                      <button
                        key={lvl.id}
                        type="button"
                        disabled={savingControl}
                        aria-pressed={currentThinking === lvl.id}
                        onClick={() => updateControl({ thinkingLevel: lvl.id })}
                        className={`pressable px-2.5 py-1 rounded-lg text-[10.5px] font-mono border transition-colors ${
                          currentThinking === lvl.id
                            ? "bg-amber-500/25 border-amber-400/50 text-amber-100 font-semibold"
                            : "bg-white/[0.03] border-white/10 text-slate-400 hover:text-slate-200"
                        }`}
                      >
                        {lvl.label}
                      </button>
                    ))}
                  </div>
                  {savingControl && <p className="text-[10.5px] text-amber-300">Aplicando…</p>}
                  <button
                    type="button"
                    onClick={() => onInspect(agentId)}
                    className="pressable w-full rounded-xl border border-white/10 bg-white/[0.03] px-3 py-2 text-xs text-slate-200 hover:bg-white/[0.07]"
                  >
                    Instrucciones, prompt y preguntas rápidas…
                  </button>
                </Panel>
              )}

              {activity && activity.schedules.length > 0 && (
                <Panel title="Programaciones" icon={<CalendarClock className="w-3.5 h-3.5" aria-hidden="true" />}>
                  <ul className="space-y-2">
                    {activity.schedules.map((s) => (
                      <li key={s.id} className="text-sm">
                        <span className={`block ${s.enabled ? "text-slate-200" : "text-slate-500 line-through"}`}>{s.name}</span>
                        <span className="block text-[11px] text-slate-400">
                          {s.running ? "● ejecutándose ahora" : s.next_run_local ? `Próxima: ${s.next_run_local}` : s.description}
                        </span>
                      </li>
                    ))}
                  </ul>
                </Panel>
              )}

              {activity && activity.top_tools.length > 0 && (
                <Panel title="Lo que más usa (14 días)">
                  <ul className="space-y-1.5">
                    {activity.top_tools.map((t) => {
                      const max = activity.top_tools[0].count || 1;
                      return (
                        <li key={t.name} className="text-xs text-slate-300">
                          <div className="flex justify-between gap-2">
                            <span className="truncate first-letter:uppercase">{humanToolLabel(t.name)}</span>
                            <span className="font-mono-tabular shrink-0">
                              {t.count}
                              {t.errors > 0 && <span className="text-rose-300"> · {t.errors} err</span>}
                            </span>
                          </div>
                          <div className="h-1 rounded-full bg-white/[0.06] mt-1 overflow-hidden">
                            <div className="h-full rounded-full" style={{ width: `${(100 * t.count) / max}%`, background: color }} />
                          </div>
                        </li>
                      );
                    })}
                  </ul>
                </Panel>
              )}
            </div>
          </div>
        )}

        {tab === "activity" && activity && (
          <Panel title="Ejecuciones recientes">
            {activity.recent_runs.length === 0 ? (
              <p className="text-sm text-slate-400">{name} no ha trabajado en los últimos {activity.days} días.</p>
            ) : (
              <ol className="relative space-y-2 border-l border-white/10 ml-1.5">
                {activity.recent_runs.map((r, i) => (
                  <li key={`${r.created_at}-${i}`} className="pl-4 relative">
                    <span aria-hidden="true" className="absolute -left-[5px] top-2 w-2.5 h-2.5 rounded-full" style={{ background: color }} />
                    <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[11px] text-slate-400">
                      <time dateTime={r.created_at} title={absTime(r.created_at)}>
                        {absTime(r.created_at)}
                      </time>
                      <span className="rounded-full bg-white/[0.05] px-1.5 py-0.5 text-slate-300">{CHANNEL_LABEL[r.channel] || r.channel}</span>
                      <span className="font-mono-tabular">
                        {fmtTokens(r.tokens_in)} → {fmtTokens(r.tokens_out)} tokens
                      </span>
                      <span className="font-mono truncate text-slate-500">{r.model}</span>
                    </div>
                    <p className="text-sm text-slate-200 mt-0.5 line-clamp-3 whitespace-pre-line">{r.summary || "—"}</p>
                  </li>
                ))}
              </ol>
            )}
          </Panel>
        )}

        {tab === "logs" && activity && (
          <ToolLogs activity={activity} filter={toolFilter} onFilter={setToolFilter} />
        )}

        {tab === "metrics" && activity && <AgentMetrics activity={activity} />}
      </div>
    </div>
  );
};

const ToolLogs: React.FC<{
  activity: AgentActivity;
  filter: "all" | "ok" | "error";
  onFilter: (f: "all" | "ok" | "error") => void;
}> = ({ activity, filter, onFilter }) => {
  const calls = activity.recent_tool_calls.filter((c) => (filter === "all" ? true : filter === "error" ? c.is_error : !c.is_error));
  const errorCount = activity.recent_tool_calls.filter((c) => c.is_error).length;
  return (
    <div className="space-y-4">
      <Panel title="Llamadas a herramientas" icon={<Wrench className="w-3.5 h-3.5" aria-hidden="true" />}>
        <div className="flex flex-wrap gap-1.5" role="group" aria-label="Filtrar por estado">
          {(
            [
              ["all", `Todas (${activity.recent_tool_calls.length})`],
              ["ok", "Correctas"],
              ["error", `Errores (${errorCount})`],
            ] as const
          ).map(([id, label]) => (
            <button
              key={id}
              type="button"
              aria-pressed={filter === id}
              onClick={() => onFilter(id)}
              className={`pressable rounded-full px-2.5 py-1 text-[11px] border ${
                filter === id ? "bg-amber-500/20 border-amber-400/40 text-amber-100" : "border-white/10 text-slate-400 hover:text-slate-200"
              }`}
            >
              {label}
            </button>
          ))}
        </div>
        {calls.length === 0 ? (
          <p className="text-sm text-slate-400">Nada por aquí con ese filtro.</p>
        ) : (
          <ul className="space-y-1.5">
            {calls.map((c) => (
              <li key={c.id}>
                <details
                  className={`group rounded-2xl border px-3 py-2 ${
                    c.is_error ? "border-rose-400/25 bg-rose-500/[0.06]" : "border-white/[0.06] bg-white/[0.02]"
                  }`}
                >
                  <summary className="flex cursor-pointer list-none items-center justify-between gap-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/70 rounded-lg">
                    <span className="min-w-0">
                      <span className="block text-sm text-slate-200 truncate first-letter:uppercase">{humanToolLabel(c.tool_name)}</span>
                      <span className="block text-[10.5px] text-slate-500 font-mono truncate">
                        {c.tool_name} · {absTime(c.created_at)} · {CHANNEL_LABEL[c.channel] || c.channel}
                      </span>
                    </span>
                    <StatusBadge status={c.status} isError={c.is_error} />
                  </summary>
                  <div className="mt-2 grid gap-2 md:grid-cols-2">
                    <div className="min-w-0">
                      <p className="text-[10px] uppercase tracking-wide text-slate-500 mb-1">Argumentos</p>
                      <pre className="max-h-48 overflow-auto rounded-xl bg-black/30 p-2 text-[11px] text-slate-300 whitespace-pre-wrap break-words">
                        {prettyJson(c.arguments_preview)}
                      </pre>
                    </div>
                    <div className="min-w-0">
                      <p className="text-[10px] uppercase tracking-wide text-slate-500 mb-1">Resultado</p>
                      <pre className="max-h-48 overflow-auto rounded-xl bg-black/30 p-2 text-[11px] text-slate-300 whitespace-pre-wrap break-words">
                        {c.result_preview || "—"}
                      </pre>
                    </div>
                  </div>
                </details>
              </li>
            ))}
          </ul>
        )}
      </Panel>

      {activity.background_jobs.length > 0 && (
        <Panel title="Tareas en segundo plano">
          <ul className="space-y-1.5">
            {activity.background_jobs.map((j) => (
              <li key={j.job_id} className="rounded-2xl border border-white/[0.06] bg-white/[0.02] px-3 py-2">
                <div className="flex items-start justify-between gap-2">
                  <span className="text-sm text-slate-200 line-clamp-2">{j.task}</span>
                  <StatusBadge status={j.status} />
                </div>
                <p className="text-[10.5px] text-slate-500 mt-0.5">
                  {absTime(j.started_at)}
                  {j.finished_at ? ` → ${absTime(j.finished_at)}` : ""}
                </p>
                {(j.error || j.reply_preview) && (
                  <p className={`text-[11px] mt-1 line-clamp-3 ${j.error ? "text-rose-200" : "text-slate-400"}`}>{j.error || j.reply_preview}</p>
                )}
              </li>
            ))}
          </ul>
        </Panel>
      )}
    </div>
  );
};

function prettyJson(raw: string): string {
  try {
    return JSON.stringify(JSON.parse(raw), null, 2);
  } catch {
    return raw || "—";
  }
}

const AgentMetrics: React.FC<{ activity: AgentActivity }> = ({ activity }) => {
  const p = useChartPalette();
  const s = activity.series;
  const labels = useMemo(() => s.map((d) => shortDay(d.date)), [s]);
  const hasLatency = s.some((d) => d.latency_avg_ms !== null);
  const errorRate = useMemo(
    () => s.map((d) => (d.tool_calls ? Math.round((1000 * d.errors) / d.tool_calls) / 10 : null)),
    [s],
  );

  const charts = useMemo(() => {
    const int = (v: number) => v.toLocaleString("es-ES");
    return {
      calls: {
        grid: baseGrid({ top: 26 }),
        legend: legend(p),
        tooltip: axisTooltip(p, int),
        xAxis: dayAxis(p, labels),
        yAxis: valueAxis(p),
        series: [
          barSeries("Correctas", s.map((d) => d.tool_calls - d.errors), p.series[0], { stack: "calls", itemStyle: { color: p.series[0], borderRadius: 0, borderColor: p.surface, borderWidth: 1 } }),
          barSeries("Errores", s.map((d) => d.errors), p.critical, { stack: "calls", itemStyle: { color: p.critical, borderRadius: [4, 4, 0, 0], borderColor: p.surface, borderWidth: 1 } }),
        ],
      },
      runs: {
        grid: baseGrid(),
        tooltip: axisTooltip(p, int),
        xAxis: dayAxis(p, labels),
        yAxis: valueAxis(p),
        series: [barSeries("Turnos", s.map((d) => d.runs), p.series[0])],
      },
      tokens: {
        grid: baseGrid({ top: 26 }),
        legend: legend(p),
        tooltip: axisTooltip(p, (v) => fmtTokens(v)),
        xAxis: dayAxis(p, labels),
        yAxis: valueAxis(p, (v) => fmtTokens(v)),
        series: [
          barSeries("Entrada", s.map((d) => d.tokens_in), p.series[0], { stack: "tok", itemStyle: { color: p.series[0], borderRadius: 0, borderColor: p.surface, borderWidth: 1 } }),
          barSeries("Salida", s.map((d) => d.tokens_out), p.series[1], { stack: "tok", itemStyle: { color: p.series[1], borderRadius: [4, 4, 0, 0], borderColor: p.surface, borderWidth: 1 } }),
        ],
      },
      cost: {
        grid: baseGrid(),
        tooltip: axisTooltip(p, (v) => fmtUsd(v)),
        xAxis: dayAxis(p, labels),
        yAxis: valueAxis(p, (v) => `${v.toLocaleString("es-ES", { maximumFractionDigits: 3 })} $`),
        series: [barSeries("Coste estimado", s.map((d) => d.cost_usd), p.series[0])],
      },
      errorRate: {
        grid: baseGrid(),
        tooltip: axisTooltip(p, (v) => `${v.toLocaleString("es-ES")} %`),
        xAxis: dayAxis(p, labels),
        yAxis: { ...valueAxis(p, (v) => `${v} %`), min: 0, max: (v: { max: number }) => Math.max(10, Math.ceil(v.max / 10) * 10) },
        series: [lineSeries("Tasa de error", errorRate, p.series[0], { showSymbol: true, symbolSize: 6 })],
      },
      latency: {
        grid: baseGrid({ top: 26 }),
        legend: legend(p),
        tooltip: axisTooltip(p, (v) => fmtMs(v)),
        xAxis: dayAxis(p, labels),
        yAxis: valueAxis(p, (v) => fmtMs(v)),
        series: [
          lineSeries("Media", s.map((d) => d.latency_avg_ms), p.series[0], { showSymbol: true, symbolSize: 6 }),
          lineSeries("p95", s.map((d) => d.latency_p95_ms), p.series[1], { showSymbol: true, symbolSize: 6 }),
        ],
      },
    };
  }, [p, s, labels, errorRate]);

  const days = (d: ActivityDay, ...cols: Array<string | number | null>) => [d.date, ...cols];
  return (
    <div className="grid gap-4 grid-cols-1 md:grid-cols-2">
      <Panel title={`Últimos ${activity.days} días`} className="md:col-span-2">
        <div className="grid gap-5 grid-cols-1 md:grid-cols-2">
          <DataChart
            title="Llamadas a herramientas por día"
            subtitle="Correctas y con error"
            option={charts.calls}
            table={{ columns: ["Día", "Correctas", "Errores"], rows: s.map((d) => days(d, d.tool_calls - d.errors, d.errors)) }}
          />
          <DataChart
            title="Turnos por día"
            option={charts.runs}
            table={{ columns: ["Día", "Turnos"], rows: s.map((d) => days(d, d.runs)) }}
          />
          <DataChart
            title="Tokens por día"
            option={charts.tokens}
            table={{ columns: ["Día", "Entrada", "Salida"], rows: s.map((d) => days(d, d.tokens_in, d.tokens_out)) }}
          />
          <DataChart
            title="Coste estimado por día (USD)"
            option={charts.cost}
            table={{ columns: ["Día", "Coste $"], rows: s.map((d) => days(d, d.cost_usd)) }}
          />
          <DataChart
            title="Tasa de error de herramientas (%)"
            subtitle="Días sin llamadas quedan en blanco"
            option={charts.errorRate}
            table={{ columns: ["Día", "% error", "Llamadas"], rows: s.map((d, i) => days(d, errorRate[i], d.tool_calls)) }}
          />
          {hasLatency && (
            <DataChart
              title="Latencia por día"
              subtitle={activity.agent_id === "orchestrator" ? "Turno completo" : "Tiempo de trabajo del agente"}
              option={charts.latency}
              table={{
                columns: ["Día", "Media", "p95"],
                rows: s.map((d) => days(d, fmtMs(d.latency_avg_ms), fmtMs(d.latency_p95_ms))),
              }}
            />
          )}
        </div>
      </Panel>
    </div>
  );
};

export default AgentDetail;
