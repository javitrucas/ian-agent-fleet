/** Texto humano para «Sistema»: nombres de herramientas, orígenes, resúmenes de aprobaciones y fechas. */
import { fmtDayTime, fmtRelative } from "../../utils/format";

/** Nombre humano de una herramienta, en infinitivo («Enviar un correo»). */
const TOOL_TITLE: Record<string, string> = {
  create_event: "Crear un evento",
  update_event: "Mover o editar un evento",
  quick_reschedule: "Reprogramar un evento",
  delete_event: "Borrar un evento",
  move_events_to_calendar: "Mover eventos de calendario",
  set_current_location: "Cambiar tu ubicación",
  create_reminder: "Crear un recordatorio",
  complete_reminder: "Completar un recordatorio",
  send_email: "Enviar un correo",
  create_note: "Crear una nota",
  upsert_note: "Escribir una nota",
  append_or_edit_note: "Editar una nota",
  append_daily_note: "Añadir a la nota del día",
  attach_media_to_note: "Adjuntar a una nota",
  organize_or_move_note: "Mover una nota",
  link_notes: "Enlazar notas",
  run_vault_gardening: "Ordenar el vault",
  delete_note: "Borrar una nota",
  save_gym_note: "Guardar una nota de gimnasio",
  add_expense: "Apuntar un gasto",
  correct_expense: "Corregir un gasto",
  save_preference: "Guardar una preferencia",
  save_fact_memory: "Guardar un dato en la memoria",
  guardar: "Guardar en la memoria",
  supersede_preference: "Sustituir una preferencia",
  invalidate_memory: "Olvidar un dato",
  create_playlist: "Crear una lista de Spotify",
  add_tracks_to_playlist: "Añadir canciones a una lista",
  create_activity: "Publicar una actividad en Strava",
  create_schedule: "Crear una tarea programada",
  update_schedule: "Editar una tarea programada",
  run_schedule_now: "Lanzar una tarea programada",
  delete_schedule: "Borrar una tarea programada",
  set_agent_model: "Cambiar el modelo de un agente",
  save_feature_proposal: "Guardar una propuesta",
  run_antigravity_task: "Lanzar una tarea de código",
  cancel_engineering_task: "Cancelar una tarea de código",
  continue_engineering_task: "Continuar una tarea de código",
  publish_engineering_task: "Publicar una tarea de código",
  start_engineering_task: "Empezar una tarea de código",
  merge_engineering_task: "Fusionar una tarea de código",
  discard_engineering_task: "Descartar una tarea de código",
};

export function humanize(name: string): string {
  const s = name.replace(/^tool:/, "").replace(/[_-]+/g, " ").trim();
  return s ? s.charAt(0).toUpperCase() + s.slice(1) : name;
}

export function toolTitle(name: string): string {
  const key = name.replace(/^tool:/, "");
  return TOOL_TITLE[key] ?? humanize(key);
}

/** Origen de un contenido leído de fuera, dicho en llano (`read_email` → «un correo»). */
export function sourceLabel(tool: string): string {
  const t = tool.trim();
  if (t === "read_email") return "un correo que Ian leyó";
  if (t === "search_emails") return "una búsqueda de correo";
  if (t === "read_web_page") return "una página web";
  if (t === "web_search" || t === "web_search_news") return "una búsqueda web";
  if (t.startsWith("browser")) return "el navegador de Elias";
  if (t.startsWith("mcp__") || t.startsWith("mcp_")) return "una herramienta MCP";
  return humanize(t) || "contenido externo";
}

export interface ParsedApproval {
  /** Frase principal, sin la nota de procedencia. */
  headline: string;
  /** Herramientas/orígenes que se leyeron antes de proponer la acción (solo en las de «contenido externo»). */
  sources: string[];
  /** Valores del argumento que aparecen en lo leído de fuera y de dónde salieron. */
  suspects: Array<{ token: string; source: string }>;
  /** `true` si la acción es una confirmación por haber leído contenido externo. */
  tainted: boolean;
  /** Herramienta y argumentos legibles cuando el resumen es «`herramienta` {json}». */
  tool: string;
  args: Array<[string, string]>;
}

