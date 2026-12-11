import React, { useEffect, useState } from "react";
import {
  Activity,
  ArrowUpRight,
  Check,
  CheckCircle2,
  Cpu,
  ExternalLink,
  GitBranch,
  GitCommit,
  GitPullRequest,
  Loader2,
  Mic,
  RefreshCw,
  Send,
  ShieldAlert,
  Sparkles,
  Square,
  X,
  XCircle,
} from "lucide-react";
import type {
  AgentDetailResponse,
  AgentId,
  LiveAgentJob,
  RepoGitPanelResponse,
  RuntimeSettingsResponse,
} from "../types";
import { OrganicFaceSvg, ROLE_PROFILES } from "./IanFace";
import { TraceWaterfall } from "./TraceWaterfall";
import { ModalShell, useReducedMotion } from "./uiMotion";

interface AgentInspectorModalProps {
  open: boolean;
  loading: boolean;
  agent: AgentDetailResponse | null;
  runtimeSettings?: RuntimeSettingsResponse | null;
  onClose: () => void;
  onQuickAsk?: (prompt: string) => void;
  onSavePrompt?: (agentId: string, customInstructions: string) => Promise<void>;
  onUpdateControl?: (agentId: string, updates: { model?: string; thinkingLevel?: string }) => Promise<void>;
  onCancelJob?: (jobId: string) => Promise<void>;
  onResolveConfirmation?: (confirmationId: number, approve: boolean, allowOverlap?: boolean) => void;
}

const PERSONALITY_PROMPTS: Record<
  Exclude<AgentId, "stt">,
  { bio: string; prompts: string[] }
> = {
  orchestrator: {
    bio: "Estoy al frente de la escena: entiendo lo que necesitas, coordino al equipo en paralelo y te doy una respuesta clara sin rodeos.",
    prompts: [
      "¿Cómo llevo hoy la agenda y las notas?",
      "Hazme un resumen rápido de cómo va mi mes",
      "¿Qué sabes ya sobre mis preferencias?",
    ],
  },
  calendar: {
    bio: "Cuido tu tiempo y tus calendarios. Detecto solapamientos antes de agendar y puedo trabajar en paralelo sin bloquear el chat.",
    prompts: [
      "¿Qué tengo hoy en el calendario?",
      "Busca huecos libres esta semana",
      "Organízame el día de mañana",
    ],
  },
  librarian: {
    bio: "Guardo tu memoria escrita en Obsidian ordenada, sin notas duplicadas y respaldada automáticamente con Git.",
    prompts: [
      "Resume mis notas más recientes",
      "¿Qué proyectos tengo activos en Notas?",
      "Anota una idea rápida en mi inbox",
    ],
  },
  finance: {
    bio: "Analizo tus movimientos de Google Sheets separando gasto real de inversión, siempre en modo lectura y comparado con tu media.",
    prompts: [
      "¿Cuánto llevo gastado este mes?",
      "Compara mis categorías con la media histórica",
      "¿Cómo va mi ritmo de ahorro?",
    ],
  },
  engineer: {
    bio: "Conozco la arquitectura del proyecto, los modelos Gemini de cada compañero, ramas Git y diffs del repositorio.",
    prompts: [
      "¿Qué últimos cambios se hicieron en la app?",
      "Explícame cómo funciona el equipo por dentro",
      "¿Qué modelos usa cada especialista?",
    ],
  },
  graphics: {
    bio: "Analizo tus datos con pandas y scikit-learn: patrones, correlaciones, PCA, segmentos, tendencias y anomalías, con gráficas claras y sin código en el chat. Súbeme un CSV o Excel y lo exploro.",
    prompts: [
      "¿Qué se correlaciona con mis gastos este año?",
      "Analiza la tendencia y las anomalías de mis pasos diarios",
      "Hazme un PCA y agrupa este CSV en segmentos",
    ],
  },
  memory: {
    bio: "Escucho tus preferencias y correcciones en segundo plano para que todo el equipo se adapte a ti sin añadir latencia.",
    prompts: [
      "¿Qué preferencias mías recuerdas?",
      "Lista mis reglas activas actuales",
      "Recuerda que prefiero respuestas directas",
    ],
  },
  music: {
    bio: "Busco canciones, reviso qué suena ahora mismo, consulto tus top tracks y monto playlists a medida en Spotify.",
    prompts: [
      "¿Qué está sonando en Spotify?",
      "Créame una playlist para entrenar Hyrox",
      "¿Cuáles son mis canciones más escuchadas?",
    ],
  },
  trainer: {
    bio: "Llevo tus rutinas y marcas de gimnasio en Obsidian junto a tus entrenamientos de Strava y la previsión exterior.",
    prompts: [
      "Resume mis entrenos de esta semana",
      "Guárdame mi rutina de fuerza en Gimnasio",
      "¿Hace buen tiempo hoy para salir a correr?",
    ],
  },
  teacher: {
    bio: "Te enseño idiomas en español (francés, inglés, italiano, alemán, japonés, chino): conversación, correcciones, conjugaciones, audio con voz nativa y flashcards con repetición espaciada que repasas en la web o en Telegram.",
    prompts: [
      "Hazme 15 flashcards de vocabulario de viaje en francés",
      "Practiquemos una conversación en una cafetería de París",
      "¿Cómo se conjuga « aller » en pasado compuesto?",
      "¿Cómo se dice «buenos días» en japonés? Pónmelo en audio",
    ],
  },
  browser: {
    bio: "Navego webs reales por ti: busco y comparo vuelos, hoteles y productos, relleno formularios y me paro justo antes de pagar.",
    prompts: [
      "Busca vuelos Madrid–París del 14 al 17 de marzo por menos de 150 €",
      "Hotel en Lisboa cerca del centro para 2 noches, nota > 8,5",
      "Compara precios de unos AirPods Pro en Amazon y PcComponentes",
    ],
  },
};

