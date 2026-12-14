import React, { Suspense, lazy, useEffect, useMemo, useState } from "react";
import { Loader2 } from "lucide-react";
import { ROLE_PROFILES, type AvatarRole } from "../components/IanFace";
import { AgentOrb } from "./agents/AgentOrb";
import { useReducedMotion } from "../components/uiMotion";
import type { LiveAgentsSnapshot, RuntimeSettingsResponse } from "../types";
import { humanToolLabel } from "../utils/toolLabels";
import { useAgentRoute } from "../utils/route";
import { groupJobsByAgent, relTime, type AgentJobs, type FleetAgent } from "./agents/agentUtils";

const AgentDetail = lazy(() => import("./agents/AgentDetail"));

interface AgentsPageProps {
  liveJobs: LiveAgentsSnapshot;
  activeAgents: string[];
  showSubagents: boolean;
  onToggleSubagents: (value: boolean) => void;
  /** Opens the classic inspector modal (prompt editing, quick ask…). */
  onInspect: (agentId: string) => void;
  runtimeSettings: RuntimeSettingsResponse | null;
  onUpdateControl: (agentId: string, updates: { model?: string; thinkingLevel?: string }) => Promise<void>;
  onCancelJob: (jobId: string) => Promise<void>;
}

function useWideLayout(): boolean {
  const query = "(min-width: 768px)";
  const [wide, setWide] = useState(() => typeof window !== "undefined" && window.matchMedia(query).matches);
  useEffect(() => {
    const mq = window.matchMedia(query);
    const sync = () => setWide(mq.matches);
    mq.addEventListener("change", sync);
    return () => mq.removeEventListener("change", sync);
  }, []);
  return wide;
}

/** "Ahora: Buscando en el calendario" — what a working agent is doing, in plain words. */
function doingLabel(jobs: AgentJobs | undefined): string {
  const job = jobs?.running[0];
  if (!job) return "";
  return job.current_tool ? humanToolLabel(job.current_tool) : job.task;
}

interface OrbProps {
  agent: FleetAgent;
  jobs?: AgentJobs;
  working: boolean;
  big?: boolean;
  showSubagents: boolean;
  reducedMotion: boolean;
  onOpen: (id: string) => void;
}

const FleetOrb: React.FC<OrbProps> = ({ agent, jobs, working, big, showSubagents, reducedMotion, onOpen }) => {
  const role = (agent.id in ROLE_PROFILES ? agent.id : "orchestrator") as AvatarRole;
  const color = agent.color || ROLE_PROFILES[role].color;
  const doing = doingLabel(jobs);
  const subRunning = (jobs?.subagents || []).filter((s) => s.status === "running").length;
  const orbSize = big ? "w-28 h-28 sm:w-36 sm:h-36" : "w-16 h-16 sm:w-20 sm:h-20";
  const faceSize = big ? "w-[76px] h-[56px] sm:w-[100px] sm:h-[72px]" : "w-11 h-8 sm:w-14 sm:h-10";
  const profile = ROLE_PROFILES[role];
  return (
    <button
      type="button"
      onClick={() => onOpen(agent.id)}
      aria-label={`${agent.name}, ${agent.profession}. ${working ? `Trabajando${doing ? `: ${doing}` : ""}` : "Disponible"}. Abrir detalle`}
      className="group pressable flex flex-col items-center gap-1.5 rounded-3xl p-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/70 w-[128px] sm:w-[150px]"
    >
      <span className="relative inline-flex items-center justify-center">
        <span
          aria-hidden="true"
          className={`absolute inset-[-10%] rounded-full transition-opacity duration-500 ${
            working ? "opacity-100" : "opacity-0 group-hover:opacity-60"
          } ${working && !reducedMotion ? "animate-pulse" : ""}`}
          style={{ background: `radial-gradient(circle, ${color}55 0%, ${color}22 45%, transparent 70%)` }}
        />
        <AgentOrb role={role} color={color} ring={profile.ringStyle} working={working} orbSize={orbSize} faceSize={faceSize} reducedMotion={reducedMotion} />
        {showSubagents && subRunning > 0 && (
          <span
            className="absolute -top-1 -right-1 rounded-full bg-slate-900/90 border border-white/15 px-1.5 py-0.5 text-[10px] text-slate-200 font-mono-tabular"
            title={`${subRunning} subagente(s) trabajando`}
          >
            +{subRunning}
          </span>
        )}
      </span>
      <span className="text-center leading-tight">
        <span className={`block font-display ${big ? "text-base" : "text-sm"} text-slate-100`}>{agent.name}</span>
        <span className="block text-[11px] text-slate-400">{agent.profession}</span>
      </span>
      <span
        className={`max-w-full truncate rounded-full px-2 py-0.5 text-[10.5px] ${
          working ? "bg-emerald-500/15 text-emerald-200 border border-emerald-400/25" : "text-slate-500"
        }`}
        title={working ? doing : jobs?.last ? `Último: ${jobs.last.task}` : undefined}
      >
        {working ? (
          <>
            <span aria-hidden="true">● </span>
            {doing || "Trabajando"}
          </>
        ) : jobs?.last ? (
          `Activo ${relTime(jobs.last.finished_at || jobs.last.started_at)}`
        ) : (
          "En calma"
        )}
      </span>
    </button>
  );
};

