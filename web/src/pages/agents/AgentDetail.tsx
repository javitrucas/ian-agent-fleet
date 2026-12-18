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
import { AgentOrb, MOLA_KEY } from "./AgentOrb";
import { useReducedMotion } from "../../components/uiMotion";
import { PopoutButton } from "../../components/windows/popout";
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
import {
  absTime,
  consumeDetailView,
  fmtMs,
  fmtTokens,
  fmtUsd,
  relTime,
  toolDisplayName,
  type AgentJobs,
  type DetailTab,
  type FleetAgent,
  type ToolFilter,
} from "./agentUtils";
import { failureReason, todayStats, type ActivityDay, type AgentActivity } from "./activityTypes";
import { useDesignId } from "./useDesignId";
import { CallPair } from "../../components/agents/FleetCards";
import { AgentTabs, RecentFailures, ToolEffectFilter, ToolHealthList, ToolPolicyChips, ToolPolicyLegend, hasPolicy, type ToolPolicyInfo } from "../../components/agents/DetailParts";

/** A tool's name for the tools list ("Delegar en Natalia" rather than the in-progress label). */
const toolName = toolDisplayName;

const RepoGitPanel = lazy(() => import("../../components/agents/RepoGitPanel"));

type Tab = DetailTab;

const CHANNEL_LABEL: Record<string, string> = { web: "Web", telegram: "Telegram", programada: "Programada" };
const DEFAULT_THINKING = ["auto", "none", "low", "medium", "high", "xhigh"];
const LANGFUSE_FALLBACK = "https://cloud.langfuse.com/project/cmxjizs1301gkad0j8nsdp1p9/traces";

interface AgentDetailProps {
  agentId: string;
  meta?: FleetAgent;
  jobs?: AgentJobs;
  working: boolean;
  /** Dentro del panel de la flota (Visión, escritorio): sin «La flota» ni scroll propio. */
  embedded?: boolean;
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
  <Card className={`ag-card p-4 sm:p-5 space-y-3 ${className}`}>
    <h2>
      <SectionLabel icon={icon} right={right}>
        {title}
      </SectionLabel>
    </h2>
    {children}
  </Card>
);

const Kpi: React.FC<{ label: string; value: string; hint?: string; tone?: "error" }> = ({ label, value, hint, tone }) => (
  <div className="ag-kpi rounded-xl bg-fg/[0.04] px-3 py-2.5 min-w-0">
    <p className="ag-kpi__l text-[11px] text-fg-2">{label}</p>
    <p className={`ag-kpi__v text-lg font-mono-tabular ${tone === "error" ? "text-ink-rose" : "text-fg"}`}>{value}</p>
    {hint && <p className="ag-kpi__h text-[11px] text-fg-3 truncate">{hint}</p>}
  </div>
);

