import type { LiveAgentJob, LiveAgentsSnapshot } from "../../types";
import { fmtDayTime, fmtMoney, fmtRelative } from "../../utils/format";
import { humanToolLabel } from "../../utils/toolLabels";
import { ROLE_PROFILES } from "../../components/IanFace";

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

/** Pestañas de la ficha que se pueden pedir desde la flota (p. ej. «✗ 2» abre el Registro con Errores). */
export type DetailTab = "summary" | "activity" | "logs" | "metrics" | "setup" | "code";
export type ToolFilter = "all" | "ok" | "error";

/** Intención de apertura: la fija una tarjeta antes de navegar y la consume la ficha al montarse. */
let pendingIntent: { agent: string; tab: DetailTab; filter?: ToolFilter } | null = null;
export function requestDetailView(agent: string, tab: DetailTab, filter?: ToolFilter): void {
  pendingIntent = { agent, tab, filter };
}
export function consumeDetailView(agent: string): { tab: DetailTab; filter?: ToolFilter } | null {
  const it = pendingIntent;
  pendingIntent = null;
  return it && it.agent === agent ? { tab: it.tab, filter: it.filter } : null;
}

/** Resumen en una línea de un texto con Markdown (para «último trabajo»). */
export function plainLine(md: string, max = 110): string {
  const s = (md || "")
    .replace(/```[\s\S]*?```/g, " ")
    .replace(/[#>*_`~|-]+/g, " ")
    .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
    .replace(/\s+/g, " ")
    .trim();
  return s.length > max ? `${s.slice(0, max - 1).trimEnd()}…` : s;
}

/** Nombre corto de los especialistas internos a los que Ian delega (no son agentes de la flota). */
const INTERNAL_AGENT_LABEL: Record<string, string> = {
  calendar: "Agenda",
  librarian: "Notas",
  finance: "Finanzas",
  memory: "Memoria",
  music: "Música",
  trainer: "Entreno",
};

/** Nombre de una herramienta para listas: «Delegar en Natalia» en vez de la etiqueta de «en curso». */
export function toolDisplayName(name: string): string {
  const m = /^delegate_to_(.+)$/.exec(name);
  if (!m) return humanToolLabel(name);
  const id = m[1];
  const label = id in ROLE_PROFILES ? ROLE_PROFILES[id as keyof typeof ROLE_PROFILES].name : INTERNAL_AGENT_LABEL[id];
  return `Delegar en ${label || id}`;
}
