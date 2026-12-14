import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlarmClock,
  ChevronDown,
  ChevronUp,
  Pencil,
  Play,
  Plus,
  RefreshCw,
  Send,
  Trash2,
  X,
} from "lucide-react";
import { DrawerShell } from "./uiMotion";
import type {
  AgentSchedule,
  ScheduleInput,
  ScheduleKind,
  SchedulePreviewResponse,
  ScheduleRun,
  ScheduleRunStatus,
  SchedulesListResponse,
} from "../types/schedules";

interface SchedulesDrawerProps {
  open: boolean;
  onClose: () => void;
  /** Opcional: si la web usa token Bearer en vez de la cookie de sesión. */
  authToken?: string;
}

const AGENTS: Array<{ id: string; name: string; role: string; color: string }> = [
  { id: "orchestrator", name: "Ian", role: "Orquestador", color: "#38BDF8" },
  { id: "calendar", name: "Claudia", role: "Secretaria", color: "#60A5FA" },
  { id: "librarian", name: "Aitor", role: "Bibliotecario", color: "#FBBF24" },
  { id: "finance", name: "Jaime", role: "Economista", color: "#34D399" },
  { id: "engineer", name: "Valencia", role: "Ingeniero", color: "#A78BFA" },
  { id: "graphics", name: "Natalia", role: "Analista de datos", color: "#FB7185" },
  { id: "memory", name: "Maia", role: "Memoria", color: "#F472B6" },
  { id: "music", name: "Sofía", role: "Música", color: "#1DB954" },
  { id: "trainer", name: "Matías", role: "Entrenador", color: "#FC4C02" },
  { id: "teacher", name: "Mr. Che", role: "Profesor", color: "#E879F9" },
  { id: "browser", name: "Elias", role: "Navegante", color: "#22D3EE" },
];
const AGENT_BY_ID = Object.fromEntries(AGENTS.map((a) => [a.id, a]));

type Preset = "once" | "daily" | "weekdays" | "weekly" | "interval" | "cron";
const PRESETS: Array<{ id: Preset; label: string }> = [
  { id: "once", label: "Una vez" },
  { id: "daily", label: "Cada día" },
  { id: "weekdays", label: "Laborables" },
  { id: "weekly", label: "Semanal" },
  { id: "interval", label: "Cada N horas" },
  { id: "cron", label: "Cron" },
];
const DAY_CHIPS = ["L", "M", "X", "J", "V", "S", "D"];
const DAY_TITLES = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"];

