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

/**
 * Colores por carpeta: salen de los tokens del tema activo (`--chart-1…6`, `--ink-indigo`), así que
 * cambian con los 10 temas. `folderColorVar` devuelve `var(--…)` para el DOM/CSS; `folderColorResolver`
 * devuelve valores ya resueltos para el canvas del grafo.
 */
// Se evita `--chart-3` (en varios temas es el violeta de Ian): la zona de Ian siempre se distingue.
const FOLDER_SLOT: Record<string, number> = {
  "00_Inbox": 6,
  "01_Proyectos": 1,
  "02_Areas": 4,
  "03_Diario": 5,
  Recetas: 2,
  Gimnasio: 6,
  Ideas: 5,
  Recordatorios: 6,
  Lecturas: 4,
  Ingenieria: 2,
};
const FALLBACK_SLOTS = [1, 2, 4, 5, 6];
export const AGENT_COLOR_VAR = "--ink-indigo";
/** Token de color (nombre de variable CSS) de una carpeta. */
export function folderColorToken(folder: string): string {
  if (isAgentPath(folder)) return AGENT_COLOR_VAR;
  let slot = FOLDER_SLOT[folder];
  if (!slot) {
    let hash = 0;
    for (let i = 0; i < folder.length; i++) hash = (hash * 31 + folder.charCodeAt(i)) >>> 0;
    slot = FALLBACK_SLOTS[hash % FALLBACK_SLOTS.length];
  }
  return `--chart-${slot}`;
}
/** `var(--chart-N)` listo para `style`/CSS. */
export function folderColorVar(folder: string): string {
  return `var(${folderColorToken(folder)})`;
}
const FALLBACK_COLOR = "#8a8174";
/** Resolutor memoizado (una lectura de CSS por token y llamada) para dibujar en canvas. */
export function folderColorResolver(): (folder: string) => string {
  const memo = new Map<string, string>();
  const read = (token: string) => {
    let v = memo.get(token);
    if (v === undefined) {
      v = typeof document === "undefined" ? FALLBACK_COLOR : getComputedStyle(document.documentElement).getPropertyValue(token).trim() || FALLBACK_COLOR;
      memo.set(token, v);
    }
    return v;
  };
  return (folder) => read(folderColorToken(folder));
}
export function agentColor(): string {
  return folderColorResolver()(AGENT_ZONE);
}

/** Cómo se distingue una nota en pantalla: tuya, pedida a Ian o de Ian (zona `_ian/`). */
export type NoteTone = "mine" | "asked" | "ian";
export const NOTE_TONE_LABEL: Record<NoteTone, string> = { mine: "Tuya", asked: "Pedida", ian: "De Ian" };
export function noteTone(origin: string | undefined, path: string): NoteTone {
  if (isAgentPath(path) || origin === "agente") return "ian";
  return origin === "pedido" ? "asked" : "mine";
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
