import type { NoteOrigin } from "../types";

export const AGENT_ZONE = "_ian";

export const AGENT_NAMES: Record<string, string> = {
  orchestrator: "Ian",
  ian: "Ian",
  engineer: "Valencia",
  graphics: "Natalia",
  browser: "Elias",
  // Retired agents: their work is Ian's now.
  librarian: "Ian",
  calendar: "Ian",
  finance: "Ian",
  memory: "Ian",
  music: "Ian",
  trainer: "Ian",
  aitor: "Ian",
  maia: "Ian",
  claudia: "Ian",
  jaime: "Ian",
  sofia: "Ian",
  matias: "Ian",
  "agente obsidian": "Ian",
  "ian (agente)": "Ian",
  usuario: "Tú",
  yo: "Tú",
};

export function agentName(author?: string): string {
  if (!author) return "";
  return AGENT_NAMES[author.toLowerCase()] || author;
}

export function isAgentPath(path: string): boolean {
  return path === AGENT_ZONE || path.startsWith(`${AGENT_ZONE}/`);
}

/** The two memories: Javi's notes (written by him or saved on his request) and Ian's own. */
export type NoteKind = "personal" | "ian";

export function noteKind(origin: string | undefined, path: string): NoteKind {
  return isAgentPath(path) || origin === "agente" ? "ian" : "personal";
}

export function originOf(origin: string | undefined, path: string): NoteOrigin {
  if (origin === "personal" || origin === "pedido" || origin === "agente") return origin;
  return path.startsWith(`${AGENT_ZONE}/`) ? "agente" : "personal";
}

export function noteTitle(path: string, title?: string): string {
  if (title && title.trim()) return title.trim();
  return (path.split("/").pop() || path).replace(/\.md$/, "").replace(/_/g, " ");
}

/** "01_Proyectos" → "Proyectos"; "_ian/MOCs" → "Ian · MOCs". */
export function folderLabel(folder: string): string {
  if (!folder || folder === "(raíz)") return "Raíz";
  if (folder === AGENT_ZONE) return "Zona de Ian";
  if (folder.startsWith(`${AGENT_ZONE}/`)) return `Ian · ${folderLabel(folder.slice(AGENT_ZONE.length + 1))}`;
  return folder.replace(/^\d+_/, "").replace(/_/g, " ");
}

export function topFolder(path: string): string {
  const parts = path.split("/");
  if (parts.length <= 1) return "(raíz)";
  if (parts[0] === AGENT_ZONE && parts.length > 2) return `${AGENT_ZONE}/${parts[1]}`;
  return parts[0];
}

const FOLDER_COLORS: Record<string, string> = {
  "00_Inbox": "#7DB4F5",
  "01_Proyectos": "#E89B48",
  "02_Areas": "#63A389",
  "03_Diario": "#A99BF0",
  Recetas: "#DF6C4F",
  Gimnasio: "#EC79B5",
  Ideas: "#2DD4BF",
  Recordatorios: "#E6BA73",
  Lecturas: "#9CC46A",
  Ingenieria: "#8B93F0",
};
const PALETTE = ["#E89B48", "#7DB4F5", "#63A389", "#DF6C4F", "#A99BF0", "#E6BA73", "#2DD4BF", "#EC79B5", "#9CC46A"];
export const AGENT_COLOR = "#9B8AFB";

export function folderColor(folder: string): string {
  if (folder.startsWith(AGENT_ZONE)) return AGENT_COLOR;
  if (FOLDER_COLORS[folder]) return FOLDER_COLORS[folder];
  let hash = 0;
  for (let i = 0; i < folder.length; i++) hash = (hash * 31 + folder.charCodeAt(i)) >>> 0;
  return PALETTE[hash % PALETTE.length];
}

const RTF = typeof Intl !== "undefined" ? new Intl.RelativeTimeFormat("es", { numeric: "auto" }) : null;

export function relativeDay(iso: string): string {
  if (!iso) return "";
  const d = new Date(iso.length <= 10 ? `${iso}T12:00:00` : iso);
  if (Number.isNaN(d.getTime())) return iso;
  const days = Math.round((d.getTime() - Date.now()) / 86_400_000);
  if (RTF && Math.abs(days) < 7) return RTF.format(days, "day");
  return d.toLocaleDateString("es-ES", { day: "numeric", month: "short", year: Math.abs(days) > 300 ? "numeric" : undefined });
}
