import type { NoteOrigin } from "../types";

export const AGENT_ZONE = "_ian";

export const ORIGIN_META: Record<NoteOrigin, { label: string; short: string; dot: string; chip: string; description: string }> = {
  personal: {
    label: "Escrita por ti",
    short: "Tuya",
    dot: "bg-sky-300",
    chip: "bg-sky-400/10 border-sky-300/30 text-ink-sky",
    description: "Texto tuyo. Los agentes solo añaden al final o dentro del bloque de Ian.",
  },
  pedido: {
    label: "Pedida a un agente",
    short: "Pedida",
    dot: "bg-amber-300",
    chip: "bg-amber-400/10 border-amber-300/30 text-ink-amber",
    description: "La escribió un agente porque se lo pediste en el chat.",
  },
  agente: {
    label: "Generada por Ian",
    short: "Ian",
    dot: "bg-violet-300",
    chip: "bg-violet-400/10 border-violet-300/30 text-ink-indigo",
    description: "Contenido automático (índices, resúmenes, memoria, registros). Vive en la zona de Ian.",
  },
};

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

/** Split note content into the user's text and Ian's managed blocks (`%% ian:<id> %%`). */
export function splitManagedBlocks(content: string): { human: string; blocks: Record<string, string> } {
  const blocks: Record<string, string> = {};
  const human = (content || "").replace(
    /\n*%% ian:([a-z0-9_-]+) %%\n([\s\S]*?)\n%% \/ian:\1 %%\n?/g,
    (_m, id: string, inner: string) => {
      blocks[id] = inner
        .split("\n")
        .filter((ln) => !/^>\s*\[!ian\]/.test(ln))
        .map((ln) => ln.replace(/^>\s?/, ""))
        .join("\n")
        .trim();
      return "\n";
    },
  );
  return { human: human.trimEnd(), blocks };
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
