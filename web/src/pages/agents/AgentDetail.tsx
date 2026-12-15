import React, { Suspense, lazy, useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  ArrowLeft,
  Brain,
  CalendarClock,
  Check,
  CheckCircle2,
  ExternalLink,
  GitBranch,
  Loader2,
  Mic,
  RefreshCw,
  Settings2,
  Sparkles,
  Square,
  Timer,
  Wrench,
} from "lucide-react";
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
import { MarkdownContent } from "../../components/MarkdownContent";
import { TraceWaterfall } from "../../components/TraceWaterfall";
import { Button, Card, EmptyState, IconButton, SectionLabel, Segmented } from "../../components/ui/kit";
import type { AgentDetailResponse, RuntimeSettingsResponse, TurnTrace } from "../../types";
import { humanToolLabel } from "../../utils/toolLabels";
import { fmtNumber, plural } from "../../utils/format";
import { AGENT_STATE_LABEL, agentColor, agentProfile, agentRole, thinkingLabel } from "../../utils/agents";
import { absTime, fmtMs, fmtTokens, fmtUsd, relTime, type AgentJobs, type FleetAgent } from "./agentUtils";

/** A tool's name for the tools list ("Delegar en Natalia" rather than the in-progress label). */
function toolName(name: string): string {
  const m = /^delegate_to_(.+)$/.exec(name);
  return m ? `Delegar en ${agentProfile(m[1]).name}` : humanToolLabel(name);
}

const RepoGitPanel = lazy(() => import("../../components/agents/RepoGitPanel"));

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

type Tab = "summary" | "activity" | "logs" | "metrics" | "setup" | "code";

const CHANNEL_LABEL: Record<string, string> = { web: "Web", telegram: "Telegram", programada: "Programada" };
const DEFAULT_THINKING = ["auto", "none", "low", "medium", "high", "xhigh"];
const LANGFUSE_FALLBACK = "https://cloud.langfuse.com/project/cmxjizs1301gkad0j8nsdp1p9/traces";

interface AgentDetailProps {
  agentId: string;
  meta?: FleetAgent;
  jobs?: AgentJobs;
  working: boolean;
  onBack: () => void;
  /** Kept for compatibility; the full page no longer needs the quick peek. */
  onInspect?: (agentId: string) => void;
  runtimeSettings: RuntimeSettingsResponse | null;
  onUpdateControl: (agentId: string, updates: { model?: string; thinkingLevel?: string }) => Promise<void>;
  onCancelJob: (jobId: string) => Promise<void>;
}

const Panel: React.FC<{ title: string; icon?: React.ComponentType<{ className?: string }>; right?: React.ReactNode; children: React.ReactNode; className?: string }> = ({
  title,
  icon,
  right,
  children,
  className = "",
}) => (
  <Card className={`p-4 sm:p-5 space-y-3 ${className}`}>
    <h2>
      <SectionLabel icon={icon} right={right}>
        {title}
      </SectionLabel>
    </h2>
    {children}
  </Card>
);

const Kpi: React.FC<{ label: string; value: string; hint?: string; tone?: "error" }> = ({ label, value, hint, tone }) => (
  <div className="rounded-xl bg-fg/[0.04] px-3 py-2.5 min-w-0">
    <p className="text-[11px] text-fg-2">{label}</p>
    <p className={`text-lg font-mono-tabular ${tone === "error" ? "text-ink-rose" : "text-fg"}`}>{value}</p>
    {hint && <p className="text-[11px] text-fg-3 truncate">{hint}</p>}
  </div>
);

