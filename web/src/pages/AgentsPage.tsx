import React, { Suspense, lazy, useEffect, useMemo, useState } from "react";
import { Loader2 } from "lucide-react";
import { agentColor, agentProfile, agentRole, AGENT_STATE_LABEL } from "../utils/agents";
import { AgentOrb } from "./agents/AgentOrb";
import { useReducedMotion } from "../components/uiMotion";
import type { LiveAgentsSnapshot, RuntimeSettingsResponse } from "../types";
import { humanToolLabel } from "../utils/toolLabels";
import { useAgentRoute } from "../utils/route";
import { plural } from "../utils/format";
import { fmtUsd, groupJobsByAgent, relTime, type AgentJobs, type FleetAgent } from "./agents/agentUtils";
import { useDesignId } from "./agents/useDesignId";
import { useFleetStats } from "./agents/useFleetStats";
import { todayStats } from "./agents/activityTypes";
import { JugueteBento, VisionFleet, type FleetCardData } from "../components/agents/FleetCards";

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
  const role = agentRole(agent.id);
  const color = agentColor(agent.id, agent.color);
  const doing = doingLabel(jobs);
  const subRunning = (jobs?.subagents || []).filter((s) => s.status === "running").length;
  const orbSize = big ? "w-28 h-28 sm:w-36 sm:h-36" : "w-16 h-16 sm:w-20 sm:h-20";
  const faceSize = big ? "w-[76px] h-[56px] sm:w-[100px] sm:h-[72px]" : "w-11 h-8 sm:w-14 sm:h-10";
  const profile = agentProfile(agent.id);
  const lastAt = jobs?.last ? relTime(jobs.last.finished_at || jobs.last.started_at) : "";
  return (
    <button
      type="button"
      onClick={() => onOpen(agent.id)}
      aria-label={`${agent.name}, ${agent.profession}. ${working ? `${AGENT_STATE_LABEL.working}${doing ? `: ${doing}` : ""}` : AGENT_STATE_LABEL.calm}. Ver su ficha`}
      className="group pressable flex flex-col items-center gap-1.5 rounded-3xl p-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70 w-[136px] sm:w-[150px]"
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
            className="absolute -top-1 -right-1 rounded-full bg-popover border border-fg/15 px-1.5 py-0.5 text-[10px] text-fg font-mono-tabular"
            title={`${plural(subRunning, "subagente trabajando", "subagentes trabajando")}`}
          >
            +{subRunning}
          </span>
        )}
      </span>
      <span className="text-center leading-tight">
        <span className={`block font-display ${big ? "text-base" : "text-sm"} text-fg`}>{agent.name}</span>
        <span className="block text-[11px] text-fg-2">{agent.profession}</span>
      </span>
      <span
        className={`max-w-full truncate rounded-full px-2 py-0.5 text-[10.5px] ${
          working ? "bg-emerald-500/15 text-ink-emerald border border-emerald-400/25" : "text-fg-3"
        }`}
        title={working ? doing : jobs?.last ? `Última tarea: ${jobs.last.task}` : undefined}
      >
        {working ? (
          <>
            <span aria-hidden="true">● </span>
            {doing || AGENT_STATE_LABEL.working}
          </>
        ) : lastAt ? (
          `${AGENT_STATE_LABEL.calm} · ${lastAt}`
        ) : (
          AGENT_STATE_LABEL.calm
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

  const design = useDesignId();
  const themed = design !== "teatro";
  const ian = agents?.find((a) => a.id === "orchestrator");
  const specialists = (agents || []).filter((a) => a.id !== "orchestrator");
  const workingCount = (agents || []).filter((a) => isWorking(a.id)).length;
  const ordered = useMemo(() => (agents ? [...(ian ? [ian] : []), ...specialists] : []), [agents, ian, specialists]);
  const { stats, loaded } = useFleetStats(useMemo(() => (themed ? ordered.map((a) => a.id) : []), [themed, ordered]));
  const items: FleetCardData[] = ordered.map((a) => ({
    agent: a,
    jobs: jobsByAgent.get(a.id),
    activity: stats.get(a.id),
    working: isWorking(a.id),
    model: runtimeSettings?.agent_models?.[a.id] || a.model,
  }));
  const fleetCost = items.reduce((s, d) => s + todayStats(d.activity).costUsd, 0);
  const fleetErrors = items.reduce((s, d) => s + todayStats(d.activity).errors, 0);

  const subagentsToggle = (
    <label className="ag-toggle inline-flex items-center gap-2 min-h-[40px] text-xs text-fg-2 rounded-xl border border-line bg-surface px-3 py-2 cursor-pointer hover:text-fg focus-within:ring-2 focus-within:ring-accent/70">
      <input type="checkbox" checked={showSubagents} onChange={(e) => onToggleSubagents(e.target.checked)} className="w-4 h-4 accent-accent" />
      Mostrar subagentes temporales en el chat
    </label>
  );
  const subtitle =
    agents === null
      ? "Reuniendo a la flota…"
      : workingCount > 0
        ? `${plural(workingCount, "agente trabajando", "agentes trabajando")} ahora mismo. Toca un agente para ver su ficha.`
        : "Todos en calma. Toca un agente para ver su ficha.";

  const detail = (id: string, embedded: boolean) => (
    <Suspense
      fallback={
        <div className="flex-1 flex items-center justify-center text-fg-2 py-10">
          <Loader2 className="w-5 h-5 animate-spin" aria-hidden="true" />
        </div>
      }
    >
      <AgentDetail
        agentId={id}
        meta={agents?.find((a) => a.id === id)}
        jobs={jobsByAgent.get(id)}
        working={isWorking(id)}
        embedded={embedded}
        onBack={() => openAgent(null)}
        onInspect={onInspect}
        runtimeSettings={runtimeSettings}
        onUpdateControl={onUpdateControl}
        onCancelJob={onCancelJob}
      />
    </Suspense>
  );

  // Visión en escritorio: la flota arriba y, debajo, el detalle de cristal del agente elegido (por defecto Ian).
  if (design === "vision" && wide && agents !== null) {
    const sel = agentId || "orchestrator";
    return (
      <div className="relative z-10 flex-1 min-h-0 overflow-y-auto ag-page ag-page--vision">
        <div className="ag-wrap">
          <div className="ag-head">
            <div>
              <h1 className="font-display ag-title">La flota</h1>
              <p className="ag-sub">
                {plural(agents.length, "agente", "agentes")} · {workingCount > 0 ? plural(workingCount, "trabajando", "trabajando") : "todos en calma"}
                {loaded ? ` · ${fmtUsd(fleetCost)} hoy · ${plural(fleetErrors, "fallo de herramienta", "fallos de herramienta")}` : ""}
              </p>
            </div>
            {subagentsToggle}
          </div>
          <VisionFleet items={items} loaded={loaded} showSubagents={showSubagents} reducedMotion={reducedMotion} selectedId={sel} onOpen={openAgent} />
          <section className="ag-panel glass-dropdown" aria-label={`Detalle de ${agents.find((a) => a.id === sel)?.name || sel}`}>
            {detail(sel, true)}
          </section>
        </div>
      </div>
    );
  }

  if (agentId) {
    return detail(agentId, false);
  }

  // Juguete (y Visión en móvil): bento / rejilla de tarjetas ricas con las cifras de hoy.
  if (themed && agents !== null) {
    return (
      <div className={`relative z-10 flex-1 min-h-0 overflow-y-auto ag-page ag-page--${design}`}>
        <div className="ag-wrap">
          <div className="ag-head">
            <div>
              <h1 className="font-display ag-title max-md:sr-only">La flota</h1>
              <p className="ag-sub">{subtitle}</p>
            </div>
            {subagentsToggle}
          </div>
          {design === "vision" ? (
            <VisionFleet items={items} loaded={loaded} showSubagents={showSubagents} reducedMotion={reducedMotion} onOpen={openAgent} />
          ) : (
            <JugueteBento items={items} loaded={loaded} showSubagents={showSubagents} reducedMotion={reducedMotion} onOpen={openAgent} />
          )}
        </div>
      </div>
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
            <h1 className="font-display text-2xl sm:text-3xl font-semibold text-fg max-md:sr-only">La flota</h1>
            <p className="text-sm text-fg-2 mt-1">
              {agents === null
                ? "Reuniendo a la flota…"
                : workingCount > 0
                  ? `${plural(workingCount, "agente trabajando", "agentes trabajando")} ahora mismo. Toca un agente para ver su ficha.`
                  : "Todos en calma. Toca un agente para ver su ficha."}
            </p>
          </div>
          <label className="inline-flex items-center gap-2 min-h-[40px] text-xs text-fg-2 rounded-xl border border-line bg-surface px-3 py-2 cursor-pointer hover:text-fg focus-within:ring-2 focus-within:ring-accent/70">
            <input
              type="checkbox"
              checked={showSubagents}
              onChange={(e) => onToggleSubagents(e.target.checked)}
              className="w-4 h-4 accent-accent"
            />
            Mostrar subagentes temporales en el chat
          </label>
        </div>

        {agents === null && (
          <div className="flex items-center justify-center py-16 text-fg-2">
            <Loader2 className="w-5 h-5 animate-spin" aria-hidden="true" />
          </div>
        )}

        {agents !== null && wide && (
          <div className="relative mx-auto w-full max-w-[880px] aspect-[16/11]">
            <svg aria-hidden="true" className="absolute inset-0 w-full h-full text-fg" viewBox="0 0 100 100" preserveAspectRatio="none">
              <ellipse cx="50" cy="50" rx="40" ry="40" fill="none" stroke="currentColor" strokeOpacity="0.14" strokeWidth="1" vectorEffect="non-scaling-stroke" strokeDasharray="2 5" />
              <ellipse cx="50" cy="50" rx="22" ry="22" fill="none" stroke="currentColor" strokeOpacity="0.08" strokeWidth="1" vectorEffect="non-scaling-stroke" />
              {specialists.map((a, i) =>
                isWorking(a.id) ? (
                  <line
                    key={a.id}
                    x1="50"
                    y1="50"
                    x2={positions[i].x}
                    y2={positions[i].y}
                    stroke={agentColor(a.id, a.color)}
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