const StatusBadge: React.FC<{ status: string; isError?: boolean }> = ({ status, isError }) => {
  const themed = useDesignId() !== "teatro";
  const err = isError ?? ["error", "failed", "timeout", "cancelled", "interrupted"].includes(status);
  // En Visión/Juguete, una llamada que el registro no marca como error cuenta como correcta (p. ej. estado «closed»).
  const ok = ["ok", "done", "success", "completed"].includes(status) || (themed && isError === false);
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
    className="ag-langfuse inline-flex items-center gap-1 rounded-lg px-1.5 py-1 text-[11px] text-fg-2 hover:text-fg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70"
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
  embedded = false,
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
  const [toolFilter, setToolFilter] = useState<ToolFilter>("all");
  const [toolName, setToolName] = useState<string>("");
  const reducedMotion = useReducedMotion();
  const design = useDesignId();
  const themed = design !== "teatro";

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
    const intent = consumeDetailView(agentId);
    setTab(intent?.tab || "summary");
    setToolFilter(intent?.filter || "all");
    setToolName("");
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
  const errorsRecent = activity ? activity.recent_tool_calls.filter((c) => c.is_error).length : 0;
  const today = todayStats(activity);
  const showErrors = (name?: string) => {
    setToolName(name || "");
    setToolFilter("error");
    setTab("logs");
  };

  const doing = running[0] ? (running[0].current_tool ? humanToolLabel(running[0].current_tool) : running[0].task) : "";
  const lastAt = jobs?.last ? relTime(jobs.last.finished_at || jobs.last.started_at) : "";

  const Heading = embedded ? "h2" : "h1";
  const body = (
    <>
        <div className="flex items-center justify-between gap-2 ag-dbar">
          {embedded ? (
            <span className="ag-dbar__spacer" />
          ) : (
            <Button variant="ghost" icon={ArrowLeft} onClick={onBack} className="min-h-[44px] sm:min-h-[40px] -ml-2">
              La flota
            </Button>
          )}
          <div className="flex items-center gap-1">
            <PopoutButton id="agent" arg={agentId} />
            <IconButton label="Actualizar" onClick={() => load()} disabled={loading} className="ag-refresh">
              {loading ? <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" /> : <RefreshCw className="w-4 h-4" aria-hidden="true" />}
            </IconButton>
          </div>
        </div>

        <header className="ag-dhead flex flex-col sm:flex-row sm:items-center gap-4" data-mola={MOLA_KEY[role]}>
          <span className="relative inline-flex self-center sm:self-auto group">
            <span
              aria-hidden="true"
              className={`ag-dhead__halo absolute inset-[-12%] rounded-full ${working ? "opacity-100" : "opacity-40"} ${working && !reducedMotion ? "animate-pulse" : ""}`}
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
          <div className="min-w-0 text-center sm:text-left flex-1">
            <Heading className="font-display text-2xl sm:text-3xl font-semibold text-fg">{name}</Heading>
            <p className="text-sm text-fg-2">
              {profession}
              {themed && currentModel && (
                <>
                  <span aria-hidden="true"> · </span>
                  <span className="font-mono-tabular ag-modelchip" title={currentModelLabel}>{currentModel}</span>
                </>
              )}
            </p>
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
          {themed && activity && (
            <div className="ag-dhead__today" aria-label="Hoy">
              <CallPair stats={today} />
              <span className="ag-dhead__kv">
                <b className="font-mono-tabular">{fmtUsd(today.costUsd)}</b>
                <span>coste hoy</span>
              </span>
              <span className={`ag-dhead__kv ${today.errors ? "is-bad" : ""}`}>
                <b className="font-mono-tabular">{fmtNumber(today.errorPct, 1)} %</b>
                <span>de error</span>
              </span>
            </div>
          )}
        </header>

        {themed ? (
          <AgentTabs
            tabs={tabs.map((t) => (t.id === "logs" ? { ...t, badge: { count: errorsRecent, label: `${errorsRecent} ${errorsRecent === 1 ? "error reciente" : "errores recientes"}` } } : t))}
            value={tab}
            onChange={setTab}
            label={`Secciones de ${name}`}
            idBase={`ag-${agentId}`}
          />
        ) : (
          <div className="overflow-x-auto -mx-4 px-4 sm:mx-0 sm:px-0">
            <div className="w-max"><Segmented label={`Secciones de ${name}`} value={tab} options={tabs} onChange={setTab} /></div>
          </div>
        )}

        <div id={`ag-${agentId}-panel`} role={themed ? "tabpanel" : undefined} aria-labelledby={themed ? `ag-${agentId}-tab-${tab}` : undefined} className="space-y-4 ag-tabpanel">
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

              {themed && activity && activity.top_tools.length > 0 && (
                <Panel title="Herramientas: usos y fallos (14 días)" icon={Wrench}>
                  <ToolHealthList tools={activity.top_tools} color={color} onShowErrors={(n) => showErrors(n)} />
                </Panel>
              )}

              {themed && activity && (
                <Panel title="Últimos fallos" icon={AlertTriangle}>
                  <RecentFailures calls={activity.recent_tool_calls} onOpenLog={() => showErrors()} />
                </Panel>
              )}

              {!themed && activity && activity.top_tools.length > 0 && (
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

        {tab === "logs" && activity && (
          <ToolLogs activity={activity} filter={toolFilter} onFilter={setToolFilter} themed={themed} toolName={toolName} onToolName={setToolName} />
        )}

        {tab === "metrics" && activity && (
          <AgentMetrics activity={activity} traces={detail?.recent_traces} themed={themed} color={color} onShowErrors={showErrors} />
        )}

        {tab === "setup" && detail && <AgentSetup detail={detail} onSaved={() => load(true)} activity={activity} themed={themed} onShowErrors={showErrors} />}

        {tab === "code" && agentId === "engineer" && (
          <Panel title="Repositorio" icon={GitBranch}>
            <Suspense fallback={<Loader2 className="w-5 h-5 animate-spin text-fg-2" aria-hidden="true" />}>
              <RepoGitPanel />
            </Suspense>
          </Panel>
        )}
        </div>
    </>
  );

  if (embedded) return <div className="ag-detail is-embedded space-y-4" data-design-detail>{body}</div>;
  return (
    <div className="relative z-10 flex-1 min-h-0 overflow-y-auto ag-detail">
      <div className="max-w-6xl mx-auto px-4 sm:px-8 py-4 sm:py-6 space-y-4 ag-detail__inner">{body}</div>
    </div>
  );
};

/** Extra instructions (personality), voice and tools: the agent's set-up. */
const AgentSetup: React.FC<{
  detail: AgentDetailResponse;
  onSaved: () => void;
  activity: AgentActivity | null;
  themed: boolean;
  onShowErrors: (tool?: string) => void;
}> = ({ detail, onSaved, activity, themed, onShowErrors }) => {
  const usage = useMemo(() => new Map((activity?.top_tools || []).map((t) => [t.name, t])), [activity]);
  const [draft, setDraft] = useState(detail.custom_instructions || "");
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState("");
  const [effectFilter, setEffectFilter] = useState("all");
  const original = detail.custom_instructions || "";
  const anyPolicy = detail.tools.some((t) => hasPolicy(t));
  const shownTools = effectFilter === "all" ? detail.tools : detail.tools.filter((t) => t.effect === effectFilter);

  useEffect(() => {
    setDraft(detail.custom_instructions || "");
  }, [detail.id, detail.custom_instructions]);
  useEffect(() => setEffectFilter("all"), [detail.id]);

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
            <>
            {anyPolicy && (
              <div className="ag-toolctl">
                <ToolEffectFilter tools={detail.tools} value={effectFilter} onChange={setEffectFilter} />
                <ToolPolicyLegend />
              </div>
            )}
            {shownTools.length === 0 && <p className="text-sm text-fg-2">Ninguna herramienta con este efecto.</p>}
            <ul className="space-y-1.5" aria-live="polite">
              {shownTools.map((t) => {
                const u = usage.get(t.name);
                const policy: ToolPolicyInfo = t;
                return (
                  <li key={t.name} className={`rounded-xl bg-fg/[0.03] px-2.5 py-1.5 min-w-0 ag-toolrow ${u?.errors ? "has-errors" : ""}`} title={t.description}>
                    <span className="block text-[12.5px] text-fg truncate first-letter:uppercase">{/^usando una herramienta$/i.test(toolName(t.name)) ? t.name.replace(/_/g, " ") : toolName(t.name)}</span>
                    <span className="block text-[11px] text-fg-3 truncate">{t.description || t.name}</span>
                    {themed && u && (
                      <span className="ag-toolrow__use font-mono-tabular">
                        {plural(u.count, "uso", "usos")}
                        {u.errors > 0 ? (
                          <button type="button" className="is-bad" onClick={() => onShowErrors(t.name)} aria-label={`${plural(u.errors, "fallo", "fallos")} de ${toolName(t.name)}. Ver en el registro`}>
                            {plural(u.errors, "fallo", "fallos")}
                          </button>
                        ) : (
                          <span className="is-ok">sin fallos</span>
                        )}
                      </span>
                    )}
                    {hasPolicy(policy) && <ToolPolicyChips policy={policy} />}
                  </li>
                );
              })}
            </ul>
            </>
          )}
        </Panel>
      </div>
    </div>
  );
};