const StatusBadge: React.FC<{ status: string; isError?: boolean }> = ({ status, isError }) => {
  const err = isError ?? ["error", "failed", "timeout", "cancelled", "interrupted"].includes(status);
  const ok = ["ok", "done", "success", "completed"].includes(status);
  const label = err ? (status === "cancelled" ? "Cancelada" : "Error") : ok ? "Correcta" : status === "running" ? "En curso" : status;
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] border shrink-0 ${
        err
          ? "bg-rose-500/15 border-rose-400/30 text-ink-rose"
          : ok
            ? "bg-emerald-500/10 border-emerald-400/20 text-ink-emerald"
            : "bg-fg/[0.05] border-fg/10 text-fg-2"
      }`}
    >
      {err ? <AlertTriangle className="w-3 h-3" aria-hidden="true" /> : ok ? <CheckCircle2 className="w-3 h-3" aria-hidden="true" /> : null}
      {label}
    </span>
  );
};

const LangfuseLink: React.FC<{ href?: string }> = ({ href }) => (
  <a
    href={href || LANGFUSE_FALLBACK}
    target="_blank"
    rel="noreferrer noopener"
    className="inline-flex items-center gap-1 rounded-lg px-1.5 py-1 text-[11px] text-fg-2 hover:text-fg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70"
  >
    <ExternalLink className="w-3.5 h-3.5" aria-hidden="true" />
    Ver en Langfuse
  </a>
);

const selectCls =
  "w-full min-h-[40px] rounded-xl bg-popover border border-line px-3 py-2 text-[13px] text-fg truncate focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70 disabled:opacity-60";

export const AgentDetail: React.FC<AgentDetailProps> = ({
  agentId,
  meta,
  jobs,
  working,
  onBack,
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

  const role = agentRole(agentId);
  const profile = agentProfile(agentId);
  const name = detail?.name || meta?.name || profile.name;
  const profession = detail?.profession || meta?.profession || profile.profession;
  const color = agentColor(agentId, detail?.color || meta?.color);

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
  const models = runtimeSettings?.available_models || [];
  const currentModelLabel = models.find((m) => m.id === currentModel)?.label || currentModel;
  const thinkingIds = useMemo(() => {
    const ids = runtimeSettings?.available_thinking_levels?.map((t) => t.id) || DEFAULT_THINKING;
    return ids.includes(currentThinking) ? ids : [...ids, currentThinking];
  }, [runtimeSettings?.available_thinking_levels, currentThinking]);

  const tabs = useMemo(() => {
    const list: Array<{ id: Tab; label: string }> = [
      { id: "summary", label: "Resumen" },
      { id: "activity", label: "Actividad" },
      { id: "logs", label: "Registro" },
      { id: "metrics", label: "Métricas" },
      { id: "setup", label: "Instrucciones y herramientas" },
    ];
    if (agentId === "engineer") list.push({ id: "code", label: "Código" });
    return list;
  }, [agentId]);

  const doing = running[0] ? (running[0].current_tool ? humanToolLabel(running[0].current_tool) : running[0].task) : "";
  const lastAt = jobs?.last ? relTime(jobs.last.finished_at || jobs.last.started_at) : "";

  return (
    <div className="relative z-10 flex-1 min-h-0 overflow-y-auto">
      <div className="max-w-6xl mx-auto px-4 sm:px-8 py-4 sm:py-6 space-y-4">
        <div className="flex items-center justify-between gap-2">
          <Button variant="ghost" icon={ArrowLeft} onClick={onBack} className="min-h-[40px] -ml-2">
            La flota
          </Button>
          <IconButton label="Actualizar" onClick={() => load()} disabled={loading}>
            {loading ? <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" /> : <RefreshCw className="w-4 h-4" aria-hidden="true" />}
          </IconButton>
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
            <h1 className="font-display text-2xl sm:text-3xl font-semibold text-fg">{name}</h1>
            <p className="text-sm text-fg-2">{profession}</p>
            <p className="mt-1.5 text-xs">
              {working ? (
                <span className="text-ink-emerald">
                  ● {AGENT_STATE_LABEL.working}
                  {doing ? `: ${doing}` : ""}
                </span>
              ) : (
                <span className="text-fg-3">
                  {AGENT_STATE_LABEL.calm}
                  {lastAt ? ` · activo ${lastAt}` : ""}
                </span>
              )}
            </p>
          </div>
        </header>

        <div className="overflow-x-auto -mx-4 px-4 sm:mx-0 sm:px-0">
          <div className="w-max"><Segmented label={`Secciones de ${name}`} value={tab} options={tabs} onChange={setTab} /></div>
        </div>

        {failed && !detail && !activity && (
          <p className="text-sm text-ink-rose py-6 text-center">No he podido cargar a {name}. Prueba a actualizar.</p>
        )}
        {!failed && !detail && !activity && (
          <div className="flex items-center justify-center py-16 text-fg-2">
            <Loader2 className="w-5 h-5 animate-spin" aria-hidden="true" />
          </div>
        )}

        {tab === "summary" && (detail || activity) && (
          <div className="grid gap-4 grid-cols-1 lg:grid-cols-3">
            <div className="lg:col-span-2 space-y-4 min-w-0">
              {running.length > 0 && (
                <Panel title="Ahora mismo">
                  <ul className="space-y-2">
                    {running.map((j) => (
                      <li key={j.job_id} className="flex items-start justify-between gap-3 rounded-xl bg-emerald-500/[0.06] border border-emerald-400/15 px-3 py-2">
                        <span className="min-w-0 text-sm">
                          <span className="block text-fg line-clamp-2">{j.task}</span>
                          <span className="block text-[11px] text-fg-2">
                            {j.current_tool ? humanToolLabel(j.current_tool) : AGENT_STATE_LABEL.thinking} · {fmtMs(j.elapsed_ms)} ·{" "}
                            {j.mode === "background" ? "segundo plano" : "en vivo"}
                          </span>
                        </span>
                        <Button variant="danger" size="sm" icon={Square} onClick={() => onCancelJob(j.job_id)} disabled={j.cancel_requested}>
                          {j.cancel_requested ? "Parando…" : "Parar"}
                        </Button>
                      </li>
                    ))}
                  </ul>
                </Panel>
              )}

              {stats && (
                <Panel title="Últimos 7 días">
                  <div className="grid grid-cols-2 sm:grid-cols-5 gap-2">
                    <Kpi label="Turnos" value={fmtNumber(stats.turns)} />
                    <Kpi label="Herramientas" value={fmtNumber(stats.tool_calls)} />
                    <Kpi
                      label="Errores"
                      value={fmtNumber(stats.errors)}
                      hint={stats.tool_calls ? `${fmtNumber(stats.error_rate_pct, 1)} % de llamadas` : undefined}
                      tone={stats.errors > 0 ? "error" : undefined}
                    />
                    <Kpi label="Tokens" value={fmtTokens(stats.tokens_in + stats.tokens_out)} hint={`${fmtTokens(stats.tokens_in)} de entrada`} />
                    <Kpi label="Coste estimado" value={fmtUsd(stats.cost_usd)} hint={stats.latency_avg_ms ? `latencia ${fmtMs(stats.latency_avg_ms)}` : undefined} />
                  </div>
                </Panel>
              )}

              {detail && (
                <Panel title="Qué hace">
                  <p className="text-sm text-fg leading-relaxed">{detail.description || "—"}</p>
                  {detail.skills.length > 0 && (
                    <div className="flex flex-wrap gap-1.5">
                      {detail.skills.map((sk) => (
                        <span key={sk} className="rounded-full bg-fg/[0.05] border border-fg/10 px-2 py-0.5 text-[11px] text-fg-2">
                          {sk}
                        </span>
                      ))}
                    </div>
                  )}
                </Panel>
              )}

              {detail && detail.learned_preferences.length > 0 && (
                <Panel title="Lo que recuerda de ti" icon={Brain}>
                  <ul className="divide-y divide-line">
                    {detail.learned_preferences.map((pref) => (
                      <li key={pref.id} className="py-2 text-sm text-fg leading-relaxed">
                        {pref.rule_text}
                      </li>
                    ))}
                  </ul>
                </Panel>
              )}
            </div>

            <div className="space-y-4 min-w-0">
              {detail && (
                <Panel title="Modelo y razonamiento" icon={Settings2} right={savingControl ? <span className="text-[11px] text-ink-amber">Aplicando…</span> : undefined}>
                  <label className="block space-y-1">
                    <span className="text-[11px] text-fg-2">Modelo</span>
                    {models.length ? (
                      <select
                        aria-label={`Modelo de ${name}`}
                        title={currentModelLabel}
                        value={currentModel}
                        disabled={savingControl}
                        onChange={(e) => updateControl({ model: e.target.value })}
                        className={selectCls}
                      >
                        {!models.some((m) => m.id === currentModel) && currentModel && <option value={currentModel}>{currentModel}</option>}
                        {models.map((m) => (
                          <option key={m.id} value={m.id} title={m.label}>
                            {m.label}
                          </option>
                        ))}
                      </select>
                    ) : (
                      <p className="text-xs text-fg-2 font-mono-tabular break-all">{currentModel || "—"}</p>
                    )}
                  </label>
                  {currentModelLabel && models.length > 0 && <p className="text-[11px] text-fg-3 leading-snug">{currentModelLabel}</p>}
                  <label className="block space-y-1">
                    <span className="text-[11px] text-fg-2">Razonamiento</span>
                    <select
                      aria-label={`Razonamiento de ${name}`}
                      value={currentThinking}
                      disabled={savingControl}
                      onChange={(e) => updateControl({ thinkingLevel: e.target.value })}
                      className={selectCls}
                    >
                      {thinkingIds.map((id) => (
                        <option key={id} value={id}>
                          {thinkingLabel(id)}
                        </option>
                      ))}
                    </select>
                  </label>
                  <p className="text-[11px] text-fg-3">Los cambios se aplican al momento, desde su próximo turno.</p>
                </Panel>
              )}

              {activity && activity.schedules.length > 0 && (
                <Panel title="Programaciones" icon={CalendarClock}>
                  <ul className="space-y-2">
                    {activity.schedules.map((sc) => (
                      <li key={sc.id} className="text-sm">
                        <span className={`block ${sc.enabled ? "text-fg" : "text-fg-3 line-through"}`}>{sc.name}</span>
                        <span className="block text-[11px] text-fg-2">
                          {sc.running ? "● ejecutándose ahora" : sc.next_run_local ? `Próxima: ${sc.next_run_local}` : sc.description || "—"}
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
                        <li key={t.name} className="text-xs text-fg-2">
                          <div className="flex justify-between gap-2">
                            <span className="truncate first-letter:uppercase">{humanToolLabel(t.name)}</span>
                            <span className="font-mono-tabular shrink-0">
                              {fmtNumber(t.count)}
                              {t.errors > 0 && <span className="text-ink-rose"> · {plural(t.errors, "error", "errores")}</span>}
                            </span>
                          </div>
                          <div className="h-1 rounded-full bg-fg/[0.06] mt-1 overflow-hidden">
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
          <Panel title="Ejecuciones recientes" right={<LangfuseLink href={activity.langfuse_url} />}>
            {activity.recent_runs.length === 0 ? (
              <EmptyState title={`${name} no ha trabajado en los últimos ${activity.days} días`} />
            ) : (
              <ol className="relative space-y-3 border-l border-line ml-1.5">
                {activity.recent_runs.map((r, i) => (
                  <li key={`${r.created_at}-${i}`} className="pl-4 relative">
                    <span aria-hidden="true" className="absolute -left-[5px] top-2 w-2.5 h-2.5 rounded-full" style={{ background: color }} />
                    <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[11px] text-fg-2">
                      <time dateTime={r.created_at}>{absTime(r.created_at)}</time>
                      <span className="rounded-full bg-fg/[0.05] px-1.5 py-0.5 text-fg-2">{CHANNEL_LABEL[r.channel] || r.channel}</span>
                      <span className="font-mono-tabular">
                        {fmtTokens(r.tokens_in)} → {fmtTokens(r.tokens_out)} tokens
                      </span>
                      <span className="truncate text-fg-3">{r.model}</span>
                    </div>
                    <div className="mt-0.5 text-sm text-fg line-clamp-4 overflow-hidden">
                      {r.summary ? <MarkdownContent content={r.summary} /> : "—"}
                    </div>
                  </li>
                ))}
              </ol>
            )}
          </Panel>
        )}

        {tab === "logs" && activity && <ToolLogs activity={activity} filter={toolFilter} onFilter={setToolFilter} />}

        {tab === "metrics" && activity && <AgentMetrics activity={activity} traces={detail?.recent_traces} />}

        {tab === "setup" && detail && <AgentSetup detail={detail} onSaved={() => load(true)} />}

        {tab === "code" && agentId === "engineer" && (
          <Panel title="Repositorio" icon={GitBranch}>
            <Suspense fallback={<Loader2 className="w-5 h-5 animate-spin text-fg-2" aria-hidden="true" />}>
              <RepoGitPanel />
            </Suspense>
          </Panel>
        )}
      </div>
    </div>
  );
};

/** Extra instructions (personality), voice and tools: the agent's set-up. */
const AgentSetup: React.FC<{ detail: AgentDetailResponse; onSaved: () => void }> = ({ detail, onSaved }) => {
  const [draft, setDraft] = useState(detail.custom_instructions || "");
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState("");
  const original = detail.custom_instructions || "";

  useEffect(() => {
    setDraft(detail.custom_instructions || "");
  }, [detail.id, detail.custom_instructions]);

  const save = async () => {
    setSaving(true);
    setError("");
    try {
      const res = await fetch(`/api/agents/${encodeURIComponent(detail.id)}/prompt`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ custom_instructions: draft }),
      });
      if (!res.ok) throw new Error(String(res.status));
      setSaved(true);
      window.setTimeout(() => setSaved(false), 2000);
      onSaved();
    } catch {
      setError("No se ha podido guardar. Inténtalo de nuevo.");
    } finally {
      setSaving(false);
    }
  };

  const voice = (detail.voice || "").replace("es-ES-", "").replace("Neural", "");
  return (
    <div className="grid gap-4 grid-cols-1 lg:grid-cols-3">
      <div className="lg:col-span-2 space-y-4 min-w-0">
        <Panel title="Instrucciones extra" icon={Sparkles}>
          <label htmlFor="agent-custom-prompt" className="block text-xs text-fg-2">
            Personalidad y reglas que se suman a sus instrucciones de base. Se aplican desde su próximo turno.
          </label>
          <textarea
            id="agent-custom-prompt"
            rows={5}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            placeholder="Ej.: Háblame más cercano, prioriza notas en 04_Recursos…"
            className="w-full rounded-xl bg-well border border-line p-3 text-sm text-fg placeholder:text-fg-3 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70"
          />
          <div className="flex items-center justify-end gap-2">
            {error && <span className="text-[11px] text-ink-rose mr-auto">{error}</span>}
            {saved && (
              <span className="inline-flex items-center gap-1 text-[11px] text-ink-emerald" role="status">
                <Check className="w-3.5 h-3.5" aria-hidden="true" /> Guardado
              </span>
            )}
            {draft !== original && !saving && (
              <Button variant="ghost" size="sm" onClick={() => setDraft(original)}>
                Descartar
              </Button>
            )}
            <Button variant="primary" onClick={save} disabled={saving || draft === original}>
              {saving ? "Guardando…" : "Guardar instrucciones"}
            </Button>
          </div>
        </Panel>

        {detail.system_prompt_preview && (
          <Panel title="Instrucciones de base">
            <pre className="max-h-72 overflow-auto rounded-xl bg-well p-3 font-sans text-[12px] leading-relaxed text-fg-2 whitespace-pre-wrap break-words">
              {detail.system_prompt_preview}
            </pre>
          </Panel>
        )}
      </div>

      <div className="space-y-4 min-w-0">
        <Panel title="Voz" icon={Mic}>
          <p className="text-sm text-fg">{voice || "—"}</p>
        </Panel>
        <Panel title={`Herramientas (${detail.tools.length})`} icon={Wrench}>
          {detail.tools.length === 0 ? (
            <p className="text-sm text-fg-2">Sin herramientas propias.</p>
          ) : (
            <ul className="space-y-1.5">
              {detail.tools.map((t) => (
                <li key={t.name} className="rounded-xl bg-fg/[0.03] px-2.5 py-1.5 min-w-0" title={t.description}>
                  <span className="block text-[12.5px] text-fg truncate first-letter:uppercase">{toolName(t.name)}</span>
                  <span className="block text-[11px] text-fg-3 truncate">{t.description || t.name}</span>
                </li>
              ))}
            </ul>
          )}
        </Panel>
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
      <Panel title="Llamadas a herramientas" icon={Wrench} right={<LangfuseLink href={activity.langfuse_url} />}>
        <div className="overflow-x-auto">
          <Segmented
            size="sm"
            label="Filtrar por estado"
            value={filter}
            onChange={onFilter}
            options={[
              { id: "all", label: "Todas", count: activity.recent_tool_calls.length },
              { id: "ok", label: "Correctas" },
              { id: "error", label: "Errores", count: errorCount },
            ]}
          />
        </div>
        {calls.length === 0 ? (
          <EmptyState title="Nada por aquí con ese filtro" />
        ) : (
          <ul className="space-y-1.5">
            {calls.map((c) => (
              <li key={c.id}>
                <details
                  className={`group rounded-xl border px-3 py-2 ${
                    c.is_error ? "border-rose-400/25 bg-rose-500/[0.06]" : "border-fg/[0.06] bg-fg/[0.02]"
                  }`}
                >
                  <summary className="flex cursor-pointer list-none items-center justify-between gap-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70 rounded-lg min-h-[40px]">
                    <span className="min-w-0">
                      <span className="block text-sm text-fg truncate first-letter:uppercase">{humanToolLabel(c.tool_name)}</span>
                      <span className="block text-[11px] text-fg-3 truncate">
                        {absTime(c.created_at)} · {CHANNEL_LABEL[c.channel] || c.channel} · <span className="font-mono-tabular">{c.tool_name}</span>
                      </span>
                    </span>
                    <StatusBadge status={c.status} isError={c.is_error} />
                  </summary>
                  <div className="mt-2 grid gap-2 md:grid-cols-2">
                    <div className="min-w-0">
                      <p className="text-[11px] text-fg-3 mb-1">Argumentos</p>
                      <pre className="max-h-48 overflow-auto rounded-xl bg-well p-2 text-[11px] text-fg-2 whitespace-pre-wrap break-words">
                        {prettyJson(c.arguments_preview)}
                      </pre>
                    </div>
                    <div className="min-w-0">
                      <p className="text-[11px] text-fg-3 mb-1">Resultado</p>
                      <pre className="max-h-48 overflow-auto rounded-xl bg-well p-2 text-[11px] text-fg-2 whitespace-pre-wrap break-words">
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
              <li key={j.job_id} className="rounded-xl border border-line bg-fg/[0.02] px-3 py-2">
                <div className="flex items-start justify-between gap-2">
                  <span className="text-sm text-fg line-clamp-2">{j.task}</span>
                  <StatusBadge status={j.status} />
                </div>
                <p className="text-[11px] text-fg-3 mt-0.5">
                  {absTime(j.started_at)}
                  {j.finished_at ? ` → ${absTime(j.finished_at)}` : ""}
                </p>
                {(j.error || j.reply_preview) && (
                  <p className={`text-[11px] mt-1 line-clamp-3 ${j.error ? "text-ink-rose" : "text-fg-2"}`}>{j.error || j.reply_preview}</p>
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

const AgentMetrics: React.FC<{ activity: AgentActivity; traces?: TurnTrace[] }> = ({ activity, traces }) => {
  const p = useChartPalette();
  const s = activity.series;
  const labels = useMemo(() => s.map((d) => shortDay(d.date)), [s]);
  const hasLatency = s.some((d) => d.latency_avg_ms !== null);
  const errorRate = useMemo(
    () => s.map((d) => (d.tool_calls ? Math.round((1000 * d.errors) / d.tool_calls) / 10 : null)),
    [s],
  );

  const charts = useMemo(() => {
    const int = (v: number) => fmtNumber(v);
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
        yAxis: valueAxis(p, (v) => fmtUsd(v)),
        series: [barSeries("Coste estimado", s.map((d) => d.cost_usd), p.series[0])],
      },
      errorRate: {
        grid: baseGrid(),
        tooltip: axisTooltip(p, (v) => `${fmtNumber(v, 1)} %`),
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
      <Panel title={`Últimos ${activity.days} días`} className="md:col-span-2" right={<LangfuseLink href={activity.langfuse_url} />}>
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
            title="Coste estimado por día ($)"
            option={charts.cost}
            table={{ columns: ["Día", "Coste ($)"], rows: s.map((d) => days(d, d.cost_usd)) }}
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
      {traces && traces.length > 0 && (
        <Panel title="Tiempos de los últimos turnos" icon={Timer} className="md:col-span-2">
          <TraceWaterfall traces={traces} highlightAgent={activity.agent_id} />
        </Panel>
      )}
    </div>
  );
};

export default AgentDetail;
