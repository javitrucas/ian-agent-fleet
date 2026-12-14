import React, { useEffect, useMemo, useState } from "react";
import { Cpu, Loader2, Sparkles } from "lucide-react";
import { OrganicFaceSvg, ROLE_PROFILES, type AvatarRole } from "../components/IanFace";
import { useReducedMotion } from "../components/uiMotion";
import type { LiveAgentJob, LiveAgentsSnapshot } from "../types";

interface FleetAgent {
  id: string;
  name: string;
  profession: string;
  color: string;
  skills: string[];
  model: string;
}

interface AgentsPageProps {
  liveJobs: LiveAgentsSnapshot;
  activeAgents: string[];
  showSubagents: boolean;
  onToggleSubagents: (value: boolean) => void;
  onInspect: (agentId: string) => void;
}

function relTime(iso: string): string {
  const t = Date.parse(iso);
  if (Number.isNaN(t)) return "";
  const mins = Math.round((Date.now() - t) / 60000);
  if (mins < 1) return "ahora";
  if (mins < 60) return `hace ${mins} min`;
  const h = Math.round(mins / 60);
  if (h < 24) return `hace ${h} h`;
  return `hace ${Math.round(h / 24)} d`;
}

export const AgentsPage: React.FC<AgentsPageProps> = ({
  liveJobs,
  activeAgents,
  showSubagents,
  onToggleSubagents,
  onInspect,
}) => {
  const [agents, setAgents] = useState<FleetAgent[] | null>(null);
  const reducedMotion = useReducedMotion();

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

  const jobsByAgent = useMemo(() => {
    const map = new Map<string, { running: LiveAgentJob[]; last?: LiveAgentJob; subagents: LiveAgentJob[] }>();
    const all = [...liveJobs.running, ...liveJobs.recent];
    for (const j of all) {
      const owner = j.is_subagent ? j.parent_agent || j.agent_name : j.agent_name;
      const entry = map.get(owner) || { running: [], subagents: [] };
      if (j.is_subagent) {
        if (!entry.subagents.some((s) => s.job_id === j.job_id)) entry.subagents.push(j);
      } else if (j.status === "running") {
        if (!entry.running.some((s) => s.job_id === j.job_id)) entry.running.push(j);
      } else if (!entry.last || (j.finished_at || j.started_at) > (entry.last.finished_at || entry.last.started_at)) {
        entry.last = j;
      }
      map.set(owner, entry);
    }
    return map;
  }, [liveJobs]);

  return (
    <div className="relative z-10 flex-1 min-h-0 overflow-y-auto">
      <div className="max-w-6xl mx-auto px-4 sm:px-8 py-5 sm:py-8 space-y-5">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h1 className="font-display text-2xl sm:text-3xl font-semibold text-slate-100">La flota</h1>
            <p className="text-sm text-slate-400 mt-1">
              Los agentes de Ian, qué saben hacer y qué están haciendo. Toca uno para ver su detalle.
            </p>
          </div>
          <label className="glass-pill rounded-full px-3.5 py-2 text-xs text-slate-300 flex items-center gap-2 cursor-pointer select-none">
            <input
              type="checkbox"
              className="accent-amber-500"
              checked={showSubagents}
              onChange={(e) => onToggleSubagents(e.target.checked)}
            />
            Mostrar subagentes temporales en el chat
          </label>
        </div>

        {agents === null ? (
          <div className="flex items-center gap-2 text-slate-400 text-sm py-10 justify-center">
            <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" /> Cargando la flota…
          </div>
        ) : (
          <ul className="grid gap-4 grid-cols-1 sm:grid-cols-2 xl:grid-cols-3">
            {agents.map((agent) => {
              const role = (agent.id in ROLE_PROFILES ? agent.id : "orchestrator") as AvatarRole;
              const color = agent.color || ROLE_PROFILES[role].color;
              const info = jobsByAgent.get(agent.id);
              const busy = Boolean(info?.running.length) || activeAgents.includes(agent.id);
              const runningJob = info?.running[0];
              const subRunning = (info?.subagents || []).filter((s) => s.status === "running");
              return (
                <li key={agent.id}>
                  <button
                    type="button"
                    onClick={() => onInspect(agent.id)}
                    className="pressable w-full text-left glass-pill rounded-3xl p-4 sm:p-5 flex gap-4 hover:border-white/25 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75 h-full"
                    style={busy ? { borderColor: `${color}88`, boxShadow: `0 0 28px ${color}22` } : undefined}
                  >
                    <span className="shrink-0 w-20 h-20 sm:w-24 sm:h-24 flex items-center justify-center">
                      <OrganicFaceSvg
                        role={role}
                        state={busy ? "working" : "idle"}
                        sizeClass="w-20 h-20 sm:w-24 sm:h-24"
                        reducedMotion={reducedMotion}
                        paused={!busy}
                      />
                    </span>
                    <span className="flex-1 min-w-0 flex flex-col gap-1.5">
                      <span className="flex items-center gap-2 flex-wrap">
                        <span translate="no" className="font-display text-lg font-semibold text-slate-100">
                          {agent.name}
                        </span>
                        <span
                          className="text-[10px] uppercase tracking-[0.14em] px-2 py-0.5 rounded-full border"
                          style={{ color, borderColor: `${color}55` }}
                        >
                          {busy ? "Trabajando" : "Disponible"}
                        </span>
                      </span>
                      <span className="text-sm text-slate-300">{agent.profession}</span>
                      {agent.model && (
                        <span className="text-[11px] text-slate-400 inline-flex items-center gap-1 font-mono-tabular truncate">
                          <Cpu className="w-3 h-3 shrink-0" aria-hidden="true" /> {agent.model}
                        </span>
                      )}
                      {runningJob ? (
                        <span className="text-xs text-slate-300 line-clamp-2">
                          <span style={{ color }}>Ahora:</span> {runningJob.current_tool || runningJob.task}
                        </span>
                      ) : info?.last ? (
                        <span className="text-xs text-slate-400 line-clamp-2">
                          Último: {info.last.task}
                          {info.last.finished_at ? ` · ${relTime(info.last.finished_at)}` : ""}
                        </span>
                      ) : null}
                      {subRunning.length > 0 && (
                        <span className="text-[11px] text-slate-400 inline-flex items-center gap-1">
                          <Sparkles className="w-3 h-3" aria-hidden="true" /> {subRunning.length} subagente(s):{" "}
                          {subRunning.map((s) => s.role_name).join(", ")}
                        </span>
                      )}
                      {agent.skills.length > 0 && (
                        <span className="flex flex-wrap gap-1 mt-1">
                          {agent.skills.slice(0, 5).map((skill) => (
                            <span
                              key={skill}
                              className="text-[10px] px-2 py-0.5 rounded-full bg-white/[0.05] border border-white/10 text-slate-300"
                            >
                              {skill}
                            </span>
                          ))}
                          {agent.skills.length > 5 && (
                            <span className="text-[10px] px-1.5 py-0.5 text-slate-400">+{agent.skills.length - 5}</span>
                          )}
                        </span>
                      )}
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </div>
  );
};