export const AgentsPage: React.FC<AgentsPageProps> = ({
  liveJobs,
  activeAgents,
  showSubagents,
  onToggleSubagents,
  onInspect,
  runtimeSettings,
  onUpdateControl,
  onCancelJob,
}) => {
  const [agents, setAgents] = useState<FleetAgent[] | null>(null);
  const [agentId, openAgent] = useAgentRoute();
  const reducedMotion = useReducedMotion();
  const wide = useWideLayout();

  useEffect(() => {
    let alive = true;
    fetch("/api/agents")
      .then((r) => (r.ok ? r.json() : { agents: [] }))
      .then((d) => alive && setAgents((d.agents || []) as FleetAgent[]))
      .catch(() => alive && setAgents([]));
    return () => {
      alive = false;
    };
  }, []);

  const jobsByAgent = useMemo(() => groupJobsByAgent(liveJobs), [liveJobs]);
  const isWorking = (id: string) => (jobsByAgent.get(id)?.running.length || 0) > 0 || activeAgents.includes(id);

  const ian = agents?.find((a) => a.id === "orchestrator");
  const specialists = (agents || []).filter((a) => a.id !== "orchestrator");
  const workingCount = (agents || []).filter((a) => isWorking(a.id)).length;

  if (agentId) {
    const meta = agents?.find((a) => a.id === agentId);
    return (
      <Suspense
        fallback={
          <div className="flex-1 flex items-center justify-center text-slate-400">
            <Loader2 className="w-5 h-5 animate-spin" aria-hidden="true" />
          </div>
        }
      >
        <AgentDetail
          agentId={agentId}
          meta={meta}
          jobs={jobsByAgent.get(agentId)}
          working={isWorking(agentId)}
          onBack={() => openAgent(null)}
          onInspect={onInspect}
          runtimeSettings={runtimeSettings}
          onUpdateControl={onUpdateControl}
          onCancelJob={onCancelJob}
        />
      </Suspense>
    );
  }

  // Constellation geometry (desktop): specialists on an ellipse around Ian, in % of the stage.
  const positions = specialists.map((_, i) => {
    const angle = -Math.PI / 2 + (2 * Math.PI * i) / Math.max(1, specialists.length);
    return { x: 50 + 40 * Math.cos(angle), y: 50 + 40 * Math.sin(angle) };
  });

  return (
    <div className="relative z-10 flex-1 min-h-0 overflow-y-auto">
      <div className="max-w-6xl mx-auto px-4 sm:px-8 py-5 sm:py-8 space-y-4">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h1 className="font-display text-2xl sm:text-3xl font-semibold text-slate-100">La flota</h1>
            <p className="text-sm text-slate-400 mt-1">
              {agents === null
                ? "Reuniendo a la flota…"
                : workingCount > 0
                  ? `${workingCount} ${workingCount === 1 ? "agente trabajando" : "agentes trabajando"} ahora mismo. Toca una bolita para ver su actividad.`
                  : "Todos en calma. Toca una bolita para ver su actividad, logs y métricas."}
            </p>
          </div>
          <label className="inline-flex items-center gap-2 text-xs text-slate-300 glass-pill rounded-full px-3 py-1.5 cursor-pointer">
            <input
              type="checkbox"
              checked={showSubagents}
              onChange={(e) => onToggleSubagents(e.target.checked)}
              className="accent-amber-400"
            />
            Mostrar subagentes temporales en el chat
          </label>
        </div>

        {agents === null && (
          <div className="flex items-center justify-center py-16 text-slate-400">
            <Loader2 className="w-5 h-5 animate-spin" aria-hidden="true" />
          </div>
        )}

        {agents !== null && wide && (
          <div className="relative mx-auto w-full max-w-[880px] aspect-[16/11]">
            <svg aria-hidden="true" className="absolute inset-0 w-full h-full" viewBox="0 0 100 100" preserveAspectRatio="none">
              <ellipse cx="50" cy="50" rx="40" ry="40" fill="none" stroke="rgba(246,241,231,0.07)" strokeWidth="0.25" vectorEffect="non-scaling-stroke" strokeDasharray="2 3" />
              <ellipse cx="50" cy="50" rx="22" ry="22" fill="none" stroke="rgba(246,241,231,0.05)" strokeWidth="0.25" vectorEffect="non-scaling-stroke" />
              {specialists.map((a, i) =>
                isWorking(a.id) ? (
                  <line
                    key={a.id}
                    x1="50"
                    y1="50"
                    x2={positions[i].x}
                    y2={positions[i].y}
                    stroke={a.color || ROLE_PROFILES[(a.id in ROLE_PROFILES ? a.id : "orchestrator") as AvatarRole].color}
                    strokeOpacity="0.55"
                    strokeWidth="1.5"
                    vectorEffect="non-scaling-stroke"
                    strokeDasharray="4 4"
                  >
                    {!reducedMotion && <animate attributeName="stroke-dashoffset" from="16" to="0" dur="1.2s" repeatCount="indefinite" />}
                  </line>
                ) : null,
              )}
            </svg>
            {ian && (
              <div className="absolute left-1/2 top-1/2 -translate-x-1/2 -translate-y-1/2">
                <FleetOrb
                  agent={ian}
                  jobs={jobsByAgent.get(ian.id)}
                  working={isWorking(ian.id)}
                  big
                  showSubagents={showSubagents}
                  reducedMotion={reducedMotion}
                  onOpen={openAgent}
                />
              </div>
            )}
            {specialists.map((a, i) => (
              <div
                key={a.id}
                className="absolute -translate-x-1/2 -translate-y-1/2"
                style={{ left: `${positions[i].x}%`, top: `${positions[i].y}%` }}
              >
                <FleetOrb
                  agent={a}
                  jobs={jobsByAgent.get(a.id)}
                  working={isWorking(a.id)}
                  showSubagents={showSubagents}
                  reducedMotion={reducedMotion}
                  onOpen={openAgent}
                />
              </div>
            ))}
          </div>
        )}

        {agents !== null && !wide && (
          <div className="space-y-3">
            {ian && (
              <div className="flex justify-center">
                <FleetOrb
                  agent={ian}
                  jobs={jobsByAgent.get(ian.id)}
                  working={isWorking(ian.id)}
                  big
                  showSubagents={showSubagents}
                  reducedMotion={reducedMotion}
                  onOpen={openAgent}
                />
              </div>
            )}
            <div className="grid grid-cols-2 min-[420px]:grid-cols-3 justify-items-center gap-y-2">
              {specialists.map((a) => (
                <FleetOrb
                  key={a.id}
                  agent={a}
                  jobs={jobsByAgent.get(a.id)}
                  working={isWorking(a.id)}
                  showSubagents={showSubagents}
                  reducedMotion={reducedMotion}
                  onOpen={openAgent}
                />
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
};

export default AgentsPage;
