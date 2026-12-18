import React, { useRef } from "react";
import { ArrowRight, ArrowUpRight, CheckCircle2, Loader2, ShieldAlert, Square, X, XCircle } from "lucide-react";
import type { AgentDetailResponse, LiveAgentJob, RuntimeSettingsResponse } from "../types";
import { OrganicFaceSvg } from "./IanFace";
import { MarkdownContent } from "./MarkdownContent";
import { ModalShell, useReducedMotion } from "./uiMotion";
import { Button, IconButton, SectionLabel } from "./ui/kit";
import { useFocusDialogPanel } from "./agents/focusPanel";
import { MOLA_KEY } from "../pages/agents/AgentOrb";
import { useDesignId } from "../pages/agents/useDesignId";
import { toolDisplayName } from "../pages/agents/agentUtils";
import { failureReason } from "../pages/agents/activityTypes";
import { humanToolLabel } from "../utils/toolLabels";
import { fmtNumber, fmtRelative } from "../utils/format";
import { AGENT_PERSONA, AGENT_STATE_LABEL, agentColor, agentHref, agentProfile, agentRole } from "../utils/agents";

interface AgentInspectorModalProps {
  open: boolean;
  loading: boolean;
  agent: AgentDetailResponse | null;
  runtimeSettings?: RuntimeSettingsResponse | null;
  onClose: () => void;
  onQuickAsk?: (prompt: string) => void;
  /** Kept for compatibility: instructions are edited on the agent's full page now. */
  onSavePrompt?: (agentId: string, customInstructions: string) => Promise<void>;
  /** Kept for compatibility: model and reasoning live on the agent's full page now. */
  onUpdateControl?: (agentId: string, updates: { model?: string; thinkingLevel?: string }) => Promise<void>;
  onCancelJob?: (jobId: string) => Promise<void>;
  onResolveConfirmation?: (confirmationId: number, approve: boolean, allowOverlap?: boolean) => void;
}

const seconds = (ms: number) => `${fmtNumber(ms / 1000, 1)} s`;

/** One job, compact: what it is, what it's doing right now, and its result. */
const JobRow: React.FC<{ job: LiveAgentJob; accent: string; onCancel?: (jobId: string) => Promise<void> }> = ({ job, accent, onCancel }) => {
  const isRunning = job.status === "running";
  const isError = job.status === "error" || job.status === "cancelled";
  const kind = job.is_subagent ? `Subagente · ${job.role_name || "temporal"}` : job.mode === "background" ? "Segundo plano" : "En el chat";
  return (
    <li className={`ag-insp__job rounded-xl border p-3 space-y-1.5 ${isRunning ? "bg-accent/[0.06] border-accent/30" : isError ? "bg-rose-500/[0.05] border-rose-400/25" : "bg-fg/[0.03] border-line"}`}>
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="flex items-center gap-1.5 flex-wrap text-[11px] text-fg-2">
            {isRunning ? (
              <Loader2 className="w-3.5 h-3.5 animate-spin shrink-0" style={{ color: accent }} aria-hidden="true" />
            ) : isError ? (
              <XCircle className="w-3.5 h-3.5 text-ink-rose shrink-0" aria-hidden="true" />
            ) : (
              <CheckCircle2 className="w-3.5 h-3.5 text-ink-emerald shrink-0" aria-hidden="true" />
            )}
            <span>{kind}</span>
            <span aria-hidden="true">·</span>
            <span className="font-mono-tabular">{seconds(job.elapsed_ms)}</span>
            {!isRunning && job.finished_at && (
              <>
                <span aria-hidden="true">·</span>
                <span>{fmtRelative(job.finished_at)}</span>
              </>
            )}
          </div>
          <p className="text-[13px] text-fg mt-0.5 line-clamp-2">{job.task}</p>
        </div>
        {isRunning && onCancel && (
          <Button variant="danger" size="sm" icon={Square} onClick={() => onCancel(job.job_id)} disabled={job.cancel_requested}>
            {job.cancel_requested ? "Parando…" : "Parar"}
          </Button>
        )}
      </div>
      {isRunning && job.current_tool && (
        <p className="text-[12px] text-ink-amber first-letter:uppercase">Ahora: {humanToolLabel(job.current_tool)}</p>
      )}
      {!isRunning && job.reply_preview && (
        <div className="text-[12.5px] text-fg-2 bg-well rounded-lg px-2.5 py-1.5 line-clamp-4">
          <MarkdownContent content={job.reply_preview} />
        </div>
      )}
      {job.error && <p className="text-[12px] text-ink-rose">{job.error}</p>}
    </li>
  );
};

