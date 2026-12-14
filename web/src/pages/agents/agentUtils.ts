import type { LiveAgentJob, LiveAgentsSnapshot } from "../../types";

export interface FleetAgent {
  id: string;
  name: string;
  profession: string;
  color: string;
  skills: string[];
  model: string;
}

export interface AgentJobs {
  running: LiveAgentJob[];
  last?: LiveAgentJob;
  subagents: LiveAgentJob[];
}

/** Group the live-jobs poll by owning agent (subagents count towards their parent). */
export function groupJobsByAgent(liveJobs: LiveAgentsSnapshot): Map<string, AgentJobs> {
  const map = new Map<string, AgentJobs>();
  for (const j of [...liveJobs.running, ...liveJobs.recent]) {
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
}

export function relTime(iso: string | null | undefined): string {
  if (!iso) return "";
  const t = Date.parse(iso);
  if (Number.isNaN(t)) return "";
  const mins = Math.round((Date.now() - t) / 60000);
  if (mins < 1) return "ahora";
  if (mins < 60) return `hace ${mins} min`;
  const h = Math.round(mins / 60);
  if (h < 24) return `hace ${h} h`;
  return `hace ${Math.round(h / 24)} d`;
}

export function absTime(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString("es-ES", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}

export function fmtTokens(n: number): string {
  if (n >= 1_000_000) return `${(n / 1_000_000).toLocaleString("es-ES", { maximumFractionDigits: 1 })} M`;
  if (n >= 1000) return `${(n / 1000).toLocaleString("es-ES", { maximumFractionDigits: 1 })} k`;
  return String(n);
}

export function fmtUsd(n: number): string {
  const digits = n > 0 && n < 0.1 ? 3 : 2;
  return `${n.toLocaleString("es-ES", { minimumFractionDigits: digits, maximumFractionDigits: digits })} $`;
}

export function fmtMs(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return "—";
  return ms >= 1000 ? `${(ms / 1000).toLocaleString("es-ES", { maximumFractionDigits: 1 })} s` : `${ms} ms`;
}