const THINKING_PILLS = [
  { id: "auto", label: "Auto" },
  { id: "none", label: "Off" },
  { id: "low", label: "Low" },
  { id: "medium", label: "Med" },
  { id: "high", label: "High" },
  { id: "xhigh", label: "XHigh" },
];

const JobCard: React.FC<{
  job: LiveAgentJob;
  accent: string;
  onCancel?: (jobId: string) => Promise<void>;
}> = ({ job, accent, onCancel }) => {
  const isRunning = job.status === "running";
  const isError = job.status === "error" || job.status === "cancelled";

  return (
    <div
      className={`rounded-2xl border p-3.5 space-y-2 ${
        isRunning
          ? "bg-amber-500/[0.06] border-amber-400/35"
          : isError
            ? "bg-rose-500/[0.05] border-rose-400/25"
            : "bg-white/[0.03] border-white/10"
      }`}
    >
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="flex items-center gap-2 flex-wrap">
            {isRunning ? (
              <Loader2 className="w-3.5 h-3.5 animate-spin shrink-0" style={{ color: accent }} />
            ) : isError ? (
              <XCircle className="w-3.5 h-3.5 text-rose-400 shrink-0" />
            ) : (
              <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400 shrink-0" />
            )}
            <span className="text-xs font-medium text-slate-100">
              {job.is_subagent
                ? `Subagente · ${job.role_name || "Temporal"}`
                : job.mode === "background"
                  ? "Segundo plano"
                  : "En escena"}
            </span>
            <span className="px-1.5 py-0.5 rounded-full text-[9.5px] font-mono bg-white/[0.05] border border-white/10 text-slate-400">
              {(job.elapsed_ms / 1000).toFixed(1)}s
            </span>
          </div>
          <p className="text-xs text-slate-300 mt-1 line-clamp-2">{job.task}</p>
        </div>

        {isRunning && onCancel && (
          <button
            type="button"
            onClick={() => onCancel(job.job_id)}
            className="pressable px-2.5 py-1 rounded-lg bg-rose-500/20 hover:bg-rose-500/30 border border-rose-400/40 text-rose-200 text-[11px] inline-flex items-center gap-1 shrink-0"
          >
            <Square className="w-2.5 h-2.5 fill-current" /> Detener
          </button>
        )}
      </div>

      {isRunning && job.current_tool && (
        <div className="flex items-center gap-1.5 text-[11px] font-mono text-amber-200">
          <span>Ejecutando ahora:</span>
          <span className="px-2 py-0.5 rounded bg-amber-500/15 border border-amber-400/30">
            {job.current_tool}
          </span>
        </div>
      )}

      {job.steps && job.steps.length > 0 && (
        <div className="pt-1 border-t border-white/8 space-y-1 max-h-28 overflow-y-auto">
          {job.steps.slice(-6).map((st, idx) => (
            <div key={`${st.at}-${idx}`} className="flex items-center justify-between gap-2 text-[11px] text-slate-400">
              <span className="font-mono truncate">
                {st.kind === "tool_call" ? "→ " : "✓ "}
                {st.tool || st.kind}
              </span>
              <span className="font-mono text-[10px] shrink-0">
                {(st.elapsed_ms / 1000).toFixed(1)}s
              </span>
            </div>
          ))}
        </div>
      )}

      {!isRunning && job.reply_preview && (
        <p className="text-[11.5px] text-slate-300 bg-black/20 rounded-xl px-2.5 py-1.5 line-clamp-3">
          {job.reply_preview}
        </p>
      )}
      {job.error && <p className="text-[11px] text-rose-300 font-mono">{job.error}</p>}
    </div>
  );
};