const ARG_LABEL: Record<string, string> = {
  to: "Para",
  subject: "Asunto",
  body: "Mensaje",
  title: "Título",
  summary: "Título",
  start: "Empieza",
  end: "Termina",
  event_id: "Evento",
  relative_path: "Ruta",
  path: "Ruta",
  importe: "Importe",
  concepto: "Concepto",
  categoria: "Categoría",
  model_id: "Modelo",
  agent_id: "Agente",
  schedule_id: "Tarea",
};

function argValue(v: unknown): string {
  const t = typeof v === "string" ? v : JSON.stringify(v);
  return t.length > 160 ? `${t.slice(0, 159)}…` : t;
}

const PROV_RE = /\s*🔎 Ojo: aparece en lo leído de fuera:\s*([\s\S]*?)\.?\s*$/;
const SUSPECT_RE = /`([^`]+)`\s*\(de ([^)]+)\)/g;
const TAINT_RE = /^⚠️\s*Tras leer contenido externo \(([^)]*)\),\s*un agente quiere ejecutar\s*/;

/** Separa el resumen de una aprobación en frase principal, orígenes y argumentos sospechosos. */
export function parseApproval(summary: string): ParsedApproval {
  let text = summary || "";
  const suspects: ParsedApproval["suspects"] = [];
  const prov = PROV_RE.exec(text);
  if (prov) {
    text = text.slice(0, prov.index);
    for (const m of prov[1].matchAll(SUSPECT_RE)) suspects.push({ token: m[1], source: m[2].trim() });
  }
  let sources: string[] = [];
  let tainted = false;
  const taint = TAINT_RE.exec(text);
  if (taint) {
    tainted = true;
    sources = taint[1].split(",").map((s) => s.trim()).filter(Boolean);
    text = text.slice(taint[0].length);
  }
  let headline = text.trim();
  let tool = "";
  let args: Array<[string, string]> = [];
  const m = /^`([^`]+)`\s*(\{[\s\S]*\})$/.exec(headline);
  if (m) {
    try {
      const obj = JSON.parse(m[2]) as Record<string, unknown>;
      if (obj && typeof obj === "object" && !Array.isArray(obj)) {
        tool = m[1];
        args = Object.entries(obj)
          .filter(([, v]) => v !== null && v !== "" && v !== undefined)
          .map(([k, v]) => [ARG_LABEL[k] ?? k, argValue(v)] as [string, string]);
        headline = "";
      }
    } catch {
      /* resumen truncado: se deja el texto tal cual */
    }
  }
  headline = headline.replace(/`([^`]+)`/g, "$1");
  return { headline, sources, suspects, tainted, tool, args };
}

/** Tipo de acción de una aprobación → título humano. */
export function approvalTitle(actionType: string): string {
  const FIXED: Record<string, string> = {
    delete_event: "Borrar un evento",
    update_event: "Mover o editar un evento",
    force_overlap: "Se solapa con otro evento",
  };
  return FIXED[actionType] ?? (actionType.startsWith("tool:") ? toolTitle(actionType) : "Acción pendiente");
}

/** Resumen corto de los argumentos de una acción registrada (JSON en texto). */
export function argsSummary(argsJson: string): string {
  let args: unknown;
  try {
    args = JSON.parse(argsJson);
  } catch {
    return "";
  }
  if (!args || typeof args !== "object") return "";
  const o = args as Record<string, unknown>;
  const keys = ["title", "summary", "titulo", "concepto", "subject", "to", "relative_path", "path", "event_id", "name", "text", "key", "model_id"];
  const parts: string[] = [];
  for (const k of keys) {
    const v = o[k];
    if (typeof v === "string" && v.trim()) parts.push(v.trim());
    else if (typeof v === "number") parts.push(String(v));
    if (parts.length >= 2) break;
  }
  if (!parts.length) {
    for (const [k, v] of Object.entries(o)) {
      if (typeof v === "string" && v.trim() && k !== "calendar_id") {
        parts.push(v.trim());
        break;
      }
    }
  }
  const out = parts.join(" · ");
  return out.length > 110 ? `${out.slice(0, 109)}…` : out;
}

export function prettyJson(raw: string): string {
  try {
    return JSON.stringify(JSON.parse(raw), null, 2);
  } catch {
    return raw;
  }
}

export const VERDICT_LABEL: Record<string, string> = {
  allow: "Directa",
  grant: "Permiso permanente",
  confirm: "Con tu OK",
  confirm_taint: "Con tu OK · contenido externo",
  deny: "Denegada",
};

export const ACTION_STATUS_LABEL: Record<string, string> = {
  done: "Hecha",
  undone: "Deshecha",
  undo_failed: "No se pudo deshacer",
  pending: "Esperando tu OK",
  cancelled: "Cancelada",
  error: "Con error",
};

export const TOPIC_LABELS: Record<string, string> = {
  correo: "Correo",
  viajes: "Viajes",
  clima: "Clima",
  entrenos: "Entrenos",
  recordatorios: "Recordatorios",
  agenda: "Agenda",
  gastos: "Gastos",
  ubicacion: "Ubicación",
  diario: "Diario",
  jardineria: "Jardinería",
  tareas: "Tareas programadas",
  schedule: "Tareas programadas",
  compromisos: "Compromisos",
  digest: "Resúmenes",
};
export function topicLabel(topic: string): string {
  return TOPIC_LABELS[topic] ?? humanize(topic || "otros");
}

export const URGENCY_INFO: Record<1 | 2 | 3 | 4, { name: string; rule: string }> = {
  1: { name: "Crítico", rule: "Suena al momento, incluso en silencio y sin tope diario." },
  2: { name: "Importante", rule: "Suena al momento salvo en horas de silencio; entonces espera a que acaben." },
  3: { name: "Normal", rule: "Va al siguiente resumen del día." },
  4: { name: "Informativo", rule: "Solo aparece en el buzón, sin avisar." },
};

/** Fecha en la zona del usuario; `tz` viene de la API. */
export function whenText(iso: string | null | undefined, tz?: string): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso.slice(0, 16);
  try {
    return fmtDayTime(d, tz);
  } catch {
    return fmtDayTime(d);
  }
}

export function agoText(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "" : fmtRelative(d);
}

/** «en 3 d», «en 2 h», «caducado». */
export function untilText(iso: string): string {
  const ms = new Date(iso).getTime() - Date.now();
  if (Number.isNaN(ms)) return "";
  if (ms <= 0) return "caducado";
  const min = ms / 60000;
  if (min < 60) return `en ${Math.max(1, Math.round(min))} min`;
  if (min < 60 * 36) return `en ${Math.round(min / 60)} h`;
  return `en ${Math.round(min / 1440)} d`;
}

export function secondsText(s: number | null | undefined): string {
  if (s === null || s === undefined) return "—";
  if (s < 90) return `${Math.round(s)} s`;
  if (s < 5400) return `${Math.round(s / 60)} min`;
  return `${(s / 3600).toFixed(1).replace(".", ",")} h`;
}

export function elapsedText(ms: number): string {
  const s = Math.max(0, Math.round(ms / 1000));
  if (s < 60) return `${s} s`;
  if (s < 3600) return `${Math.floor(s / 60)} min ${s % 60 ? `${s % 60} s` : ""}`.trim();
  return `${Math.floor(s / 3600)} h ${Math.floor((s % 3600) / 60)} min`;
}

/** Hora «HH:MM» → minutos desde medianoche. */
export function hhmmToMin(t: string): number {
  const [h, m] = t.split(":");
  return (Number(h) || 0) * 60 + (Number(m) || 0);
}
