import React, { useCallback, useEffect, useMemo, useState } from "react";
import { AlarmClock, ChevronDown, ChevronUp, Pencil, Play, Plus, Send, Trash2, X } from "lucide-react";
import { DrawerShell } from "./uiMotion";
import { Button, DrawerHeader, EmptyState, IconButton } from "./ui/kit";
import { AgentAvatar, SCHEDULE_AGENTS as AGENTS, SCHEDULE_AGENT_BY_ID as AGENT_BY_ID } from "./schedules/AgentAvatar";
import { fmtDayTime, fmtTime, plural } from "../utils/format";
import type {
  AgentSchedule,
  ScheduleInput,
  ScheduleKind,
  SchedulePreviewResponse,
  ScheduleRun,
  ScheduleRunStatus,
  SchedulesListResponse,
} from "../types/schedules";

interface SchedulesPanelProps {
  /** Si es false el panel se queda en reposo (no carga ni sondea). Por defecto, siempre activo. */
  open?: boolean;
  /** Sin `onClose` la cabecera no pinta la X (p. ej. dentro de una ventana flotante). */
  onClose?: () => void;
  /** Opcional: si la web usa token Bearer en vez de la cookie de sesión. */
  authToken?: string;
  /** Pinta la cabecera propia (título, «Nueva», actualizar). Por defecto sí. */
  showHeader?: boolean;
}

interface SchedulesDrawerProps {
  open: boolean;
  onClose: () => void;
  authToken?: string;
}

/** Agente → tono de sección (Juguete colorea cada tarea con el color de su agente). */
const AGENT_TONE: Record<string, string> = { orchestrator: "amber", graphics: "rose", browser: "sky", engineer: "indigo" };

const FOCUS = "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70";

type Preset = "once" | "daily" | "weekdays" | "weekly" | "interval" | "cron";
/** Opciones visibles; «cron» queda detrás de «Avanzado (cron)». */
const PRESETS: Array<{ id: Preset; label: string }> = [
  { id: "once", label: "Una vez" },
  { id: "daily", label: "Cada día" },
  { id: "weekdays", label: "Laborables" },
  { id: "weekly", label: "Semanal" },
  { id: "interval", label: "Cada cierto tiempo" },
];
const DAY_CHIPS = ["L", "M", "X", "J", "V", "S", "D"];
const DAY_TITLES = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"];

const EXAMPLES: Array<{ label: string; name: string; prompt: string; agent: string; preset: Preset; time: string; days?: number[] }> = [
  {
    label: "Resumen de la mañana",
    name: "Resumen de la mañana",
    prompt:
      "Hazme el resumen de la mañana: tiempo de hoy en mi ciudad, agenda de hoy, recuperación y sueño de Garmin si hay datos, y correos importantes sin leer. Breve, en viñetas.",
    agent: "orchestrator",
    preset: "daily",
    time: "08:30",
  },
  {
    label: "Resumen semanal de gastos",
    name: "Resumen semanal de gastos",
    prompt: "Resume mis gastos de esta semana por categoría, compáralos con la anterior y avísame de cualquier cargo raro.",
    agent: "orchestrator",
    preset: "weekly",
    time: "20:00",
    days: [6],
  },
  {
    label: "Revisar vuelos a …",
    name: "Vuelos a Lisboa",
    prompt: "Busca vuelos baratos Madrid → Lisboa para el próximo fin de semana largo y dime los 3 mejores precios y horarios.",
    agent: "browser",
    preset: "daily",
    time: "09:00",
  },
];

const STATUS_META: Record<ScheduleRunStatus, { label: string; cls: string }> = {
  running: { label: "En curso", cls: "border-sky-400/30 text-ink-sky bg-sky-500/10" },
  ok: { label: "Correcta", cls: "border-emerald-400/30 text-ink-emerald bg-emerald-500/10" },
  error: { label: "Error", cls: "border-rose-400/30 text-ink-rose bg-rose-500/10" },
  confirmation_required: { label: "Pendiente de confirmar", cls: "border-amber-400/30 text-ink-amber bg-amber-500/10" },
  skipped: { label: "Omitida", cls: "border-line text-fg-2 bg-fg/5" },
};

interface FormState {
  id: string | null;
  name: string;
  prompt: string;
  agent: string;
  preset: Preset;
  time: string;
  days: number[];
  at: string; // datetime-local "YYYY-MM-DDTHH:MM"
  everyValue: number;
  everyUnit: "h" | "min";
  useWindow: boolean;
  windowStart: string;
  windowEnd: string;
  cron: string;
  deliverTelegram: boolean;
  /** Built-in automation (mail, travel, expenses…): only the timing can be edited. */
  system: boolean;
}

