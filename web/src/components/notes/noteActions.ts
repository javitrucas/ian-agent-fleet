import { isAgentPath } from "../../utils/notes";

/** Evento global: una nota cambió de ruta (renombrada o movida). `detail` = { from, to }. */
export const NOTE_MOVED_EVENT = "ian:note-moved";

export interface NoteMovedDetail {
  from: string;
  to: string;
}

/** `_ian/Skills/` son instrucciones para Ian: solo las edita Javi a mano en Obsidian. */
export function isSkillsPath(path: string): boolean {
  return /^_ian\/skills(\/|$)/i.test(path);
}

export const SKILLS_BLOCK_MESSAGE =
  "Las skills (_ian/Skills/) son instrucciones para Ian: solo las editas tú a mano en Obsidian. Desde aquí no se restauran, renombran ni mueven.";

export type NoteActionResult<T> = { ok: true; data: T } | { ok: false; status: number; message: string };

/** POST JSON a un endpoint de notas; devuelve el mensaje claro del servidor (`detail`) si falla. */
export async function postNoteAction<T = Record<string, unknown>>(url: string, body: unknown): Promise<NoteActionResult<T>> {
  try {
    const res = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const payload = await res.json().catch(() => null);
    if (!res.ok) {
      const detail = payload && typeof payload.detail === "string" ? payload.detail : "";
      return { ok: false, status: res.status, message: friendlyError(res.status, detail) };
    }
    return { ok: true, data: payload as T };
  } catch {
    return { ok: false, status: 0, message: "No se pudo conectar con el servidor. Inténtalo de nuevo." };
  }
}

function friendlyError(status: number, detail: string): string {
  if (status === 409) return detail || "Ya existe una nota con ese nombre en esa carpeta. Elige otro nombre.";
  if (status === 403) return "El servidor ha bloqueado la petición (origen no permitido).";
  if (status === 404) return "La nota ya no existe: puede que se haya movido o borrado fuera.";
  return detail || "No se pudo completar la acción.";
}

/** Carpetas existentes a las que se puede mover una nota: misma zona (tuya / de Ian), sin Skills ni la raíz de `_ian`. */
export function movableFolders(folders: string[], notePath: string): string[] {
  const inIan = isAgentPath(notePath);
  const current = notePath.includes("/") ? notePath.slice(0, notePath.lastIndexOf("/")) : "";
  return folders.filter((f) => {
    if (!f || f === current || f.startsWith(".") || f.split("/").some((p) => p.startsWith("."))) return false;
    if (f.startsWith("_") && !isAgentPath(f)) return false; // _templates, _assets…
    if (f === "_ian" || isSkillsPath(`${f}/x`)) return false;
    return inIan ? isAgentPath(f) : !isAgentPath(f);
  });
}