const EXAMPLES: Array<{ label: string; name: string; prompt: string; agent: string; preset: Preset; time: string; days?: number[] }> = [
  {
    label: "Briefing de la mañana",
    name: "Briefing matutino",
    prompt:
      "Hazme el briefing de la mañana: tiempo de hoy en mi ciudad, agenda de hoy, recuperación y sueño de Garmin si hay datos, y correos importantes sin leer. Breve, en viñetas.",
    agent: "orchestrator",
    preset: "daily",
    time: "08:30",
  },
  {
    label: "Repaso de francés",
    name: "Repaso de francés",
    prompt: "Hazme un repaso corto de francés: 5 frases útiles con su traducción y una mini pregunta para practicar.",
    agent: "teacher",
    preset: "weekly",
    time: "19:00",
    days: [0, 2, 4],
  },
  {
    label: "Resumen semanal de gastos",
    name: "Resumen semanal de gastos",
    prompt: "Resume mis gastos de esta semana por categoría, compáralos con la anterior y avísame de cualquier cargo raro.",
    agent: "finance",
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
  running: { label: "En curso", cls: "border-sky-400/30 text-sky-300 bg-sky-500/10" },
  ok: { label: "OK", cls: "border-emerald-400/30 text-emerald-300 bg-emerald-500/10" },
  error: { label: "Error", cls: "border-rose-400/30 text-rose-300 bg-rose-500/10" },
  confirmation_required: { label: "Confirmar", cls: "border-amber-400/30 text-amber-300 bg-amber-500/10" },
  skipped: { label: "Omitida", cls: "border-white/15 text-slate-400 bg-white/5" },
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

function relativeNext(iso: string | null, tz: string): string {
  if (!iso) return "Sin próxima ejecución";
  const target = new Date(iso);
  if (Number.isNaN(target.getTime())) return "";
  const diffMin = Math.round((target.getTime() - Date.now()) / 60000);
  let rel: string;
  if (diffMin <= 0) rel = "ahora";
  else if (diffMin < 60) rel = `en ${diffMin} min`;
  else if (diffMin < 48 * 60) rel = `en ${Math.round(diffMin / 60)} h`;
  else rel = `en ${Math.round(diffMin / 1440)} días`;

  const dayKey = (d: Date) => d.toLocaleDateString("en-CA", { timeZone: tz });
  const today = new Date();
  const tomorrow = new Date(Date.now() + 86400000);
  const hhmm = target.toLocaleTimeString("es-ES", { timeZone: tz, hour: "2-digit", minute: "2-digit" });
  let day: string;
  if (dayKey(target) === dayKey(today)) day = "hoy";
  else if (dayKey(target) === dayKey(tomorrow)) day = "mañana";
  else day = target.toLocaleDateString("es-ES", { timeZone: tz, weekday: "short", day: "2-digit", month: "2-digit" });
  return `${rel} · ${day} ${hhmm}`;
}

function shortDate(iso: string | null | undefined, tz: string): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso.slice(0, 16);
  return d.toLocaleString("es-ES", { timeZone: tz, day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
}

const AgentAvatar: React.FC<{ agent: string; size?: number }> = ({ agent, size = 32 }) => {
  const meta = AGENT_BY_ID[agent] || { name: agent, color: "#94A3B8" };
  return (
    <span
      className="rounded-xl flex items-center justify-center font-semibold shrink-0 border"
      style={{
        width: size,
        height: size,
        fontSize: size * 0.42,
        color: meta.color,
        background: `${meta.color}1F`,
        borderColor: `${meta.color}55`,
      }}
      aria-hidden="true"
    >
      {meta.name.slice(0, 1)}
    </span>
  );
};

const inputCls =
  "w-full rounded-xl bg-white/5 border border-white/15 px-3 py-2 text-sm text-white placeholder:text-slate-500 focus:outline-none focus:border-cyan-400/50";

export const SchedulesDrawer: React.FC<SchedulesDrawerProps> = ({ open, onClose, authToken }) => {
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
      setError(e instanceof Error ? e.message : "No se pudieron cargar las programaciones.");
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
        setNote("Programación actualizada.");
      } else {
        await apiFetch("/api/schedules", { method: "POST", body: JSON.stringify(payload) });
        setNote("Programación creada.");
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

  return (
    <DrawerShell open={open} onClose={onClose} labelledBy="schedules-drawer-title" maxWidthClass="max-w-2xl">
      <div className="flex items-center justify-between gap-3 px-4 sm:px-6 py-5 border-b border-white/10">
        <div className="flex items-center gap-3 min-w-0">
          <div className="w-9 h-9 rounded-xl bg-cyan-500/15 border border-cyan-400/25 flex items-center justify-center text-cyan-300 shrink-0">
            <AlarmClock className="w-4 h-4" />
          </div>
          <div className="min-w-0">
            <h2 id="schedules-drawer-title" className="text-base font-medium text-white tracking-tight">
              Programación
            </h2>
            <p className="text-xs text-slate-400 truncate">
              Tareas que tus agentes ejecutan solos · {items.filter((s) => s.enabled).length} activas · {timezone}
            </p>
          </div>
        </div>
        <div className="flex items-center gap-1.5 shrink-0">
          {!form && (
            <button
              type="button"
              onClick={() => {
                setForm(emptyForm());
                setFormError(null);
                setPreview(null);
              }}
              className="pressable px-2.5 py-1.5 rounded-lg bg-cyan-500/15 hover:bg-cyan-500/25 border border-cyan-400/30 text-xs text-cyan-200 flex items-center gap-1.5"
            >
              <Plus className="w-3.5 h-3.5" />
              Nueva
            </button>
          )}
          <button
            type="button"
            onClick={() => void load()}
            disabled={loading}
            className="pressable p-2 rounded-lg text-slate-400 hover:text-white hover:bg-white/5 transition-colors disabled:opacity-40"
            aria-label="Actualizar programaciones"
          >
            <RefreshCw className={`w-4 h-4 ${loading ? "animate-spin" : ""}`} />
          </button>
          <button
            type="button"
            onClick={onClose}
            className="pressable p-2 rounded-lg text-slate-400 hover:text-white hover:bg-white/5 transition-colors"
            aria-label="Cerrar panel de programación"
          >
            <X className="w-4 h-4" />
          </button>
        </div>
      </div>

      <div className="flex-1 overflow-y-auto px-4 sm:px-6 py-5 space-y-3">
        {error && (
          <p className="text-xs text-rose-200 bg-rose-500/10 border border-rose-400/25 rounded-xl px-3 py-2">{error}</p>
        )}
        {note && !form && (
          <button
            type="button"
            onClick={() => setNote(null)}
            className="w-full text-left text-xs text-emerald-200 bg-emerald-500/10 border border-emerald-400/20 rounded-xl px-3 py-2"
          >
            {note}
          </button>
        )}

        {form && (
          <div className="rounded-2xl bg-white/[0.03] border border-cyan-400/25 p-4 space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-medium text-white">{form.id ? "Editar programación" : "Nueva programación"}</h3>
              <button
                type="button"
                onClick={() => setForm(null)}
                className="pressable p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-white/5"
                aria-label="Cancelar"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            {!form.id && (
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
                    className="pressable px-2.5 py-1 rounded-full bg-white/5 hover:bg-white/10 border border-white/10 text-[11px] text-slate-300"
                  >
                    {ex.label}
                  </button>
                ))}
              </div>
            )}

            <label className="block space-y-1">
              <span className="text-[11px] text-slate-400">Nombre</span>
              <input
                className={inputCls}
                value={form.name}
                maxLength={80}
                placeholder="Briefing matutino"
                onChange={(e) => patchForm({ name: e.target.value })}
              />
            </label>

            <div className="space-y-1.5">
              <span className="text-[11px] text-slate-400">Cuándo</span>
              <div className="grid grid-cols-3 sm:grid-cols-6 gap-1 p-1 rounded-xl bg-white/[0.03] border border-white/10" role="radiogroup">
                {PRESETS.map((p) => (
                  <button
                    key={p.id}
                    type="button"
                    role="radio"
                    aria-checked={form.preset === p.id}
                    onClick={() => patchForm({ preset: p.id })}
                    className={`px-2 py-1.5 rounded-lg text-[11px] font-medium transition-colors ${
                      form.preset === p.id
                        ? "bg-cyan-500/20 text-cyan-100 border border-cyan-400/35"
                        : "text-slate-400 hover:text-white border border-transparent"
                    }`}
                  >
                    {p.label}
                  </button>
                ))}
              </div>

              {form.preset === "once" && (
                <input
                  type="datetime-local"
                  className={inputCls}
                  value={form.at}
                  onChange={(e) => patchForm({ at: e.target.value })}
                />
              )}

              {(form.preset === "daily" || form.preset === "weekdays" || form.preset === "weekly") && (
                <div className="flex flex-wrap items-center gap-2">
                  <input
                    type="time"
                    className={`${inputCls} w-32`}
                    value={form.time}
                    onChange={(e) => patchForm({ time: e.target.value })}
                  />
                  {form.preset === "weekly" && (
                    <div className="flex gap-1">
                      {DAY_CHIPS.map((d, i) => {
                        const on = form.days.includes(i);
                        return (
                          <button
                            key={d}
                            type="button"
                            title={DAY_TITLES[i]}
                            aria-pressed={on}
                            onClick={() =>
                              patchForm({ days: on ? form.days.filter((x) => x !== i) : [...form.days, i] })
                            }
                            className={`pressable w-8 h-8 rounded-full text-xs font-medium border transition-colors ${
                              on
                                ? "bg-cyan-500/25 text-cyan-100 border-cyan-400/40"
                                : "bg-white/[0.03] text-slate-400 border-white/10"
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

              {form.preset === "interval" && (
                <div className="space-y-2">
                  <div className="flex items-center gap-2 text-xs text-slate-300">
                    <span>Cada</span>
                    <input
                      type="number"
                      min={1}
                      className={`${inputCls} w-20 font-mono-tabular`}
                      value={form.everyValue}
                      onChange={(e) => patchForm({ everyValue: Number(e.target.value) || 0 })}
                    />
                    <select
                      className="rounded-xl bg-[#0C1220] border border-white/15 px-2.5 py-2 text-xs text-white focus:outline-none"
                      value={form.everyUnit}
                      onChange={(e) => patchForm({ everyUnit: e.target.value as "h" | "min" })}
                    >
                      <option value="h">horas</option>
                      <option value="min">minutos</option>
                    </select>
                  </div>
                  <label className="flex items-center gap-2 text-xs text-slate-300">
                    <input
                      type="checkbox"
                      checked={form.useWindow}
                      onChange={(e) => patchForm({ useWindow: e.target.checked })}
                    />
                    Solo entre
                    <input
                      type="time"
                      disabled={!form.useWindow}
                      className={`${inputCls} w-28 disabled:opacity-40`}
                      value={form.windowStart}
                      onChange={(e) => patchForm({ windowStart: e.target.value })}
                    />
                    y
                    <input
                      type="time"
                      disabled={!form.useWindow}
                      className={`${inputCls} w-28 disabled:opacity-40`}
                      value={form.windowEnd}
                      onChange={(e) => patchForm({ windowEnd: e.target.value })}
                    />
                  </label>
                </div>
              )}

              {form.preset === "cron" && (
                <div className="space-y-1">
                  <input
                    className={`${inputCls} font-mono-tabular`}
                    value={form.cron}
                    placeholder="30 8 * * 1-5"
                    onChange={(e) => patchForm({ cron: e.target.value })}
                  />
                  <p className="text-[10px] text-slate-500">
                    minuto · hora · día del mes · mes · día de la semana (1 = lunes, 0/7 = domingo)
                  </p>
                </div>
              )}

              <div className="rounded-xl bg-white/[0.02] border border-white/10 px-3 py-2 text-xs">
                {previewError ? (
                  <span className="text-rose-300">{previewError}</span>
                ) : preview ? (
                  <div className="space-y-1">
                    <p className="text-slate-200">{preview.description}</p>
                    <p className="text-slate-400 font-mono-tabular">
                      {preview.next_runs.length
                        ? preview.next_runs.map((r) => r.label).join(" · ")
                        : "Sin ejecuciones futuras"}
                    </p>
                  </div>
                ) : (
                  <span className="text-slate-500">Calculando próximas ejecuciones…</span>
                )}
              </div>
            </div>

            {form.system ? (
              <p className="text-xs text-slate-300 bg-white/[0.03] border border-white/10 rounded-xl px-3 py-2">
                <span className="text-[10px] uppercase tracking-wider text-cyan-300/80 block mb-0.5">Automática de Ian</span>
                {form.prompt}
              </p>
            ) : (
            <>
            <label className="block space-y-1">
              <span className="text-[11px] text-slate-400">Agente</span>
              <div className="flex items-center gap-2">
                <AgentAvatar agent={form.agent} size={36} />
                <select
                  className="flex-1 rounded-xl bg-[#0C1220] border border-white/15 px-3 py-2 text-sm text-white focus:outline-none focus:border-cyan-400/50"
                  value={form.agent}
                  onChange={(e) => patchForm({ agent: e.target.value })}
                >
                  {AGENTS.map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.name} · {a.role}
                    </option>
                  ))}
                </select>
              </div>
            </label>

            <label className="block space-y-1">
              <span className="text-[11px] text-slate-400">Qué debe hacer</span>
              <textarea
                className={`${inputCls} min-h-[96px] resize-y`}
                value={form.prompt}
                maxLength={4000}
                placeholder="Hazme el briefing de la mañana: tiempo, agenda y correos importantes."
                onChange={(e) => patchForm({ prompt: e.target.value })}
              />
            </label>

            <button
              type="button"
              role="switch"
              aria-checked={form.deliverTelegram}
              onClick={() => patchForm({ deliverTelegram: !form.deliverTelegram })}
              className={`w-full flex items-center justify-between gap-2 px-3 py-2 rounded-xl border text-xs transition-colors ${
                form.deliverTelegram
                  ? "bg-cyan-500/10 border-cyan-400/25 text-slate-100"
                  : "bg-white/[0.02] border-white/10 text-slate-400"
              }`}
            >
              <span className="flex items-center gap-2">
                <Send className="w-3.5 h-3.5" />
                Enviar también a Telegram (siempre llega al Buzón)
              </span>
              <span
                className={`text-[10px] px-1.5 py-0.5 rounded-full ${
                  form.deliverTelegram ? "bg-emerald-500/25 text-emerald-200" : "bg-white/10 text-slate-400"
                }`}
              >
                {form.deliverTelegram ? "ON" : "OFF"}
              </span>
            </button>
            </>
            )}

            {formError && (
              <p className="text-xs text-rose-200 bg-rose-500/10 border border-rose-400/25 rounded-xl px-3 py-2">{formError}</p>
            )}

            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setForm(null)}
                className="pressable px-3 py-2 rounded-xl bg-white/5 hover:bg-white/10 border border-white/10 text-xs text-slate-300"
              >
                Cancelar
              </button>
              <button
                type="button"
                disabled={saving || !form.name.trim() || !form.prompt.trim()}
                onClick={() => void save()}
                className="pressable px-3 py-2 rounded-xl bg-cyan-500/20 hover:bg-cyan-500/30 border border-cyan-400/35 text-xs text-cyan-100 disabled:opacity-40"
              >
                {saving ? "Guardando…" : form.id ? "Guardar cambios" : "Crear programación"}
              </button>
            </div>
          </div>
        )}

        {!loading && sorted.length === 0 && !form && (
          <div className="rounded-xl bg-white/[0.02] border border-white/10 p-6 text-center space-y-1.5">
            <p className="text-sm text-slate-200">Aún no hay tareas programadas.</p>
            <p className="text-xs text-slate-400">
              Crea una aquí o pídeselo a Ian: &ldquo;todos los días a las 8 hazme el briefing&rdquo;.
            </p>
          </div>
        )}

        {sorted.map((s) => {
          const agent = AGENT_BY_ID[s.agent];
          const isOpen = expanded === s.id;
          const busy = busyId === s.id;
          const lastMeta = s.last_status ? STATUS_META[s.last_status] : null;
          return (
            <div
              key={s.id}
              className={`rounded-xl border transition-colors ${
                s.enabled ? "bg-white/[0.03] border-white/10" : "bg-white/[0.015] border-white/5 opacity-70"
              }`}
            >
              <div className="p-3 sm:p-4 flex items-start gap-3">
                <AgentAvatar agent={s.agent} />
                <div className="min-w-0 flex-1 space-y-1">
                  <div className="flex items-center gap-2 flex-wrap">
                    <h3 className="text-sm font-medium text-white truncate">{s.name}</h3>
                    <span className="text-[10px] text-slate-400" style={{ color: agent?.color }}>
                      {agent ? agent.name : s.agent_name}
                    </span>
                    {s.action === "system" && (
                      <span className="text-[10px] px-1.5 py-0.5 rounded border border-cyan-400/25 text-cyan-200 bg-cyan-500/10">
                        Automática
                      </span>
                    )}
                    {s.running && (
                      <span className="text-[10px] px-1.5 py-0.5 rounded border border-sky-400/30 text-sky-300 bg-sky-500/10 animate-pulse">
                        Ejecutando…
                      </span>
                    )}
                  </div>
                  <p className="text-xs text-slate-300">{s.description}</p>
                  <p className="text-[11px] text-slate-400 font-mono-tabular">
                    {s.enabled ? relativeNext(s.next_run_at, timezone) : "En pausa"}
                  </p>
                  {lastMeta && (
                    <p className="text-[11px] text-slate-500 flex items-center gap-1.5 min-w-0">
                      <span className={`px-1.5 py-0.5 rounded border text-[10px] shrink-0 ${lastMeta.cls}`}>{lastMeta.label}</span>
                      <span className="truncate">
                        {shortDate(s.last_run_at, timezone)}
                        {s.last_summary ? ` · ${s.last_summary}` : ""}
                      </span>
                    </p>
                  )}
                </div>
                <button
                  type="button"
                  role="switch"
                  aria-checked={s.enabled}
                  aria-label={s.enabled ? "Pausar" : "Activar"}
                  disabled={busy}
                  onClick={() => void toggleEnabled(s)}
                  className={`relative w-10 h-6 rounded-full border transition-colors shrink-0 disabled:opacity-50 ${
                    s.enabled ? "bg-emerald-500/40 border-emerald-400/40" : "bg-white/10 border-white/15"
                  }`}
                >
                  <span
                    className={`absolute top-0.5 w-4 h-4 rounded-full bg-white transition-all ${s.enabled ? "left-5" : "left-1"}`}
                  />
                </button>
              </div>

              <div className="px-3 sm:px-4 pb-3 flex items-center gap-1.5 flex-wrap">
                <button
                  type="button"
                  disabled={busy || s.running}
                  onClick={() => void runNow(s)}
                  className="pressable px-2.5 py-1 rounded-lg bg-amber-500/15 hover:bg-amber-500/25 border border-amber-400/30 text-[11px] text-amber-200 flex items-center gap-1 disabled:opacity-40"
                >
                  <Play className="w-3 h-3" />
                  Ejecutar ahora
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setForm(formFromSchedule(s));
                    setFormError(null);
                    setPreview(null);
                  }}
                  className="pressable px-2.5 py-1 rounded-lg bg-white/5 hover:bg-white/10 border border-white/10 text-[11px] text-slate-200 flex items-center gap-1"
                >
                  <Pencil className="w-3 h-3" />
                  Editar
                </button>
                {confirmDelete === s.id ? (
                  <>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void remove(s)}
                      className="pressable px-2.5 py-1 rounded-lg bg-rose-500/20 hover:bg-rose-500/30 border border-rose-400/35 text-[11px] text-rose-200"
                    >
                      Sí, borrar
                    </button>
                    <button
                      type="button"
                      onClick={() => setConfirmDelete(null)}
                      className="pressable px-2.5 py-1 rounded-lg bg-white/5 border border-white/10 text-[11px] text-slate-300"
                    >
                      No
                    </button>
                  </>
                ) : s.action === "system" ? null : (
                  <button
                    type="button"
                    onClick={() => setConfirmDelete(s.id)}
                    className="pressable p-1.5 rounded-lg bg-white/5 hover:bg-rose-500/15 border border-white/10 text-slate-400 hover:text-rose-300"
                    aria-label="Borrar programación"
                  >
                    <Trash2 className="w-3 h-3" />
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => toggleExpand(s.id)}
                  aria-expanded={isOpen}
                  className="pressable ml-auto px-2 py-1 rounded-lg text-[11px] text-slate-400 hover:text-white flex items-center gap-1"
                >
                  Historial ({s.run_count})
                  {isOpen ? <ChevronUp className="w-3 h-3" /> : <ChevronDown className="w-3 h-3" />}
                </button>
              </div>

              {isOpen && (
                <div className="border-t border-white/10 px-3 sm:px-4 py-3 space-y-2">
                  {!runs[s.id] ? (
                    <p className="text-[11px] text-slate-500">Cargando…</p>
                  ) : runs[s.id].length === 0 ? (
                    <p className="text-[11px] text-slate-500">Sin ejecuciones todavía.</p>
                  ) : (
                    runs[s.id].map((r) => {
                      const meta = STATUS_META[r.status] || STATUS_META.error;
                      return (
                        <details key={r.id} className="rounded-lg bg-white/[0.02] border border-white/5 px-3 py-2 group">
                          <summary className="flex items-center gap-2 cursor-pointer list-none text-[11px]">
                            <span className={`px-1.5 py-0.5 rounded border text-[10px] shrink-0 ${meta.cls}`}>{meta.label}</span>
                            <span className="text-slate-400 font-mono-tabular shrink-0">{shortDate(r.started_at, timezone)}</span>
                            {r.trigger === "manual" && <span className="text-[10px] text-slate-500 shrink-0">manual</span>}
                            <span className="text-slate-300 truncate">{r.summary || r.error}</span>
                          </summary>
                          {(r.reply || r.error) && (
                            <pre className="mt-2 whitespace-pre-wrap break-words text-[11px] text-slate-300 font-sans leading-relaxed max-h-64 overflow-y-auto">
                              {r.reply || r.error}
                            </pre>
                          )}
                        </details>
                      );
                    })
                  )}
                  <p className="text-[10px] text-slate-500 break-words">
                    {s.action === "system" ? s.prompt : `Prompt: ${s.prompt}`}
                  </p>
                </div>
              )}
            </div>
          );
        })}
      </div>
    </DrawerShell>
  );
};