function pad(n: number): string {
  return String(n).padStart(2, "0");
}

function defaultAt(): string {
  const d = new Date(Date.now() + 60 * 60 * 1000);
  d.setMinutes(0, 0, 0);
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:00`;
}

function emptyForm(): FormState {
  return {
    id: null,
    name: "",
    prompt: "",
    agent: "orchestrator",
    preset: "daily",
    time: "08:30",
    days: [0, 2, 4],
    at: defaultAt(),
    everyValue: 2,
    everyUnit: "h",
    useWindow: true,
    windowStart: "08:00",
    windowEnd: "22:00",
    cron: "30 8 * * 1-5",
    deliverTelegram: true,
    system: false,
  };
}

function formFromSchedule(s: AgentSchedule): FormState {
  const base = emptyForm();
  const spec = s.spec || {};
  let preset: Preset = s.kind;
  if (s.kind === "weekly") {
    const days = [...(spec.weekdays || [])].sort().join(",");
    preset = days === "0,1,2,3,4" ? "weekdays" : "weekly";
  }
  const every = Number(spec.every_minutes || 120);
  return {
    ...base,
    id: s.id,
    name: s.name,
    system: s.action === "system",
    prompt: s.prompt,
    agent: s.agent,
    preset,
    time: spec.time || base.time,
    days: spec.weekdays && spec.weekdays.length ? spec.weekdays : base.days,
    at: spec.at ? spec.at.slice(0, 16) : base.at,
    everyValue: every % 60 === 0 ? every / 60 : every,
    everyUnit: every % 60 === 0 ? "h" : "min",
    useWindow: Boolean(spec.start),
    windowStart: spec.start || base.windowStart,
    windowEnd: spec.end || base.windowEnd,
    cron: spec.cron || base.cron,
    deliverTelegram: s.deliver_telegram,
  };
}

function presetKind(p: Preset): ScheduleKind {
  if (p === "weekdays") return "weekly";
  return p;
}

function ruleParams(f: FormState): Partial<ScheduleInput> {
  const kind = presetKind(f.preset);
  switch (f.preset) {
    case "once":
      return { kind, at: f.at };
    case "daily":
      return { kind, time: f.time };
    case "weekdays":
      return { kind, time: f.time, weekdays: [0, 1, 2, 3, 4] };
    case "weekly":
      return { kind, time: f.time, weekdays: [...f.days].sort() };
    case "interval": {
      const minutes = Math.round(Math.max(0, f.everyValue) * (f.everyUnit === "h" ? 60 : 1));
      return f.useWindow
        ? { kind, every_minutes: minutes, start: f.windowStart, end: f.windowEnd }
        : { kind, every_minutes: minutes };
    }
    case "cron":
      return { kind, cron: f.cron.trim() };
  }
}

/** "en 2 h · hoy 13:50", o "Atrasada · hoy 13:50" si ya debería haberse ejecutado. */
function nextRunInfo(iso: string | null, tz: string): { text: string; overdue: boolean } {
  if (!iso) return { text: "Sin próxima ejecución", overdue: false };
  const target = new Date(iso);
  if (Number.isNaN(target.getTime())) return { text: "—", overdue: false };
  const diffMin = Math.round((target.getTime() - Date.now()) / 60000);
  const overdue = diffMin < 0;
  let rel: string;
  if (overdue) rel = "Atrasada";
  else if (diffMin === 0) rel = "Ahora";
  else if (diffMin < 60) rel = `En ${diffMin} min`;
  else if (diffMin < 48 * 60) rel = `En ${Math.round(diffMin / 60)} h`;
  else rel = `En ${Math.round(diffMin / 1440)} días`;

  const dayKey = (d: Date) => d.toLocaleDateString("en-CA", { timeZone: tz });
  const today = new Date();
  const tomorrow = new Date(Date.now() + 86400000);
  const hhmm = fmtTime(target, tz);
  let day: string;
  if (dayKey(target) === dayKey(today)) day = `hoy ${hhmm}`;
  else if (dayKey(target) === dayKey(tomorrow)) day = `mañana ${hhmm}`;
  else day = fmtDayTime(target, tz);
  return { text: `${rel} · ${day}`, overdue };
}

function shortDate(iso: string | null | undefined, tz: string): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "—";
  return fmtDayTime(d, tz);
}

const inputBase =
  "drw-field min-h-[40px] rounded-xl bg-popover border border-line px-3 py-2 text-sm text-fg placeholder:text-fg-3 focus:outline-none focus:border-accent/50 focus-visible:ring-2 focus-visible:ring-accent/40";
const inputCls = `${inputBase} w-full`;

/** Interruptor pequeño con pista para lectores de pantalla. */
const Switch: React.FC<{ checked: boolean; label: string; disabled?: boolean; onChange: () => void }> = ({ checked, label, disabled, onChange }) => (
  <button
    type="button"
    role="switch"
    aria-checked={checked}
    aria-label={label}
    title={label}
    disabled={disabled}
    onClick={onChange}
    className={`pressable drw-switch relative w-11 h-10 shrink-0 flex items-center justify-center disabled:opacity-50 rounded-xl ${FOCUS}`}
  >
    <span aria-hidden="true" className={`drw-switch__track relative w-10 h-6 rounded-full border transition-colors ${checked ? "bg-accent border-accent" : "bg-fg/10 border-line-strong"}`}>
      <span className={`drw-switch__thumb absolute top-[3px] w-4 h-4 rounded-full bg-popover shadow transition-all ${checked ? "left-5" : "left-1"}`} />
    </span>
  </button>
);

/**
 * Contenido de «Tareas programadas», sin marco de cajón: lo monta `SchedulesDrawer` (superposición)
 * y podrá montarlo una ventana flotante. Solo depende de `/api/schedules`.
 */
export const SchedulesPanel: React.FC<SchedulesPanelProps> = ({ open = true, onClose, authToken, showHeader = true }) => {
  const [items, setItems] = useState<AgentSchedule[]>([]);
  const [timezone, setTimezone] = useState("Europe/Madrid");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [form, setForm] = useState<FormState | null>(null);
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [preview, setPreview] = useState<SchedulePreviewResponse | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [expanded, setExpanded] = useState<string | null>(null);
  const [runs, setRuns] = useState<Record<string, ScheduleRun[]>>({});
  const [busyId, setBusyId] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);

  const apiFetch = useCallback(
    async <T,>(url: string, init: RequestInit = {}): Promise<T> => {
      const headers = new Headers(init.headers);
      if (init.body) headers.set("Content-Type", "application/json");
      if (authToken) headers.set("Authorization", `Bearer ${authToken}`);
      const res = await fetch(url, { ...init, headers });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        const detail = (data as { detail?: unknown }).detail;
        throw new Error(typeof detail === "string" ? detail : `Error ${res.status}`);
      }
      return (await res.json()) as T;
    },
    [authToken],
  );

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await apiFetch<SchedulesListResponse>("/api/schedules");
      setItems(data.schedules);
      setTimezone(data.timezone || "Europe/Madrid");
    } catch (e) {
      setError(e instanceof Error ? e.message : "No se pudieron cargar las tareas programadas.");
    } finally {
      setLoading(false);
    }
  }, [apiFetch]);

  const loadRuns = useCallback(
    async (id: string) => {
      try {
        const data = await apiFetch<{ runs: ScheduleRun[] }>(`/api/schedules/${encodeURIComponent(id)}/runs?limit=15`);
        setRuns((prev) => ({ ...prev, [id]: data.runs }));
      } catch {
        setRuns((prev) => ({ ...prev, [id]: [] }));
      }
    },
    [apiFetch],
  );

  useEffect(() => {
    if (open) void load();
    else {
      setForm(null);
      setConfirmDelete(null);
    }
  }, [open, load]);

  // Poll while something is running so the status flips to OK without manual refresh.
  const anyRunning = items.some((s) => s.running);
  useEffect(() => {
    if (!open || !anyRunning) return;
    const t = window.setInterval(() => {
      void load();
      if (expanded) void loadRuns(expanded);
    }, 4000);
    return () => window.clearInterval(t);
  }, [open, anyRunning, load, loadRuns, expanded]);

  // Live preview of the rule being edited.
  const ruleKey = form ? JSON.stringify(ruleParams(form)) : "";
  useEffect(() => {
    if (!form) return;
    const rule = ruleParams(form);
    const ctrl = new AbortController();
    const timer = window.setTimeout(async () => {
      const qs = new URLSearchParams({ count: "3" });
      Object.entries(rule).forEach(([k, v]) => {
        if (v === undefined || v === "") return;
        qs.set(k, Array.isArray(v) ? v.join(",") : String(v));
      });
      try {
        const data = await apiFetch<SchedulePreviewResponse>(`/api/schedules/preview?${qs.toString()}`, {
          signal: ctrl.signal,
        });
        setPreview(data);
        setPreviewError(null);
      } catch (e) {
        if (ctrl.signal.aborted) return;
        setPreview(null);
        setPreviewError(e instanceof Error ? e.message : "Regla no válida.");
      }
    }, 300);
    return () => {
      ctrl.abort();
      window.clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ruleKey, apiFetch]);

  const patchForm = (patch: Partial<FormState>) => setForm((f) => (f ? { ...f, ...patch } : f));

  const save = async () => {
    if (!form) return;
    setSaving(true);
    setFormError(null);
    const payload: ScheduleInput = form.system
      ? ({ name: form.name.trim(), ...(ruleParams(form) as { kind: ScheduleKind }) } as ScheduleInput)
      : {
          name: form.name.trim(),
          prompt: form.prompt.trim(),
          agent: form.agent,
          deliver_telegram: form.deliverTelegram,
          ...(ruleParams(form) as { kind: ScheduleKind }),
        };
    try {
      if (form.id) {
        await apiFetch(`/api/schedules/${encodeURIComponent(form.id)}`, { method: "PATCH", body: JSON.stringify(payload) });
        setNote("Tarea actualizada.");
      } else {
        await apiFetch("/api/schedules", { method: "POST", body: JSON.stringify(payload) });
        setNote("Tarea creada.");
      }
      setForm(null);
      await load();
    } catch (e) {
      setFormError(e instanceof Error ? e.message : "No se pudo guardar.");
    } finally {
      setSaving(false);
    }
  };

  const toggleEnabled = async (s: AgentSchedule) => {
    setBusyId(s.id);
    try {
      await apiFetch(`/api/schedules/${encodeURIComponent(s.id)}`, {
        method: "PATCH",
        body: JSON.stringify({ enabled: !s.enabled }),
      });
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "No se pudo cambiar el estado.");
    } finally {
      setBusyId(null);
    }
  };

  const runNow = async (s: AgentSchedule) => {
    setBusyId(s.id);
    try {
      await apiFetch(`/api/schedules/${encodeURIComponent(s.id)}/run`, { method: "POST" });
      setNote(`«${s.name}» en marcha: el resultado llegará al Buzón${s.deliver_telegram ? " y a Telegram" : ""}.`);
      await load();
      if (expanded === s.id) await loadRuns(s.id);
    } catch (e) {
      setError(e instanceof Error ? e.message : "No se pudo ejecutar.");
    } finally {
      setBusyId(null);
    }
  };

  const remove = async (s: AgentSchedule) => {
    setBusyId(s.id);
    try {
      await apiFetch(`/api/schedules/${encodeURIComponent(s.id)}`, { method: "DELETE" });
      setConfirmDelete(null);
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "No se pudo borrar.");
    } finally {
      setBusyId(null);
    }
  };

  const toggleExpand = (id: string) => {
    if (expanded === id) {
      setExpanded(null);
      return;
    }
    setExpanded(id);
    void loadRuns(id);
  };

  const sorted = useMemo(
    () =>
      [...items].sort((a, b) => {
        if (a.enabled !== b.enabled) return a.enabled ? -1 : 1;
        return (a.next_run_at || "9999").localeCompare(b.next_run_at || "9999");
      }),
    [items],
  );

  const openEditor = (s: AgentSchedule | null) => {
    setForm(s ? formFromSchedule(s) : emptyForm());
    setFormError(null);
    setPreview(null);
    setConfirmDelete(null);
  };

  const renderForm = (f: FormState) => {
    const advanced = f.preset === "cron";
    return (
      <div className="drw-form space-y-4">
        <div className="flex items-center justify-between gap-2">
          <h3 className="text-sm font-semibold text-fg">{f.id ? "Editar tarea" : "Nueva tarea"}</h3>
          <IconButton label="Cancelar" onClick={() => setForm(null)}>
            <X className="w-4 h-4" aria-hidden="true" />
          </IconButton>
        </div>

        {!f.id && (
          <div className="flex flex-wrap gap-1.5">
            {EXAMPLES.map((ex) => (
              <button
                key={ex.label}
                type="button"
                onClick={() =>
                  patchForm({
                    name: ex.name,
                    prompt: ex.prompt,
                    agent: ex.agent,
                    preset: ex.preset,
                    time: ex.time,
                    ...(ex.days ? { days: ex.days } : {}),
                  })
                }
                className={`pressable drw-chip-btn min-h-[32px] px-3 py-1 rounded-full bg-fg/5 hover:bg-fg/10 border border-line text-xs text-fg-2 ${FOCUS}`}
              >
                {ex.label}
              </button>
            ))}
          </div>
        )}

        <label className="block space-y-1">
          <span className="text-xs text-fg-2">Nombre</span>
          <input
            className={inputCls}
            value={f.name}
            maxLength={80}
            placeholder="Resumen de la mañana"
            onChange={(e) => patchForm({ name: e.target.value })}
          />
        </label>

        <div className="space-y-2">
          <span id={`when-${f.id || "new"}`} className="text-xs text-fg-2">
            Cuándo
          </span>
          <div
            className="drw-presets grid grid-cols-2 sm:grid-cols-5 gap-1 p-1 rounded-xl bg-surface border border-line"
            role="radiogroup"
            aria-labelledby={`when-${f.id || "new"}`}
          >
            {PRESETS.map((p) => (
              <button
                key={p.id}
                type="button"
                role="radio"
                aria-checked={f.preset === p.id}
                onClick={() => patchForm({ preset: p.id })}
                className={`pressable drw-preset min-h-[36px] px-2 py-1.5 rounded-[10px] text-xs font-medium transition-colors ${FOCUS} ${
                  f.preset === p.id ? "bg-accent/18 text-fg border border-accent/35" : "text-fg-2 hover:text-fg border border-transparent"
                }`}
              >
                {p.label}
              </button>
            ))}
          </div>

          {f.preset === "once" && (
            <input type="datetime-local" className={inputCls} value={f.at} onChange={(e) => patchForm({ at: e.target.value })} />
          )}

          {(f.preset === "daily" || f.preset === "weekdays" || f.preset === "weekly") && (
            <div className="flex flex-wrap items-center gap-2">
              <label className="flex items-center gap-2 text-xs text-fg-2">
                A las
                <input type="time" className={`${inputBase} w-32`} value={f.time} onChange={(e) => patchForm({ time: e.target.value })} />
              </label>
              {f.preset === "weekly" && (
                <div className="flex gap-1" role="group" aria-label="Días de la semana">
                  {DAY_CHIPS.map((d, i) => {
                    const on = f.days.includes(i);
                    return (
                      <button
                        key={d}
                        type="button"
                        title={DAY_TITLES[i]}
                        aria-label={DAY_TITLES[i]}
                        aria-pressed={on}
                        onClick={() => patchForm({ days: on ? f.days.filter((x) => x !== i) : [...f.days, i] })}
                        className={`pressable drw-day w-9 h-9 rounded-full text-xs font-medium border transition-colors ${FOCUS} ${
                          on ? "bg-accent/20 text-fg border-accent/45" : "bg-fg/[0.03] text-fg-2 border-line"
                        }`}
                      >
                        {d}
                      </button>
                    );
                  })}
                </div>
              )}
            </div>
          )}

          {f.preset === "interval" && (
            <div className="space-y-2">
              <div className="flex items-center gap-2 text-xs text-fg-2">
                <span>Cada</span>
                <input
                  type="number"
                  min={1}
                  inputMode="numeric"
                  aria-label={f.everyUnit === "h" ? "Número de horas" : "Número de minutos"}
                  className={`${inputBase} w-20 font-mono-tabular`}
                  value={f.everyValue}
                  onChange={(e) => patchForm({ everyValue: Number(e.target.value) || 0 })}
                />
                <select
                  aria-label="Unidad"
                  className={`${inputBase} w-auto`}
                  value={f.everyUnit}
                  onChange={(e) => patchForm({ everyUnit: e.target.value as "h" | "min" })}
                >
                  <option value="h">{f.everyValue === 1 ? "hora" : "horas"}</option>
                  <option value="min">{f.everyValue === 1 ? "minuto" : "minutos"}</option>
                </select>
              </div>
              <div className="flex flex-wrap items-center gap-2 text-xs text-fg-2">
                <label className="flex items-center gap-2 min-h-[40px]">
                  <input
                    type="checkbox"
                    className="w-4 h-4 accent-[var(--accent-amber)]"
                    checked={f.useWindow}
                    onChange={(e) => patchForm({ useWindow: e.target.checked })}
                  />
                  Solo entre
                </label>
                <input
                  type="time"
                  aria-label="Desde"
                  disabled={!f.useWindow}
                  className={`${inputBase} w-28 disabled:opacity-40`}
                  value={f.windowStart}
                  onChange={(e) => patchForm({ windowStart: e.target.value })}
                />
                y
                <input
                  type="time"
                  aria-label="Hasta"
                  disabled={!f.useWindow}
                  className={`${inputBase} w-28 disabled:opacity-40`}
                  value={f.windowEnd}
                  onChange={(e) => patchForm({ windowEnd: e.target.value })}
                />
              </div>
            </div>
          )}

          <button
            type="button"
            aria-expanded={advanced}
            onClick={() => patchForm({ preset: advanced ? "daily" : "cron" })}
            className={`pressable inline-flex items-center gap-1 min-h-[32px] px-1 text-xs text-fg-2 hover:text-fg rounded-lg ${FOCUS}`}
          >
            {advanced ? <ChevronUp className="w-3.5 h-3.5" aria-hidden="true" /> : <ChevronDown className="w-3.5 h-3.5" aria-hidden="true" />}
            Avanzado (cron)
          </button>

          {advanced && (
            <div className="space-y-1">
              <input
                className={`${inputCls} font-mono-tabular`}
                aria-label="Expresión cron"
                value={f.cron}
                placeholder="30 8 * * 1-5"
                onChange={(e) => patchForm({ cron: e.target.value })}
              />
              <p className="text-[11px] text-fg-3">minuto · hora · día del mes · mes · día de la semana (1 = lunes, 0 o 7 = domingo)</p>
            </div>
          )}

          <div className="drw-preview rounded-xl bg-well border border-line px-3 py-2 text-xs" aria-live="polite">
            {previewError ? (
              <span className="text-ink-rose">{previewError}</span>
            ) : preview ? (
              <div className="space-y-1">
                <p className="text-fg">{preview.description}</p>
                <p className="text-fg-2">
                  {preview.next_runs.length ? `Próximas: ${preview.next_runs.map((r) => r.label).join(" · ")}` : "Sin ejecuciones futuras"}
                </p>
              </div>
            ) : (
              <span className="text-fg-3">Calculando próximas ejecuciones…</span>
            )}
          </div>
        </div>

        {f.system ? (
          <div className="text-xs text-fg-2 bg-fg/[0.03] border border-line rounded-xl px-3 py-2">
            <span className="text-[11px] font-semibold text-ink-amber block mb-0.5">Automática de Ian · solo se puede cambiar cuándo</span>
            {f.prompt}
          </div>
        ) : (
          <>
            <label className="block space-y-1">
              <span className="text-xs text-fg-2">Quién la hace</span>
              <div className="flex items-center gap-2">
                <AgentAvatar agent={f.agent} size={36} />
                <select className={`${inputCls} flex-1`} value={f.agent} onChange={(e) => patchForm({ agent: e.target.value })}>
                  {AGENTS.map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.name} · {a.role}
                    </option>
                  ))}
                </select>
              </div>
            </label>

            <label className="block space-y-1">
              <span className="text-xs text-fg-2">Qué debe hacer</span>
              <textarea
                className={`${inputCls} min-h-[96px] resize-y`}
                value={f.prompt}
                maxLength={4000}
                placeholder="Hazme el resumen de la mañana: tiempo, agenda y correos importantes."
                onChange={(e) => patchForm({ prompt: e.target.value })}
              />
            </label>

            <button
              type="button"
              role="switch"
              aria-checked={f.deliverTelegram}
              onClick={() => patchForm({ deliverTelegram: !f.deliverTelegram })}
              className={`pressable drw-toggle-row w-full min-h-[44px] flex items-center justify-between gap-2 px-3 py-2 rounded-xl border text-sm transition-colors ${FOCUS} ${
                f.deliverTelegram ? "bg-accent/10 border-accent/30 text-fg" : "bg-fg/[0.02] border-line text-fg-2"
              }`}
            >
              <span className="flex items-center gap-2 text-left">
                <Send className="w-4 h-4 shrink-0" aria-hidden="true" />
                Enviar también a Telegram (siempre llega al Buzón)
              </span>
              <span className={`text-xs shrink-0 ${f.deliverTelegram ? "text-ink-emerald" : "text-fg-3"}`}>
                {f.deliverTelegram ? "Activado" : "Desactivado"}
              </span>
            </button>
          </>
        )}

        {formError && <p role="alert" data-kind="error" className="drw-note text-xs text-ink-rose bg-rose-500/10 border border-rose-400/25 rounded-xl px-3 py-2">{formError}</p>}

        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={() => setForm(null)}>
            Cancelar
          </Button>
          <Button variant="primary" disabled={saving || !f.name.trim() || !f.prompt.trim()} onClick={() => void save()}>
            {saving ? "Guardando…" : f.id ? "Guardar cambios" : "Crear tarea"}
          </Button>
        </div>
      </div>
    );
  };

  const activeCount = items.filter((s) => s.enabled).length;
  const errorCount = items.filter((s) => s.enabled && s.last_status === "error").length;
  const nextUp = useMemo(() => {
    const upcoming = items.filter((s) => s.enabled && s.next_run_at).sort((a, b) => (a.next_run_at || "").localeCompare(b.next_run_at || ""));
    return upcoming[0] || null;
  }, [items]);

  return (
    <div className="drw-panel flex-1 min-h-0 flex flex-col" data-drawer="schedules">
      {showHeader && (
        <DrawerHeader
          id="schedules-drawer-title"
          icon={AlarmClock}
          tint="cyan"
          title="Tareas programadas"
          subtitle={`Lo que Ian y su equipo hacen solos · ${plural(activeCount, "activa", "activas")}`}
          actions={
            !form || form.id ? (
              <Button size="sm" variant="primary" icon={Plus} aria-label="Nueva tarea" title="Nueva tarea" onClick={() => openEditor(null)}>
                <span className="hidden sm:inline">Nueva</span>
              </Button>
            ) : undefined
          }
          onRefresh={() => void load()}
          refreshing={loading}
          onClose={onClose}
          popout="schedules"
        />
      )}

      <div className="drw-body flex-1 overflow-y-auto px-4 sm:px-6 py-5 space-y-3">
        {!showHeader && (!form || form.id) && (
          <div className="flex justify-end">
            <Button size="sm" variant="primary" icon={Plus} onClick={() => openEditor(null)}>
              Nueva tarea
            </Button>
          </div>
        )}
        {error && (
          <p role="alert" data-kind="error" className="drw-note text-xs text-ink-rose bg-rose-500/10 border border-rose-400/25 rounded-xl px-3 py-2">
            {error}
          </p>
        )}
        {note && !form && (
          <button
            type="button"
            data-kind="ok"
            onClick={() => setNote(null)}
            className="drw-note w-full text-left text-xs text-ink-emerald bg-emerald-500/10 border border-emerald-400/20 rounded-xl px-3 py-2"
          >
            {note}
          </button>
        )}

        {items.length > 0 && (
          <div className="drw-stats drw-sumbar grid grid-cols-3 gap-2 sm:gap-3" role="group" aria-label="Resumen de tareas">
            <div className="drw-stat" data-tone="emerald">
              <span className="drw-stat__label">Activas</span>
              <span className="drw-stat__value font-mono-tabular">
                {activeCount}
                <span className="drw-stat__of"> de {items.length}</span>
              </span>
            </div>
            <div className="drw-stat" data-tone="sky">
              <span className="drw-stat__label">Próxima</span>
              <span className="drw-stat__value drw-stat__value--text" title={nextUp ? nextUp.name : undefined}>
                {nextUp ? nextRunInfo(nextUp.next_run_at, timezone).text.split(" · ")[0] : "—"}
              </span>
              {nextUp && <span className="drw-stat__hint truncate">{nextUp.name}</span>}
            </div>
            <div className="drw-stat" data-tone={errorCount > 0 ? "rose" : "amber"}>
              <span className="drw-stat__label">Con error</span>
              <span className="drw-stat__value font-mono-tabular">{errorCount}</span>
              <span className="drw-stat__hint truncate">{errorCount > 0 ? "en su última ejecución" : "todo en orden"}</span>
            </div>
          </div>
        )}

        {form && !form.id && (
          <div className="drw-card drw-card--form rounded-2xl bg-surface border border-accent/30 p-4" data-tone="amber">
            {renderForm(form)}
          </div>
        )}

        {!loading && sorted.length === 0 && !form && (
          <div className="drw-card rounded-2xl bg-surface border border-line">
            <EmptyState
              icon={AlarmClock}
              title="Aún no hay tareas programadas."
              hint="Crea una aquí o pídeselo a Ian: «todos los días a las 8 hazme el resumen de la mañana»."
            />
          </div>
        )}

        {sorted.map((s) => {
          const agent = AGENT_BY_ID[s.agent];
          const isOpen = expanded === s.id;
          const busy = busyId === s.id;
          const lastMeta = s.last_status ? STATUS_META[s.last_status] : null;
          const editing = form?.id === s.id;
          const next = nextRunInfo(s.next_run_at, timezone);
          const tone = AGENT_TONE[s.agent] || "amber";

          if (editing && form) {
            return (
              <div key={s.id} className="drw-card drw-card--form rounded-2xl border border-accent/30 bg-surface p-4" data-tone={tone}>
                {renderForm(form)}
              </div>
            );
          }

          return (
            <div
              key={s.id}
              data-tone={tone}
              data-enabled={s.enabled}
              className={`drw-card drw-task rounded-2xl border transition-colors ${s.enabled ? "bg-surface border-line" : "bg-fg/[0.015] border-line opacity-70"}`}
            >
              <div className="p-3 sm:p-4 flex items-start gap-3">
                <span className="drw-avatar shrink-0" data-agent={s.agent}>
                  <AgentAvatar agent={s.agent} name={s.agent_name} />
                </span>
                <div className="min-w-0 flex-1 space-y-1">
                  <div className="flex items-center gap-2 flex-wrap">
                    <h3 className="text-sm font-medium text-fg truncate">{s.name}</h3>
                    <span className="text-[11px] text-fg-3">{agent ? agent.name : s.agent_name}</span>
                    {s.action === "system" && (
                      <span className="drw-pill text-[11px] px-1.5 py-0.5 rounded-md border border-line text-fg-2 bg-fg/5">Automática</span>
                    )}
                    {s.running && (
                      <span className="drw-pill text-[11px] px-1.5 py-0.5 rounded-md border border-sky-400/30 text-ink-sky bg-sky-500/10 animate-pulse">
                        Ejecutando…
                      </span>
                    )}
                  </div>
                  <p className="text-xs text-fg-2">{s.description}</p>
                  <p className={`drw-next text-xs ${!s.enabled ? "text-fg-3" : next.overdue && !s.running ? "text-ink-amber" : "text-fg-2"}`}>
                    {s.enabled ? (s.running ? "Ejecutándose ahora" : next.text) : "En pausa"}
                  </p>
                  {lastMeta && (
                    <p className="text-[11px] text-fg-3 flex items-center gap-1.5 min-w-0">
                      <span className={`drw-pill px-1.5 py-0.5 rounded-md border text-[11px] shrink-0 ${lastMeta.cls}`}>{lastMeta.label}</span>
                      <span className="truncate">
                        {shortDate(s.last_run_at, timezone)}
                        {s.last_summary ? ` · ${s.last_summary}` : ""}
                      </span>
                    </p>
                  )}
                </div>
                <Switch
                  checked={s.enabled}
                  label={s.enabled ? `Pausar «${s.name}»` : `Activar «${s.name}»`}
                  disabled={busy}
                  onChange={() => void toggleEnabled(s)}
                />
              </div>

              <div className="drw-actions px-3 sm:px-4 pb-3 flex items-center gap-1.5 flex-wrap">
                <Button size="sm" icon={Play} disabled={busy || s.running} onClick={() => void runNow(s)}>
                  Ejecutar ahora
                </Button>
                <Button size="sm" icon={Pencil} onClick={() => openEditor(s)}>
                  Editar
                </Button>
                {confirmDelete === s.id ? (
                  <>
                    <Button size="sm" variant="danger" disabled={busy} onClick={() => void remove(s)}>
                      Sí, borrar
                    </Button>
                    <Button size="sm" variant="ghost" onClick={() => setConfirmDelete(null)}>
                      No
                    </Button>
                  </>
                ) : s.action === "system" ? null : (
                  <IconButton label={`Borrar «${s.name}»`} onClick={() => setConfirmDelete(s.id)}>
                    <Trash2 className="w-4 h-4" aria-hidden="true" />
                  </IconButton>
                )}
                <button
                  type="button"
                  onClick={() => toggleExpand(s.id)}
                  aria-expanded={isOpen}
                  className={`pressable drw-link-btn ml-auto min-h-[40px] px-2 rounded-lg text-xs text-fg-2 hover:text-fg flex items-center gap-1 ${FOCUS}`}
                >
                  Historial ({s.run_count})
                  {isOpen ? <ChevronUp className="w-3.5 h-3.5" aria-hidden="true" /> : <ChevronDown className="w-3.5 h-3.5" aria-hidden="true" />}
                </button>
              </div>

              {isOpen && (
                <div className="drw-history border-t border-line px-3 sm:px-4 py-3 space-y-2">
                  {!runs[s.id] ? (
                    <p className="text-xs text-fg-3">Cargando…</p>
                  ) : runs[s.id].length === 0 ? (
                    <p className="text-xs text-fg-3">Sin ejecuciones todavía.</p>
                  ) : (
                    runs[s.id].map((r) => {
                      const meta = STATUS_META[r.status] || STATUS_META.error;
                      return (
                        <details key={r.id} className="drw-run rounded-xl bg-fg/[0.02] border border-line px-3 py-2 group">
                          <summary className="flex items-center gap-2 cursor-pointer list-none text-xs min-h-[28px]">
                            <span className={`drw-pill px-1.5 py-0.5 rounded-md border text-[11px] shrink-0 ${meta.cls}`}>{meta.label}</span>
                            <span className="text-fg-2 shrink-0">{shortDate(r.started_at, timezone)}</span>
                            {r.trigger === "manual" && <span className="text-[11px] text-fg-3 shrink-0">a mano</span>}
                            <span className="text-fg-2 truncate">{r.summary || r.error}</span>
                          </summary>
                          {(r.reply || r.error) && (
                            <pre className="mt-2 whitespace-pre-wrap break-words text-xs text-fg-2 font-sans leading-relaxed max-h-64 overflow-y-auto">
                              {r.reply || r.error}
                            </pre>
                          )}
                        </details>
                      );
                    })
                  )}
                  <p className="text-[11px] text-fg-3 break-words">{s.action === "system" ? s.prompt : `Instrucción: ${s.prompt}`}</p>
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
};

export const SchedulesDrawer: React.FC<SchedulesDrawerProps> = ({ open, onClose, authToken }) => (
  <DrawerShell open={open} onClose={onClose} labelledBy="schedules-drawer-title" maxWidthClass="max-w-2xl">
    <SchedulesPanel open={open} onClose={onClose} authToken={authToken} />
  </DrawerShell>
);