const ToolLogs: React.FC<{
  activity: AgentActivity;
  filter: ToolFilter;
  onFilter: (f: ToolFilter) => void;
  themed: boolean;
  toolName: string;
  onToolName: (n: string) => void;
}> = ({ activity, filter, onFilter, themed, toolName: toolQuery, onToolName }) => {
  const calls = activity.recent_tool_calls
    .filter((c) => (filter === "all" ? true : filter === "error" ? c.is_error : !c.is_error))
    .filter((c) => !toolQuery || c.tool_name === toolQuery);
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
              { id: "ok", label: "Correctas", count: themed ? activity.recent_tool_calls.length - errorCount : undefined },
              { id: "error", label: "Errores", count: errorCount },
            ]}
          />
        </div>
        {themed && (
          <p className="ag-logsub" aria-live="polite">
            {toolQuery ? (
              <>
                Solo <b>{humanToolLabel(toolQuery)}</b>{" "}
                <button type="button" className="ag-linkbtn pressable" onClick={() => onToolName("")}>
                  Quitar este filtro
                </button>
              </>
            ) : filter === "error" ? (
              calls.length ? "Pulsa una llamada para ver qué falló y con qué argumentos." : "Sin errores entre las últimas llamadas. Aquí no se queja nadie."
            ) : (
              `Mostrando las últimas ${activity.recent_tool_calls.length} llamadas.`
            )}
          </p>
        )}
        {calls.length === 0 ? (
          <EmptyState title="Nada por aquí con ese filtro" />
        ) : (
          <ul className="space-y-1.5">
            {calls.map((c) => (
              <li key={c.id}>
                <details
                  key={`${c.id}-${filter}`}
                  open={themed && filter === "error" && c.is_error ? true : undefined}
                  className={`ag-call group rounded-xl border px-3 py-2 ${c.is_error ? "is-err" : ""} ${
                    c.is_error ? "border-rose-400/25 bg-rose-500/[0.06]" : "border-fg/[0.06] bg-fg/[0.02]"
                  }`}
                >
                  <summary className="flex cursor-pointer list-none items-center justify-between gap-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70 rounded-lg min-h-[40px]">
                    <span className="min-w-0">
                      <span className="block text-sm text-fg truncate first-letter:uppercase">{humanToolLabel(c.tool_name)}</span>
                      <span className="block text-[11px] text-fg-3 truncate">
                        {absTime(c.created_at)} · {CHANNEL_LABEL[c.channel] || c.channel} · <span className="font-mono-tabular">{c.tool_name}</span>
                      </span>
                      {themed && c.is_error && <span className="ag-call__why">{failureReason(c)}</span>}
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

const AgentMetrics: React.FC<{
  activity: AgentActivity;
  traces?: TurnTrace[];
  themed: boolean;
  color: string;
  onShowErrors: (tool?: string) => void;
}> = ({ activity, traces, themed, color, onShowErrors }) => {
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
      {themed && <MetricsKpis activity={activity} />}
      {themed && (
        <Panel title={`Herramientas usadas y fallidas · ${activity.days} días`} icon={Wrench} className="md:col-span-2">
          {activity.top_tools.length === 0 ? (
            <EmptyState title="Aún no ha usado herramientas" />
          ) : (
            <ToolHealthList tools={activity.top_tools} color={color} onShowErrors={(n) => onShowErrors(n)} />
          )}
        </Panel>
      )}
      {themed && (
        <Panel title="Últimos fallos" icon={AlertTriangle} className="md:col-span-2">
          <RecentFailures calls={activity.recent_tool_calls} onOpenLog={() => onShowErrors()} />
        </Panel>
      )}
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
          <div className="ag-trace"><TraceWaterfall traces={traces} highlightAgent={activity.agent_id} /></div>
        </Panel>
      )}
    </div>
  );
};

/** Cifras de hoy y de la semana, de un vistazo (Visión y Juguete). */
const MetricsKpis: React.FC<{ activity: AgentActivity }> = ({ activity }) => {
  const t = todayStats(activity);
  const w = activity.stats_7d;
  return (
    <div className="md:col-span-2 ag-kpis">
      <Kpi label="Llamadas hoy" value={fmtNumber(t.calls)} hint={`${t.ok} correctas · ${t.errors} con error`} />
      <Kpi label="Tasa de error hoy" value={`${fmtNumber(t.errorPct, 1)} %`} tone={t.errors > 0 ? "error" : undefined} hint={`7 días: ${fmtNumber(w.error_rate_pct, 1)} %`} />
      <Kpi label="Turnos hoy" value={fmtNumber(t.turns)} hint={`7 días: ${fmtNumber(w.turns)}`} />
      <Kpi label="Tokens hoy" value={fmtTokens(t.tokensIn + t.tokensOut)} hint={`${fmtTokens(t.tokensIn)} de entrada`} />
      <Kpi label="Coste hoy" value={fmtUsd(t.costUsd)} hint={`7 días: ${fmtUsd(w.cost_usd)}`} />
      <Kpi label="Latencia media" value={fmtMs(w.latency_avg_ms)} hint="últimos 7 días" />
    </div>
  );
};

export default AgentDetail;