export const AgentInspectorModal: React.FC<AgentInspectorModalProps> = ({
  open,
  loading,
  agent,
  runtimeSettings,
  onClose,
  onQuickAsk,
  onSavePrompt,
  onUpdateControl,
  onCancelJob,
  onResolveConfirmation,
}) => {
  const [tab, setTab] = useState<"live" | "ask" | "tech" | "git">("live");
  const [customDraft, setCustomDraft] = useState("");
  const [directOrder, setDirectOrder] = useState("");
  const [savingPrompt, setSavingPrompt] = useState(false);
  const [savingControl, setSavingControl] = useState(false);
  const [savedPromptOk, setSavedPromptOk] = useState(false);
  const [repoGit, setRepoGit] = useState<RepoGitPanelResponse | null>(null);
  const [loadingGit, setLoadingGit] = useState(false);
  const reducedMotion = useReducedMotion();

  useEffect(() => {
    if (open) {
      setTab("live");
      setSavedPromptOk(false);
      setDirectOrder("");
    }
    setCustomDraft(agent?.custom_instructions || "");
  }, [open, agent?.id, agent?.custom_instructions]);

  const loadRepoGit = async (path?: string, commit?: string) => {
    setLoadingGit(true);
    try {
      const params = new URLSearchParams();
      if (path) params.set("path", path);
      if (commit) params.set("commit", commit);
      const q = params.toString();
      const res = await fetch(`/api/repo/git${q ? `?${q}` : ""}`);
      if (res.ok) {
        setRepoGit((await res.json()) as RepoGitPanelResponse);
      }
    } catch {
      // ignore transient network errors
    } finally {
      setLoadingGit(false);
    }
  };

  useEffect(() => {
    if (open && agent?.id === "engineer" && tab === "git") {
      void loadRepoGit();
    }
  }, [open, agent?.id, tab]);

  const handleSaveCustomPrompt = async () => {
    if (!agent || !onSavePrompt || savingPrompt) return;
    setSavingPrompt(true);
    try {
      await onSavePrompt(agent.id, customDraft);
      setSavedPromptOk(true);
      window.setTimeout(() => setSavedPromptOk(false), 2000);
    } finally {
      setSavingPrompt(false);
    }
  };

  const roleKey = (
    agent?.id && agent.id in ROLE_PROFILES ? agent.id : "orchestrator"
  ) as Exclude<AgentId, "stt">;
  const profile = ROLE_PROFILES[roleKey];
  const accent = agent?.color || profile.color;
  const persona = PERSONALITY_PROMPTS[roleKey];

  const runningJobs = agent?.running_jobs || [];
  const liveJobs = agent?.live_jobs || [];
  const hasRunning = runningJobs.length > 0;
  const currentThinking = agent?.thinking_level || runtimeSettings?.agent_thinking_levels?.[roleKey] || "auto";
  const currentModel = agent?.model || runtimeSettings?.agent_models?.[roleKey] || "";

  const handlePromptClick = (prompt: string) => {
    onClose();
    if (onQuickAsk) onQuickAsk(prompt);
  };

  const handleSendDirectOrder = (e: React.FormEvent) => {
    e.preventDefault();
    const q = directOrder.trim();
    if (!q || !onQuickAsk) return;
    const prefix = roleKey === "orchestrator" ? q : `Pide a ${agent?.name || profile.name}: ${q}`;
    setDirectOrder("");
    onClose();
    onQuickAsk(prefix);
  };

  return (
    <ModalShell
      open={open}
      onClose={onClose}
      labelledBy="inspector-agent-title"
      backdropClassName="bg-black/65 backdrop-blur-sm"
      panelClassName="glass-dropdown w-full max-w-xl max-h-[90vh] rounded-3xl overflow-hidden flex flex-col shadow-2xl border border-white/10"
    >
      {/* Header Spotlight */}
      <div
        className="relative px-6 pt-5 pb-4 text-center border-b border-white/10 shrink-0"
        style={{
          background: `radial-gradient(75% 110% at 50% 10%, ${accent}24 0%, transparent 72%)`,
        }}
      >
        <button
          type="button"
          onClick={onClose}
          aria-label="Cerrar inspector de agente"
          className="pressable absolute top-4 right-4 p-2 rounded-xl text-slate-400 hover:text-white hover:bg-white/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75"
        >
          <X className="w-4 h-4" aria-hidden="true" />
        </button>

        <div className="flex flex-col items-center">
          <div
            className="w-20 h-20 rounded-full flex items-center justify-center agent-orb-surface mb-2.5"
            style={
              {
                border: `1.5px solid ${accent}`,
                boxShadow: hasRunning
                  ? `0 10px 36px ${accent}52, inset 0 0 24px ${accent}28`
                  : `0 8px 26px ${accent}34, inset 0 0 20px ${accent}1a`,
                "--agent-color": accent,
              } as React.CSSProperties
            }
          >
            <OrganicFaceSvg
              role={roleKey}
              state={hasRunning ? "thinking" : "idle"}
              sizeClass="w-16 h-11"
              paused={!open}
              reducedMotion={reducedMotion}
            />
          </div>

          <div className="flex items-center gap-2">
            <h2 id="inspector-agent-title" className="font-display text-xl font-medium tracking-tight text-slate-100">
              {agent?.name || profile.name}
            </h2>
            {hasRunning ? (
              <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] bg-amber-500/20 border border-amber-400/40 text-amber-200">
                <Loader2 className="w-2.5 h-2.5 animate-spin" /> En ejecución
              </span>
            ) : (
              <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] bg-emerald-500/15 border border-emerald-400/25 text-emerald-200">
                En escena
              </span>
            )}
          </div>
          <p className="text-[11px] uppercase tracking-[0.16em] font-medium mt-0.5" style={{ color: accent }}>
            {agent?.profession || profile.profession}
          </p>

          {/* View tabs */}
          <div className="mt-3 glass-pill p-0.5 rounded-xl inline-flex gap-0.5 text-xs" role="tablist">
            <button
              type="button"
              role="tab"
              aria-selected={tab === "live"}
              onClick={() => setTab("live")}
              className={`pressable px-3 py-1 rounded-lg flex items-center gap-1.5 ${
                tab === "live" ? "bg-white/12 text-white font-medium" : "text-slate-400 hover:text-white"
              }`}
            >
              <Activity className="w-3.5 h-3.5" style={{ color: tab === "live" ? accent : undefined }} />
              En vivo {hasRunning ? `(${runningJobs.length})` : ""}
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={tab === "ask"}
              onClick={() => setTab("ask")}
              className={`pressable px-3 py-1 rounded-lg flex items-center gap-1.5 ${
                tab === "ask" ? "bg-white/12 text-white font-medium" : "text-slate-400 hover:text-white"
              }`}
            >
              <Sparkles className="w-3.5 h-3.5" /> Pedir &amp; Perfil
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={tab === "tech"}
              onClick={() => setTab("tech")}
              className={`pressable px-3 py-1 rounded-lg flex items-center gap-1.5 ${
                tab === "tech" ? "bg-white/12 text-white font-medium" : "text-slate-400 hover:text-white"
              }`}
            >
              <Cpu className="w-3.5 h-3.5" /> Prompt &amp; Tools
            </button>
            {roleKey === "engineer" && (
              <button
                type="button"
                role="tab"
                aria-selected={tab === "git"}
                onClick={() => setTab("git")}
                className={`pressable px-3 py-1 rounded-lg flex items-center gap-1.5 ${
                  tab === "git" ? "bg-white/12 text-white font-medium" : "text-slate-400 hover:text-white"
                }`}
              >
                <GitBranch className="w-3.5 h-3.5" /> Código &amp; Git
              </button>
            )}
          </div>
        </div>
      </div>

      {/* Body */}
      <div className="flex-1 overflow-y-auto px-6 py-4 space-y-4">
        {loading && !agent ? (
          <div className="py-8 text-center text-xs text-slate-400">Cargando estado en vivo de {profile.name}…</div>
        ) : tab === "live" ? (
          <>
            {/* Pending confirmation if agent is waiting for user decision */}
            {agent?.pending_confirmation && onResolveConfirmation && (
              <div className="rounded-2xl border border-amber-400/45 bg-amber-500/10 p-3.5 space-y-2.5">
                <div className="flex items-start gap-2 text-xs text-amber-100">
                  <ShieldAlert className="w-4 h-4 text-amber-300 shrink-0 mt-0.5" />
                  <div>
                    <p className="font-medium">Necesita tu confirmación para continuar</p>
                    <p className="text-amber-200/90 mt-0.5">{agent.pending_confirmation.summary_text}</p>
                  </div>
                </div>
                <div className="flex gap-2 justify-end">
                  <button
                    type="button"
                    onClick={() => onResolveConfirmation(agent.pending_confirmation!.confirmation_id, false, false)}
                    className="pressable px-3 py-1 rounded-lg bg-white/5 border border-white/15 text-xs text-slate-300"
                  >
                    Cancelar
                  </button>
                  <button
                    type="button"
                    onClick={() =>
                      onResolveConfirmation(
                        agent.pending_confirmation!.confirmation_id,
                        true,
                        agent.pending_confirmation!.action_type === "force_overlap",
                      )
                    }
                    className="pressable px-3 py-1 rounded-lg bg-emerald-500/25 border border-emerald-400/40 text-xs text-emerald-100"
                  >
                    Confirmar ahora
                  </button>
                </div>
              </div>
            )}

            {/* Quick Live Control: Gemini Model + Thinking Level */}
            {onUpdateControl && agent && (
              <div className="rounded-2xl border border-white/10 bg-white/[0.025] p-3.5 space-y-3">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[11px] uppercase tracking-[0.14em] text-slate-400">
                    Control en vivo
                  </span>
                  {savingControl && <span className="text-[10.5px] text-amber-300">Aplicando…</span>}
                </div>

                {runtimeSettings?.available_models && (
                  <select
                    aria-label={`Modelo de ${agent.name}`}
                    value={currentModel}
                    disabled={savingControl}
                    onChange={async (e) => {
                      setSavingControl(true);
                      try {
                        await onUpdateControl(agent.id, { model: e.target.value });
                      } finally {
                        setSavingControl(false);
                      }
                    }}
                    className="w-full rounded-xl bg-[#18161e] border border-white/12 px-3 py-2 text-xs text-slate-100 focus:outline-none focus:ring-2 focus:ring-amber-400/60"
                  >
                    {runtimeSettings.available_models.map((m) => (
                      <option key={m.id} value={m.id}>
                        {m.label}
                      </option>
                    ))}
                  </select>
                )}

                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="text-[10.5px] text-slate-400 mr-1">Thinking:</span>
                  {THINKING_PILLS.map((lvl) => {
                    const active = currentThinking === lvl.id;
                    return (
                      <button
                        key={lvl.id}
                        type="button"
                        disabled={savingControl}
                        onClick={async () => {
                          setSavingControl(true);
                          try {
                            await onUpdateControl(agent.id, { thinkingLevel: lvl.id });
                          } finally {
                            setSavingControl(false);
                          }
                        }}
                        className={`pressable px-2.5 py-1 rounded-lg text-[10.5px] font-mono border transition-colors ${
                          active
                            ? "bg-amber-500/25 border-amber-400/50 text-amber-100 font-semibold"
                            : "bg-white/[0.03] border-white/10 text-slate-400 hover:text-slate-200"
                        }`}
                      >
                        {lvl.label}
                      </button>
                    );
                  })}
                </div>
              </div>
            )}

            {/* Direct Quick Order */}
            {onQuickAsk && (
              <form onSubmit={handleSendDirectOrder} className="flex items-center gap-2">
                <input
                  type="text"
                  value={directOrder}
                  onChange={(e) => setDirectOrder(e.target.value)}
                  placeholder={`Dar una orden directa a ${agent?.name || profile.name}…`}
                  className="flex-1 rounded-xl bg-white/[0.04] border border-white/10 px-3 py-2 text-xs text-slate-100 placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-amber-400/60"
                />
                <button
                  type="submit"
                  disabled={!directOrder.trim()}
                  className="pressable px-3 py-2 rounded-xl bg-amber-500/20 hover:bg-amber-500/30 border border-amber-400/35 text-amber-100 text-xs disabled:opacity-40 inline-flex items-center gap-1"
                >
                  <Send className="w-3.5 h-3.5" />
                </button>
              </form>
            )}

            {/* Live Jobs (Running + Recent Session Tasks) */}
            <div className="space-y-2.5">
              <p className="text-[11px] uppercase tracking-[0.14em] text-slate-400">
                Actividad en vivo y tareas recientes
              </p>
              {liveJobs.length > 0 ? (
                liveJobs.map((job) => (
                  <JobCard key={job.job_id} job={job} accent={accent} onCancel={onCancelJob} />
                ))
              ) : agent && agent.metrics.recent_runs.length > 0 ? (
                <div className="space-y-2">
                  {agent.metrics.recent_runs.slice(0, 4).map((run, idx) => (
                    <div
                      key={`${run.created_at}-${idx}`}
                      className="rounded-2xl border border-white/8 bg-white/[0.02] p-3 text-xs space-y-1"
                    >
                      <div className="flex items-center justify-between gap-2 text-[10.5px] text-slate-400 font-mono">
                        <span>{run.model_name}</span>
                        <span>
                          {run.input_tokens} in / {run.output_tokens} out
                        </span>
                      </div>
                      <p className="text-slate-200 line-clamp-3 leading-relaxed">{run.summary}</p>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="text-xs text-slate-400 py-3">
                  Sin ejecuciones registradas todavía en esta sesión.
                </p>
              )}
            </div>

            {agent && agent.recent_traces && agent.recent_traces.length > 0 && (
              <div className="space-y-2">
                <p className="text-[11px] uppercase tracking-[0.14em] text-slate-400">
                  Waterfall de Latencia (últimos turnos)
                </p>
                <TraceWaterfall traces={agent.recent_traces} highlightAgent={agent.id} />
              </div>
            )}

            {agent && agent.metrics.recent_tools.length > 0 && (
              <div className="space-y-1.5">
                <p className="text-[11px] uppercase tracking-[0.14em] text-slate-400">
                  Últimas herramientas ejecutadas
                </p>
                <div className="divide-y divide-white/8 border-y border-white/8">
                  {agent.metrics.recent_tools.slice(0, 5).map((t, i) => (
                    <div key={`${t.tool_name}-${i}`} className="py-2 flex items-center justify-between gap-3 text-xs">
                      <span className="font-mono text-slate-200 truncate">{t.tool_name}</span>
                      <span
                        className={`px-2 py-0.5 rounded-full text-[10px] font-mono shrink-0 ${
                          t.status === "error"
                            ? "bg-rose-500/15 text-rose-300"
                            : "bg-emerald-500/15 text-emerald-300"
                        }`}
                      >
                        {t.status}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </>
        ) : tab === "ask" ? (
          <>
            <p className="text-xs text-slate-300 leading-relaxed">{persona.bio}</p>

            <div>
              <p className="text-[11px] uppercase tracking-[0.14em] text-slate-400 mb-2">
                Pídele algo rápido
              </p>
              <div className="space-y-2">
                {persona.prompts.map((prompt) => (
                  <button
                    key={prompt}
                    type="button"
                    onClick={() => handlePromptClick(prompt)}
                    className="pressable w-full text-left px-3.5 py-2.5 rounded-2xl bg-white/[0.03] hover:bg-white/[0.07] border border-white/10 flex items-center justify-between gap-3 group transition-colors"
                  >
                    <span className="text-xs text-slate-100 leading-snug">{prompt}</span>
                    <ArrowUpRight className="w-3.5 h-3.5 text-slate-400 group-hover:text-slate-100 shrink-0" />
                  </button>
                ))}
              </div>
            </div>

            {agent && agent.skills.length > 0 && (
              <div>
                <p className="text-[11px] uppercase tracking-[0.14em] text-slate-400 mb-2">Especialidades</p>
                <ul className="space-y-1.5 text-xs text-slate-300">
                  {agent.skills.map((skill) => (
                    <li key={skill} className="flex items-center gap-2.5">
                      <span aria-hidden="true" className="w-1.5 h-1.5 rounded-full shrink-0" style={{ backgroundColor: accent }} />
                      <span>{skill}</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {agent && agent.learned_preferences.length > 0 && (
              <div>
                <p className="text-[11px] uppercase tracking-[0.14em] text-slate-400 mb-2">
                  Lo que recuerda de ti
                </p>
                <div className="divide-y divide-white/8 border-y border-white/8">
                  {agent.learned_preferences.map((p) => (
                    <div key={p.id} className="py-2 text-xs text-slate-200 leading-relaxed">
                      {p.rule_text}
                    </div>
                  ))}
                </div>
              </div>
            )}
          </>
        ) : tab === "git" && roleKey === "engineer" ? (
          <div className="space-y-4 text-xs text-slate-300">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-indigo-500/15 border border-indigo-400/35 text-indigo-200 font-mono text-[11px]">
                  <GitBranch className="w-3 h-3" />
                  {repoGit?.current_branch || "main"}
                </span>
                {repoGit?.github_url && (
                  <a
                    href={repoGit.github_url}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-white/[0.04] border border-white/10 hover:border-white/25 text-slate-200 text-[11px]"
                  >
                    <ExternalLink className="w-3 h-3" /> {repoGit.github_repo || "GitHub"}
                  </a>
                )}
                {repoGit?.compare_url && (
                  <a
                    href={repoGit.compare_url}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-emerald-500/15 border border-emerald-400/35 text-emerald-200 text-[11px]"
                  >
                    <GitPullRequest className="w-3 h-3" /> Abrir PR
                  </a>
                )}
              </div>
              <button
                type="button"
                onClick={() => void loadRepoGit()}
                className="pressable inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-white/[0.04] border border-white/10 text-slate-300 hover:text-white text-[11px]"
              >
                <RefreshCw className={`w-3 h-3 ${loadingGit ? "animate-spin" : ""}`} />
                Actualizar
              </button>
            </div>

            {onQuickAsk && (
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  onClick={() => handlePromptClick("Pide a Valencia que muestre el diff visual de los últimos cambios en el chat")}
                  className="pressable px-3 py-1.5 rounded-xl bg-indigo-500/15 border border-indigo-400/30 text-indigo-200 text-[11px] hover:bg-indigo-500/25"
                >
                  Mostrar diff visual en chat
                </button>
                <button
                  type="button"
                  onClick={() => handlePromptClick("Pide a Valencia que revise el estado de tests, ramas y proponga o prepare PR si procede")}
                  className="pressable px-3 py-1.5 rounded-xl bg-white/[0.04] border border-white/10 text-slate-200 text-[11px] hover:bg-white/[0.08]"
                >
                  Auditar tests y GitHub
                </button>
              </div>
            )}

            {repoGit?.changed_files && repoGit.changed_files.length > 0 && (
              <div className="space-y-1.5">
                <p className="text-[10.5px] uppercase tracking-wider text-slate-400">
                  Cambios activos ({repoGit.changed_files.length})
                </p>
                <div className="space-y-1 max-h-32 overflow-y-auto">
                  {repoGit.changed_files.map((f) => (
                    <button
                      key={f.path}
                      type="button"
                      onClick={() => void loadRepoGit(f.path)}
                      className="pressable w-full text-left flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-xl bg-white/[0.03] hover:bg-white/[0.07] border border-white/8"
                    >
                      <span className="font-mono text-[11px] text-slate-200 truncate">
                        <span className="text-amber-300 mr-1.5">{f.status}</span>
                        {f.path}
                      </span>
                      <span className="font-mono text-[10px] shrink-0">
                        <span className="text-emerald-300">+{f.additions}</span>{" "}
                        <span className="text-rose-300">-{f.deletions}</span>
                      </span>
                    </button>
                  ))}
                </div>
              </div>
            )}

            {repoGit?.recent_commits && repoGit.recent_commits.length > 0 && (
              <div className="space-y-1.5">
                <p className="text-[10.5px] uppercase tracking-wider text-slate-400">
                  Últimos commits (pulsa para ver diff)
                </p>
                <div className="space-y-1 max-h-32 overflow-y-auto">
                  {repoGit.recent_commits.slice(0, 6).map((c) => (
                    <button
                      key={c.hash}
                      type="button"
                      onClick={() => void loadRepoGit(undefined, c.hash)}
                      className="pressable w-full text-left flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-xl bg-white/[0.02] hover:bg-white/[0.06] border border-white/8"
                    >
                      <span className="flex items-center gap-1.5 min-w-0">
                        <GitCommit className="w-3 h-3 text-indigo-300 shrink-0" />
                        <span className="font-mono text-[10.5px] text-amber-300 shrink-0">{c.hash}</span>
                        <span className="text-[11px] text-slate-200 truncate">{c.message}</span>
                      </span>
                      <span className="font-mono text-[10px] text-slate-400 shrink-0">{c.date}</span>
                    </button>
                  ))}
                </div>
              </div>
            )}

            {repoGit?.unified_diff && (
              <div className="space-y-1.5">
                <div className="flex items-center justify-between">
                  <p className="text-[10.5px] uppercase tracking-wider text-slate-400">
                    Diff ({repoGit.diff_target || "HEAD"})
                  </p>
                </div>
                <pre className="rounded-2xl border border-white/10 bg-black/30 p-3 max-h-56 overflow-auto font-mono text-[10.5px] leading-relaxed whitespace-pre-wrap break-words">
                  {repoGit.unified_diff.split("\n").slice(0, 120).map((ln, idx) => {
                    const cls = ln.startsWith("+") && !ln.startsWith("+++")
                      ? "text-emerald-300"
                      : ln.startsWith("-") && !ln.startsWith("---")
                        ? "text-rose-300"
                        : ln.startsWith("@@")
                          ? "text-amber-300"
                          : ln.startsWith("diff --git")
                            ? "text-indigo-300 font-semibold"
                            : "text-slate-300";
                    return (
                      <div key={idx} className={cls}>
                        {ln}
                      </div>
                    );
                  })}
                </pre>
              </div>
            )}
          </div>
        ) : (
          agent && (
            <div className="space-y-4 text-xs text-slate-300">
              <div className="flex flex-wrap items-center gap-2 text-[11px] text-slate-400">
                <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-white/[0.04] border border-white/10">
                  <Mic className="w-3 h-3" style={{ color: accent }} />
                  Voz {agent.voice.replace("es-ES-", "").replace("Neural", "")}
                </span>
                <span className="px-2.5 py-1 rounded-full bg-white/[0.04] border border-white/10 font-mono text-[10.5px]">
                  {agent.metrics.runs_count} turnos · ${agent.metrics.estimated_cost_usd.toFixed(4)}
                </span>
              </div>

              {onSavePrompt && (
                <div className="space-y-1.5">
                  <label htmlFor="agent-custom-prompt" className="text-[10.5px] uppercase tracking-wider text-slate-400 block">
                    Personalidad e instrucciones extra (en vivo)
                  </label>
                  <textarea
                    id="agent-custom-prompt"
                    rows={3}
                    value={customDraft}
                    onChange={(e) => setCustomDraft(e.target.value)}
                    placeholder="Ej.: Háblame más cercano, prioriza notas en 04_Recursos…"
                    className="w-full rounded-xl bg-white/[0.04] border border-white/10 p-2.5 text-xs text-slate-100 placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-amber-400/70"
                  />
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-[10px] text-slate-500">Se aplica al instante en el próximo turno.</span>
                    <button
                      type="button"
                      onClick={handleSaveCustomPrompt}
                      disabled={savingPrompt}
                      className="pressable px-3 py-1 rounded-lg bg-amber-500/20 hover:bg-amber-500/30 border border-amber-400/35 text-amber-100 text-[11px] inline-flex items-center gap-1"
                    >
                      {savedPromptOk ? (
                        <>
                          <Check className="w-3 h-3 text-emerald-300" /> Guardado
                        </>
                      ) : savingPrompt ? (
                        "Guardando…"
                      ) : (
                        "Guardar personalidad"
                      )}
                    </button>
                  </div>
                </div>
              )}

              {agent.tools.length > 0 && (
                <div className="space-y-1">
                  <p className="text-[10.5px] uppercase tracking-wider text-slate-400">
                    Herramientas ({agent.tools.length})
                  </p>
                  {agent.tools.map((t) => (
                    <div key={t.name} className="font-mono text-[10.5px] text-slate-300 truncate">
                      · {t.name}
                    </div>
                  ))}
                </div>
              )}
            </div>
          )
        )}
      </div>
    </ModalShell>
  );
};
