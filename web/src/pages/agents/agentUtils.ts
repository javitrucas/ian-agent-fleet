import type { LiveAgentJob, LiveAgentsSnapshot } from "../../types";
import { fmtDayTime, fmtMoney, fmtRelative } from "../../utils/format";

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
  return Number.isNaN(Date.parse(iso)) ? "" : fmtRelative(iso);
}

export function absTime(iso: string | null | undefined): string {
  if (!iso) return "";
  return Number.isNaN(Date.parse(iso)) ? iso : fmtDayTime(iso);
}

export function fmtTokens(n: number): string {
  if (n >= 1_000_000) return `${(n / 1_000_000).toLocaleString("es-ES", { maximumFractionDigits: 1 })} M`;
  if (n >= 1000) return `${(n / 1000).toLocaleString("es-ES", { maximumFractionDigits: 1 })} k`;
  return String(n);
}

/** "0,098 $" — model costs are in dollars. */
export function fmtUsd(n: number): string {
  return fmtMoney(n, "USD").replace("US$", "$");
}

export function fmtMs(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return "—";
  return ms >= 1000 ? `${(ms / 1000).toLocaleString("es-ES", { maximumFractionDigits: 1 })} s` : `${ms} ms`;
}