/**
 * Quick peek at an agent (from the chat stage): who it is, its state, what it's doing and its latest
 * results. Everything else (model, reasoning, instructions, logs, metrics) lives on its full page.
 */
export const AgentInspectorModal: React.FC<AgentInspectorModalProps> = ({
  open,
  loading,
  agent,
  onClose,
  onQuickAsk,
  onCancelJob,
  onResolveConfirmation,
}) => {
  const reducedMotion = useReducedMotion();
  const themed = useDesignId() !== "teatro";
  const anchorRef = useRef<HTMLDivElement | null>(null);
  useFocusDialogPanel(open, anchorRef);

  const role = agentRole(agent?.id);
  const profile = agentProfile(agent?.id);
  const accent = agentColor(agent?.id, agent?.color);
  const persona = AGENT_PERSONA[role];
  const name = agent?.name || profile.name;
  const id = agent?.id || role;

  const liveJobs = agent?.live_jobs || [];
  const running = liveJobs.filter((j) => j.status === "running");
  const finished = liveJobs.filter((j) => j.status !== "running").slice(0, 3);
  const working = running.length > 0 || (agent?.running_jobs?.length || 0) > 0;
  const recentTools = themed ? agent?.metrics?.recent_tools || [] : [];
  const failedTools = recentTools.filter((t) => /error|fail|timeout|cancel|interrupt|prevent|block|denied|reject/i.test(t.status));
  const recentRuns = finished.length === 0 ? (agent?.metrics.recent_runs || []).slice(0, 3) : [];

  const openFullPage = () => {
    window.location.hash = agentHref(id);
    onClose();
  };

  const ask = (prompt: string) => {
    onClose();
    onQuickAsk?.(prompt);
  };

  return (
    <ModalShell
      open={open}
      onClose={onClose}
      labelledBy="inspector-agent-title"
      backdropClassName="bg-black/60 backdrop-blur-sm"
      panelClassName="ag-insp glass-dropdown w-full max-w-md max-h-[88vh] rounded-2xl overflow-hidden flex flex-col shadow-2xl border border-line"
    >
      <div ref={anchorRef} data-mola={MOLA_KEY[role]} className="ag-insp__head relative px-4 sm:px-5 pt-4 pb-3.5 border-b border-line shrink-0" style={{ background: `radial-gradient(90% 120% at 0% 0%, ${accent}1f 0%, transparent 70%)` }}>
        <div className="flex items-center gap-3">
          <div
            className="w-14 h-14 rounded-full flex items-center justify-center agent-orb-surface shrink-0"
            style={
              {
                border: `1.5px solid ${accent}`,
                boxShadow: working ? `0 6px 22px ${accent}52, inset 0 0 16px ${accent}28` : `0 4px 16px ${accent}30, inset 0 0 12px ${accent}1a`,
                "--agent-color": accent,
              } as React.CSSProperties
            }
          >
            <OrganicFaceSvg role={role} state={working ? "thinking" : "idle"} sizeClass="w-11 h-8" paused={!open} reducedMotion={reducedMotion} />
          </div>
          <div className="min-w-0 flex-1">
            <h2 id="inspector-agent-title" className="font-display text-lg font-semibold text-fg leading-tight truncate">
              {name}
            </h2>
            <p className="text-xs text-fg-2 truncate">{agent?.profession || profile.profession}</p>
            <span
              className={`mt-1 inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] border ${
                working ? "bg-emerald-500/15 border-emerald-400/25 text-ink-emerald" : "bg-fg/[0.04] border-line text-fg-2"
              }`}
            >
              {working && <span aria-hidden="true">●</span>}
              {working ? AGENT_STATE_LABEL.working : AGENT_STATE_LABEL.calm}
            </span>
          </div>
          <IconButton label="Cerrar (Esc)" onClick={onClose} className="self-start -mr-1.5 -mt-1">
            <X className="w-4 h-4" aria-hidden="true" />
          </IconButton>
        </div>
      </div>

      <div className="flex-1 overflow-y-auto px-4 sm:px-5 py-4 space-y-4">
        {loading && !agent ? (
          <div className="py-8 flex items-center justify-center gap-2 text-xs text-fg-2">
            <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" /> Cargando a {profile.name}…
          </div>
        ) : (
          <>
            {agent?.pending_confirmation && onResolveConfirmation && (
              <div className="rounded-xl border border-amber-400/45 bg-amber-500/10 p-3 space-y-2.5">
                <div className="flex items-start gap-2 text-xs text-ink-amber">
                  <ShieldAlert className="w-4 h-4 shrink-0 mt-0.5" aria-hidden="true" />
                  <div>
                    <p className="font-medium">Necesita tu confirmación para continuar</p>
                    <p className="mt-0.5 text-fg-2">{agent.pending_confirmation.summary_text}</p>
                  </div>
                </div>
                <div className="flex gap-2 justify-end">
                  <Button size="sm" variant="ghost" onClick={() => onResolveConfirmation(agent.pending_confirmation!.confirmation_id, false, false)}>
                    Cancelar
                  </Button>
                  <Button
                    size="sm"
                    variant="primary"
                    onClick={() =>
                      onResolveConfirmation(
                        agent.pending_confirmation!.confirmation_id,
                        true,
                        agent.pending_confirmation!.action_type === "force_overlap",
                      )
                    }
                  >
                    Confirmar
                  </Button>
                </div>
              </div>
            )}

            {running.length > 0 && (
              <section className="space-y-2">
                <SectionLabel>Ahora</SectionLabel>
                <ul className="space-y-2">
                  {running.map((job) => (
                    <JobRow key={job.job_id} job={job} accent={accent} onCancel={onCancelJob} />
                  ))}
                </ul>
              </section>
            )}

            {recentTools.length > 0 && (
              <section className="space-y-2 ag-insp__tools" aria-label="Herramientas recientes">
                <SectionLabel>Herramientas recientes</SectionLabel>
                <p className="flex flex-wrap items-center gap-2 text-[12.5px] text-fg-2">
                  <span className="ag-insp__ok">
                    <CheckCircle2 className="w-3.5 h-3.5" aria-hidden="true" />
                    <span className="font-mono-tabular">{recentTools.length - failedTools.length}</span> correctas
                  </span>
                  <span className={failedTools.length ? "ag-insp__bad" : "ag-insp__ok"}>
                    <XCircle className="w-3.5 h-3.5" aria-hidden="true" />
                    <span className="font-mono-tabular">{failedTools.length}</span> con error
                  </span>
                </p>
                {failedTools.length > 0 && (
                  <ul className="space-y-1.5">
                    {failedTools.slice(0, 3).map((t, i) => (
                      <li key={`${t.created_at}-${i}`} className="ag-insp__fail">
                        <b className="first-letter:uppercase">{toolDisplayName(t.tool_name)}</b>
                        <span>{failureReason({ status: t.status, result_preview: t.result_preview })}</span>
                      </li>
                    ))}
                  </ul>
                )}
              </section>
            )}

            <section className="space-y-2">
              <SectionLabel>Últimos resultados</SectionLabel>
              {finished.length > 0 ? (
                <ul className="space-y-2">
                  {finished.map((job) => (
                    <JobRow key={job.job_id} job={job} accent={accent} />
                  ))}
                </ul>
              ) : recentRuns.length > 0 ? (
                <ul className="space-y-2">
                  {recentRuns.map((run, idx) => (
                    <li key={`${run.created_at}-${idx}`} className="rounded-xl border border-line bg-fg/[0.02] p-3 space-y-1">
                      <p className="text-[11px] text-fg-3">{run.created_at ? fmtRelative(run.created_at) : "—"}</p>
                      <div className="text-[13px] text-fg line-clamp-4">
                        {run.summary ? <MarkdownContent content={run.summary} /> : "—"}
                      </div>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="text-xs text-fg-2 py-1">{persona.bio}</p>
              )}
            </section>

            {onQuickAsk && (
              <section className="space-y-2">
                <SectionLabel>Pídele algo</SectionLabel>
                <div className="space-y-1.5">
                  {persona.prompts.map((prompt) => (
                    <button
                      key={prompt}
                      type="button"
                      onClick={() => ask(prompt)}
                      className="pressable group w-full min-h-[40px] text-left px-3 py-2 rounded-xl bg-fg/[0.03] hover:bg-fg/[0.07] border border-line flex items-center justify-between gap-3 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70"
                    >
                      <span className="text-[13px] text-fg leading-snug">{prompt}</span>
                      <ArrowUpRight className="w-3.5 h-3.5 text-fg-3 group-hover:text-fg shrink-0" aria-hidden="true" />
                    </button>
                  ))}
                </div>
              </section>
            )}
          </>
        )}
      </div>

      <div className="px-4 sm:px-5 py-3 border-t border-line shrink-0">
        <Button variant="primary" onClick={openFullPage} className="w-full min-h-[42px]">
          Ver ficha completa
          <ArrowRight className="w-4 h-4" aria-hidden="true" />
        </Button>
      </div>
    </ModalShell>
  );
};
