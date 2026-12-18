import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  Activity,
  Brain,
  ChevronDown,
  Code2,
  Gauge,
  History,
  MessageSquare,
  Play,
  Plug,
  Plus,
  RefreshCw,
  SlidersHorizontal,
  Sparkles,
  Trash2,
} from "lucide-react";
import type { AutonomyConfig, AutonomyStatusResponse, BackendOverviewResponse } from "../types";
import { TraceWaterfall } from "./TraceWaterfall";
import { DrawerShell } from "./uiMotion";
import { Button, Card, DrawerHeader, EmptyState, IconButton, SectionLabel, Segmented } from "./ui/kit";
import { fmtDate, fmtDayTime, fmtMoney, fmtNumber, fmtTime, plural } from "../utils/format";
import { humanToolLabel } from "../utils/toolLabels";

interface BackendPanelProps {
  /** Si es false el panel queda en reposo (no consulta la autonomía). Por defecto, siempre activo. */
  open?: boolean;
  loading: boolean;
  data: BackendOverviewResponse | null;
  onRefresh: () => void;
  onClearHistory: () => void;
  onLearnFromChat?: () => Promise<void>;
  onAddPreference?: (payload: { scope: string; pref_key: string; rule_text: string }) => Promise<void>;
  onSupersedePreference?: (id: number) => Promise<void>;
  onAddFact?: (payload: { category: string; fact_key: string; summary: string }) => Promise<void>;
  onInvalidateFact?: (id: number) => Promise<void>;
  /** Sin `onClose` la cabecera no pinta la X (p. ej. dentro de una ventana flotante). */
  onClose?: () => void;
  /** Pinta la cabecera propia. Por defecto sí. */
  showHeader?: boolean;
}

type BackendDrawerProps = Omit<BackendPanelProps, "open" | "onClose" | "showHeader"> & { open: boolean; onClose: () => void };

const FOCUS = "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70";
const FIELD =
  "drw-field w-full min-h-[40px] rounded-xl bg-popover border border-line px-3 py-2 text-sm text-fg placeholder:text-fg-3 focus:outline-none focus:border-accent/50 focus-visible:ring-2 focus-visible:ring-accent/40";

/** Área de trabajo interna → nombre humano (la flota es compacta: casi todo lo hace Ian). */
const AREA_LABELS: Record<string, string> = {
  global: "General",
  orchestrator: "Conversación",
  calendar: "Agenda",
  librarian: "Notas",
  finance: "Finanzas",
  memory: "Memoria",
  music: "Música",
  trainer: "Entreno",
  graphics: "Natalia",
  browser: "Elias",
  engineer: "Valencia",
};

/** Agentes retirados que aún aparecen en el histórico de uso. */
const LEGACY_AREAS: Record<string, string> = { teacher: "Profesor (retirado)" };

const USAGE_PREVIEW = 8;

function costLabel(n: number): string {
  if (!n || n <= 0) return "Gratis";
  if (n < 0.001) return `< ${fmtMoney(0.001, "USD")}`;
  return fmtMoney(n, "USD");
}

const FACT_CATEGORIES: Record<string, string> = {
  perfil: "Perfil",
  rutina: "Rutina",
  objetivo: "Objetivo",
  salud: "Salud",
  gusto: "Gustos",
  contexto: "Contexto",
};

const EVENT_SOURCES: Record<string, string> = {
  garmin: "Garmin",
  gmail: "Correo",
  weather: "Tiempo",
  calendar: "Agenda",
  travel: "Viajes",
  finance: "Finanzas",
};

function eventSource(src: string): string {
  const key = Object.keys(EVENT_SOURCES).find((k) => src === k || src.startsWith(`${k}_`));
  return key ? EVENT_SOURCES[key] : areaLabel(src);
}

function areaLabel(id: string): string {
  if (!id) return "—";
  if (AREA_LABELS[id]) return AREA_LABELS[id];
  if (LEGACY_AREAS[id]) return LEGACY_AREAS[id];
  if (id.startsWith("subagent:")) return `Ayudante · ${id.slice(9).replace(/-/g, " ")}`;
  return id.charAt(0).toUpperCase() + id.slice(1).replace(/_/g, " ");
}

function slugKey(text: string, prefix: string): string {
  const slug = text
    .toLowerCase()
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "")
    .replace(/[^a-z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "")
    .split("_")
    .slice(0, 5)
    .join("_");
  return slug ? `${prefix}_${slug}` : `${prefix}_${Date.now()}`;
}

/** Sección plegable con cabecera accesible. */
const Collapsible: React.FC<{
  title: string;
  icon: React.ComponentType<{ className?: string }>;
  hint?: string;
  defaultOpen?: boolean;
  children: React.ReactNode;
}> = ({ title, icon: Icon, hint, defaultOpen = false, children }) => {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <Card className="drw-card drw-collapsible">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        className={`pressable w-full min-h-[48px] flex items-center gap-3 px-4 py-3 text-left rounded-2xl ${FOCUS}`}
      >
        <Icon className="w-4 h-4 text-fg-2 shrink-0" aria-hidden="true" />
        <span className="min-w-0 flex-1">
          <span className="block text-sm font-semibold text-fg">{title}</span>
          {hint && <span className="block text-xs text-fg-3 truncate">{hint}</span>}
        </span>
        <ChevronDown className={`w-4 h-4 text-fg-3 transition-transform ${open ? "rotate-180" : ""}`} aria-hidden="true" />
      </button>
      {open && <div className="drw-collapsible__body px-4 pb-4 space-y-4">{children}</div>}
    </Card>
  );
};

/** Interruptor accesible (Activado / Desactivado). */
const Toggle: React.FC<{ label: string; hint?: string; checked: boolean; disabled?: boolean; onChange: (v: boolean) => void }> = ({
  label,
  hint,
  checked,
  disabled,
  onChange,
}) => (
  <button
    type="button"
    role="switch"
    aria-checked={checked}
    disabled={disabled}
    onClick={() => onChange(!checked)}
    className={`pressable drw-switch drw-toggle-row w-full min-h-[44px] flex items-center justify-between gap-3 px-3 py-2 rounded-xl border text-left transition-colors disabled:opacity-50 ${
      checked ? "bg-accent/10 border-accent/30" : "bg-fg/[0.02] border-line"
    } ${FOCUS}`}
  >
    <span className="min-w-0">
      <span className="block text-sm text-fg">{label}</span>
      {hint && <span className="block text-xs text-fg-3">{hint}</span>}
    </span>
    <span className="flex items-center gap-2 shrink-0">
      <span className={`text-xs ${checked ? "text-ink-emerald" : "text-fg-3"}`}>{checked ? "Activado" : "Desactivado"}</span>
      <span
        aria-hidden="true"
        className={`drw-switch__track relative w-9 h-5 rounded-full transition-colors ${checked ? "bg-accent" : "bg-fg/15"}`}
      >
        <span
          className={`drw-switch__thumb absolute top-0.5 w-4 h-4 rounded-full bg-popover shadow transition-all ${checked ? "left-[18px]" : "left-0.5"}`}
        />
      </span>
    </span>
  </button>
);

const StatTile: React.FC<{ label: string; value: React.ReactNode; hint?: React.ReactNode; tone?: string }> = ({ label, value, hint, tone }) => (
  <div data-tone={tone} className="drw-card drw-stat rounded-2xl border border-line bg-surface p-3.5 min-w-0">
    <p className="text-xs text-fg-2">{label}</p>
    <p className="mt-1 text-lg font-semibold text-fg font-mono-tabular truncate">{value}</p>
    {hint && <p className="text-[11px] text-fg-3 truncate">{hint}</p>}
  </div>
);

const StatusDot: React.FC<{ ok: boolean | null }> = ({ ok }) => (
  <span
    aria-hidden="true"
    className={`inline-block w-2 h-2 rounded-full shrink-0 ${ok === null ? "bg-fg/25" : ok ? "bg-emerald-500" : "bg-rose-500"}`}
  />
);

/**
 * Contenido de «Sistema» (uso, costes, conexiones, memoria, automatismos y trazas), sin marco de
 * cajón: lo monta `BackendDrawer` (superposición) y podrá montarlo una ventana flotante. Los datos
 * (`/api/backend/overview`) y las acciones de memoria los inyecta quien lo monta.
 */
export const BackendPanel: React.FC<BackendPanelProps> = ({
  open = true,
  loading,
  data,
  onRefresh,
  onClearHistory,
  onLearnFromChat,
  onAddPreference,
  onSupersedePreference,
  onAddFact,
  onInvalidateFact,
  onClose,
  showHeader = true,
}) => {
  const [memTab, setMemTab] = useState<"prefs" | "facts" | "history">("prefs");
  const [learningNow, setLearningNow] = useState(false);
  const [showAddForm, setShowAddForm] = useState(false);
  const [formScope, setFormScope] = useState("global");
  const [formText, setFormText] = useState("");
  const [formError, setFormError] = useState<string | null>(null);
  const [autonomy, setAutonomy] = useState<AutonomyStatusResponse | null>(null);
  const [autonomySaving, setAutonomySaving] = useState(false);
  const [triggerBusy, setTriggerBusy] = useState<string | null>(null);
  const [triggerNote, setTriggerNote] = useState<string | null>(null);
  const [clearArmed, setClearArmed] = useState(false);
  const [clearedNote, setClearedNote] = useState(false);
  const [showAllUsage, setShowAllUsage] = useState(false);

  const loadAutonomy = useCallback(async () => {
    try {
      const resp = await fetch("/api/autonomy");
      if (resp.ok) {
        setAutonomy((await resp.json()) as AutonomyStatusResponse);
      }
    } catch {
      // ignore background status error
    }
  }, []);

  useEffect(() => {
    if (open) {
      void loadAutonomy();
    }
  }, [open, data, loadAutonomy]);

  useEffect(() => {
    if (!clearArmed) return;
    const id = window.setTimeout(() => setClearArmed(false), 5000);
    return () => window.clearTimeout(id);
  }, [clearArmed]);

  const patchAutonomy = async (patch: Partial<AutonomyConfig>) => {
    setAutonomySaving(true);
    setTriggerNote(null);
    try {
      const resp = await fetch("/api/autonomy", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(patch),
      });
      if (resp.ok) {
        setAutonomy((await resp.json()) as AutonomyStatusResponse);
      }
    } finally {
      setAutonomySaving(false);
    }
  };

  const runAutonomyTrigger = async (triggerName: string, force: boolean) => {
    setTriggerBusy(triggerName);
    setTriggerNote(null);
    try {
      const resp = await fetch(`/api/autonomy/trigger/${encodeURIComponent(triggerName)}?force=${force ? "true" : "false"}`, {
        method: "POST",
      });
      if (resp.ok) {
        const json = (await resp.json()) as AutonomyStatusResponse & { result?: Record<string, unknown> };
        setAutonomy({
          config: json.config,
          available_calendars: json.available_calendars,
          recent_events: json.recent_events,
        });
        const results = (json.result?.results || {}) as Record<string, Record<string, unknown>>;
        if (triggerName === "garmin_sync" && results.garmin_sync) {
          const syncedCount = Number(results.garmin_sync.synced_count || 0);
          const status = String(results.garmin_sync.status || "ok");
          setTriggerNote(
            status === "ok"
              ? `Garmin: ${plural(syncedCount, "entreno sincronizado", "entrenos sincronizados")} con el tiempo y la música.`
              : `Garmin no ha sincronizado: ${String(results.garmin_sync.reason || "sin cambios")}`
          );
        } else {
          setTriggerNote("Revisión del tiempo y el correo completada.");
        }
      }
    } finally {
      setTriggerBusy(null);
    }
  };

  const facts = data?.facts || [];
  const preferences = data?.preferences || [];
  const historyPrefs = data?.history_preferences || [];
  const historyFacts = data?.history_facts || [];
  const tz = data?.services.timezone || undefined;

  const usageRows = useMemo(
    () => [...(data?.by_agent_model || [])].sort((a, b) => b.estimated_cost_usd - a.estimated_cost_usd || b.runs_count - a.runs_count),
    [data]
  );
  const totalCalls = useMemo(() => usageRows.reduce((acc, r) => acc + (r.runs_count || 0), 0), [usageRows]);

  const handleTriggerLearn = async () => {
    if (!onLearnFromChat || learningNow) return;
    setLearningNow(true);
    try {
      await onLearnFromChat();
    } finally {
      setLearningNow(false);
    }
  };

  const handleSubmitMemory = async (e: React.FormEvent) => {
    e.preventDefault();
    setFormError(null);
    const textClean = formText.trim();
    if (textClean.length < 10) {
      setFormError("Escribe al menos 10 caracteres para que la memoria sea clara.");
      return;
    }
    try {
      if (memTab === "facts" && onAddFact) {
        await onAddFact({ category: formScope, fact_key: slugKey(textClean, formScope), summary: textClean });
      } else if (onAddPreference) {
        await onAddPreference({ scope: formScope, pref_key: slugKey(textClean, formScope), rule_text: textClean });
      }
      setFormText("");
      setShowAddForm(false);
    } catch (err) {
      setFormError(err instanceof Error ? err.message : "No se pudo guardar.");
    }
  };

  const confirmClear = () => {
    setClearArmed(false);
    onClearHistory();
    setClearedNote(true);
    window.setTimeout(() => setClearedNote(false), 4000);
  };

  const llmMock = data ? /mock/i.test(data.services.llm_mode) : false;
  const googleMock = data ? /simulador|mock/i.test(data.services.google_mode) : false;

  const connections: Array<{ name: string; ok: boolean | null; detail: string }> = data
    ? [
        {
          name: "Modelo de IA",
          ok: !llmMock,
          detail: llmMock ? "Simulado (sin coste)" : data.services.llm_mode.replace("Google GenAI", "Google Gemini"),
        },
        {
          name: "Google (Calendar, Gmail)",
          ok: !googleMock,
          detail: googleMock ? "Simulador" : "Conectado",
        },
        {
          name: "Telegram",
          ok: data.services.telegram_configured ? true : null,
          detail: data.services.telegram_configured ? "Conectado" : "Sin configurar",
        },
        {
          name: "Automatismos",
          ok: autonomy ? autonomy.config.enabled : null,
          detail: autonomy ? (autonomy.config.enabled ? "Activos" : "En pausa") : "—",
        },
      ]
    : [];
  const connectionsOk = connections.filter((c) => c.ok === true).length;
  const connectionsFailing = connections.filter((c) => c.ok === false).length;

  const memCount = preferences.length + facts.length;

  return (
    <div className="drw-panel flex-1 min-h-0 flex flex-col" data-drawer="backend">
      {showHeader && (
        <DrawerHeader
          id="backend-drawer-title"
          icon={Gauge}
          tint="indigo"
          title="Sistema"
          subtitle="Uso, costes, conexiones y memoria de Ian"
          onRefresh={onRefresh}
          refreshing={loading}
          onClose={onClose}
          popout="backend"
        />
      )}

      <div className="drw-body flex-1 overflow-y-auto p-4 sm:p-6 space-y-6">
        {!data ? (
          <EmptyState icon={Gauge} title="Cargando el estado del sistema…" />
        ) : (
          <>
            {/* Resumen */}
            <div className="drw-stats grid grid-cols-2 sm:grid-cols-4 gap-3">
              <StatTile
                tone="amber"
                label="Coste estimado"
                value={fmtMoney(data.totals.estimated_cost_usd, "USD")}
                hint="total registrado"
              />
              <StatTile tone="sky" label="Llamadas al modelo" value={fmtNumber(totalCalls)} hint={plural(data.totals.total_messages, "mensaje", "mensajes")} />
              <StatTile
                tone="indigo"
                label="Tokens"
                value={fmtNumber(data.totals.input_tokens + data.totals.output_tokens)}
                hint={`${fmtNumber(data.totals.output_tokens)} de salida`}
              />
              <StatTile
                tone={connectionsFailing === 0 ? "emerald" : "rose"}
                label="Conexiones"
                value={`${connectionsOk}/${connections.length}`}
                hint={connectionsFailing === 0 ? "todo en orden" : plural(connectionsFailing, "con problemas", "con problemas")}
              />
            </div>

            {/* Uso y costes */}
            <section className="drw-section space-y-3">
              <SectionLabel icon={Activity}>Uso y costes</SectionLabel>
              <Card className="drw-card p-4">
                {usageRows.length === 0 ? (
                  <EmptyState title="Aún no hay uso registrado." />
                ) : (
                  <>
                    <p className="text-xs text-fg-3 mb-3">Agrupado por tarea y modelo. El coste es una estimación en dólares.</p>
                    <div className="overflow-x-auto -mx-1">
                      <table className="drw-table w-full text-sm min-w-[380px]">
                        <thead>
                          <tr className="text-left text-xs text-fg-3 border-b border-line">
                            <th className="py-2 px-2 font-medium">Tarea · modelo</th>
                            <th className="py-2 px-2 font-medium text-right">Llamadas</th>
                            <th className="py-2 px-2 font-medium text-right">Tokens</th>
                            <th className="py-2 px-2 font-medium text-right">Coste</th>
                          </tr>
                        </thead>
                        <tbody>
                          {(showAllUsage ? usageRows : usageRows.slice(0, USAGE_PREVIEW)).map((row) => (
                            <tr key={`${row.agent_name}|${row.model_name}`} className="border-b border-line/60 last:border-0">
                              <td className="py-2 px-2 max-w-0 w-full">
                                <span className="flex items-center gap-2 min-w-0">
                                  <span
                                    aria-hidden="true"
                                    className="w-2 h-2 rounded-full shrink-0"
                                    style={{ backgroundColor: row.display_name === "Ian" ? "var(--accent-amber)" : row.color || "var(--accent-amber)" }}
                                  />
                                  <span className="min-w-0">
                                    <span className="block text-fg truncate">{areaLabel(row.agent_name)}</span>
                                    <span className="block text-[11px] text-fg-3 font-mono-tabular truncate" title={row.model_name}>
                                      {row.model_name || "—"}
                                    </span>
                                  </span>
                                </span>
                              </td>
                              <td className="py-2 px-2 text-right font-mono-tabular text-fg-2">{fmtNumber(row.runs_count)}</td>
                              <td
                                className="py-2 px-2 text-right font-mono-tabular text-fg-2"
                                title={`${fmtNumber(row.input_tokens)} de entrada · ${fmtNumber(row.output_tokens)} de salida`}
                              >
                                {fmtNumber(row.input_tokens + row.output_tokens)}
                              </td>
                              <td className="py-2 px-2 text-right font-mono-tabular text-fg whitespace-nowrap">
                                {costLabel(row.estimated_cost_usd)}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                        <tfoot>
                          <tr className="border-t border-line-strong">
                            <td className="py-2 px-2 font-semibold text-fg">
                              Total
                            </td>
                            <td className="py-2 px-2 text-right font-mono-tabular text-fg">{fmtNumber(totalCalls)}</td>
                            <td className="py-2 px-2 text-right font-mono-tabular text-fg">
                              {fmtNumber(data.totals.input_tokens + data.totals.output_tokens)}
                            </td>
                            <td className="py-2 px-2 text-right font-mono-tabular font-semibold text-fg whitespace-nowrap">
                              {fmtMoney(data.totals.estimated_cost_usd, "USD")}
                            </td>
                          </tr>
                        </tfoot>
                      </table>
                    </div>
                    {usageRows.length > USAGE_PREVIEW && (
                      <div className="pt-2 flex justify-center">
                        <Button size="sm" variant="ghost" icon={ChevronDown} aria-expanded={showAllUsage} onClick={() => setShowAllUsage((v) => !v)}>
                          {showAllUsage ? "Ver menos" : `Ver todo (${usageRows.length})`}
                        </Button>
                      </div>
                    )}
                  </>
                )}
              </Card>
            </section>

            {/* Conexiones */}
            <section className="drw-section space-y-3">
              <SectionLabel icon={Plug}>Conexiones</SectionLabel>
              <Card className="drw-card divide-y divide-line">
                {connections.map((c) => (
                  <div key={c.name} className="flex items-center justify-between gap-3 px-4 py-3">
                    <span className="flex items-center gap-2.5 min-w-0">
                      <StatusDot ok={c.ok} />
                      <span className="text-sm text-fg truncate">{c.name}</span>
                    </span>
                    <span className="text-xs text-fg-2 shrink-0">{c.detail}</span>
                  </div>
                ))}
              </Card>
            </section>

            {/* Memoria */}
            <section className="drw-section space-y-3">
              <SectionLabel
                icon={Brain}
                right={<span className="text-xs text-fg-3">{plural(memCount, "recuerdo activo", "recuerdos activos")}</span>}
              >
                Memoria
              </SectionLabel>
              <Card className="drw-card p-4 space-y-3">
                <p className="text-xs text-fg-3">Lo que Ian ha aprendido de ti. Puedes añadir cosas o hacer que olvide algo.</p>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <Segmented
                    label="Tipo de recuerdo"
                    size="sm"
                    value={memTab}
                    onChange={(v) => {
                      setMemTab(v);
                      setShowAddForm(false);
                    }}
                    options={[
                      { id: "prefs", label: "Preferencias", count: preferences.length },
                      { id: "facts", label: "Sobre ti", count: facts.length },
                      { id: "history", label: "Olvidados", icon: History, count: historyPrefs.length + historyFacts.length },
                    ]}
                  />
                  <div className="flex items-center gap-1.5">
                    {onLearnFromChat && (
                      <Button size="sm" variant="ghost" icon={Sparkles} onClick={handleTriggerLearn} disabled={learningNow}>
                        {learningNow ? "Aprendiendo…" : "Aprender del chat"}
                      </Button>
                    )}
                    {memTab !== "history" && (memTab === "facts" ? onAddFact : onAddPreference) && (
                      <Button
                        size="sm"
                        icon={Plus}
                        aria-expanded={showAddForm}
                        onClick={() => {
                          setShowAddForm((prev) => !prev);
                          setFormError(null);
                          setFormScope(memTab === "facts" ? "perfil" : "global");
                        }}
                      >
                        Añadir
                      </Button>
                    )}
                  </div>
                </div>

                {showAddForm && memTab !== "history" && (
                  <form onSubmit={handleSubmitMemory} className="drw-subcard rounded-xl p-3 bg-well border border-line space-y-2">
                    <label className="block text-xs text-fg-2 space-y-1">
                      <span>{memTab === "facts" ? "Tipo de dato" : "Se aplica a"}</span>
                      <select value={formScope} onChange={(e) => setFormScope(e.target.value)} className={FIELD}>
                        {Object.entries(memTab === "facts" ? FACT_CATEGORIES : AREA_LABELS).map(([id, label]) => (
                          <option key={id} value={id}>
                            {label}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label className="block text-xs text-fg-2 space-y-1">
                      <span>{memTab === "facts" ? "Qué debe saber Ian" : "Qué debe hacer Ian"}</span>
                      <input
                        type="text"
                        value={formText}
                        onChange={(e) => setFormText(e.target.value)}
                        placeholder={
                          memTab === "facts"
                            ? "Ej.: Entreno Hyrox los martes y domingos por la tarde."
                            : "Ej.: Cuando pregunte por la agenda, enséñame la semana."
                        }
                        className={FIELD}
                      />
                    </label>
                    {formError && <p className="text-xs text-ink-rose">{formError}</p>}
                    <div className="flex justify-end gap-2">
                      <Button size="sm" variant="ghost" onClick={() => setShowAddForm(false)}>
                        Cancelar
                      </Button>
                      <Button size="sm" variant="primary" type="submit">
                        Guardar
                      </Button>
                    </div>
                  </form>
                )}

                {memTab === "prefs" &&
                  (preferences.length === 0 ? (
                    <EmptyState title="Aún no hay preferencias aprendidas." />
                  ) : (
                    <ul className="space-y-1.5">
                      {preferences.map((p) => (
                        <li
                          key={p.id}
                          title={`${p.scope}:${p.pref_key}`}
                          className="drw-subcard rounded-xl px-3 py-2.5 bg-fg/[0.03] border border-line flex items-start justify-between gap-2"
                        >
                          <div className="min-w-0 space-y-1">
                            <p className="text-sm text-fg leading-snug">{p.rule_text}</p>
                            <p className="text-[11px] text-fg-3">
                              {areaLabel(p.scope)}
                              {p.valid_from ? ` · desde ${fmtDate(p.valid_from, tz)}` : ""}
                              {p.evidence_count && p.evidence_count > 1 ? ` · confirmada ${p.evidence_count} veces` : ""}
                            </p>
                          </div>
                          {onSupersedePreference && (
                            <IconButton label="Olvidar esta preferencia" size="sm" onClick={() => onSupersedePreference(p.id)}>
                              <Trash2 className="w-3.5 h-3.5" aria-hidden="true" />
                            </IconButton>
                          )}
                        </li>
                      ))}
                    </ul>
                  ))}

                {memTab === "facts" &&
                  (facts.length === 0 ? (
                    <EmptyState title="Aún no hay datos sobre ti." />
                  ) : (
                    <ul className="space-y-1.5">
                      {facts.map((f) => (
                        <li
                          key={f.id}
                          title={`${f.category}:${f.fact_key}`}
                          className="drw-subcard rounded-xl px-3 py-2.5 bg-fg/[0.03] border border-line flex items-start justify-between gap-2"
                        >
                          <div className="min-w-0 space-y-1">
                            <p className="text-sm text-fg leading-snug">{f.summary}</p>
                            <p className="text-[11px] text-fg-3">
                              {FACT_CATEGORIES[f.category] || areaLabel(f.category)}
                              {f.valid_from ? ` · desde ${fmtDate(f.valid_from, tz)}` : ""}
                            </p>
                          </div>
                          {onInvalidateFact && (
                            <IconButton label="Olvidar este dato" size="sm" onClick={() => onInvalidateFact(f.id)}>
                              <Trash2 className="w-3.5 h-3.5" aria-hidden="true" />
                            </IconButton>
                          )}
                        </li>
                      ))}
                    </ul>
                  ))}

                {memTab === "history" &&
                  (historyPrefs.length === 0 && historyFacts.length === 0 ? (
                    <EmptyState title="Ian no ha olvidado nada todavía." />
                  ) : (
                    <ul className="space-y-1.5 max-h-60 overflow-y-auto">
                      {historyPrefs.map((h) => (
                        <li key={`hp-${h.id}`} title={`${h.scope}:${h.pref_key}`} className="drw-subcard rounded-xl px-3 py-2 bg-fg/[0.02] border border-line">
                          <p className="text-sm text-fg-2 line-through">{h.rule_text}</p>
                          <p className="text-[11px] text-fg-3">
                            Preferencia · {areaLabel(h.scope)}
                            {h.valid_until ? ` · olvidada el ${fmtDate(h.valid_until, tz)}` : ""}
                          </p>
                        </li>
                      ))}
                      {historyFacts.map((hf) => (
                        <li key={`hf-${hf.id}`} title={`${hf.category}:${hf.fact_key}`} className="drw-subcard rounded-xl px-3 py-2 bg-fg/[0.02] border border-line">
                          <p className="text-sm text-fg-2 line-through">{hf.summary}</p>
                          <p className="text-[11px] text-fg-3">
                            Dato · {FACT_CATEGORIES[hf.category] || areaLabel(hf.category)}
                            {hf.valid_until ? ` · olvidado el ${fmtDate(hf.valid_until, tz)}` : ""}
                          </p>
                        </li>
                      ))}
                    </ul>
                  ))}
              </Card>
            </section>

            {/* Conversación */}
            <section className="drw-section space-y-3">
              <SectionLabel icon={MessageSquare}>Conversación</SectionLabel>
              <Card className="drw-card p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                <div className="min-w-0">
                  <p className="text-sm text-fg">Limpiar el contexto de la conversación</p>
                  <p className="text-xs text-fg-3">
                    Ian olvida los mensajes de este chat. Tu memoria, notas y agenda no se tocan.
                  </p>
                  {clearedNote && <p className="text-xs text-ink-emerald mt-1">Contexto limpiado.</p>}
                </div>
                {clearArmed ? (
                  <div className="flex items-center gap-1.5 shrink-0" role="group" aria-label="Confirmar limpieza">
                    <Button size="sm" variant="ghost" onClick={() => setClearArmed(false)}>
                      Cancelar
                    </Button>
                    <Button size="sm" variant="danger" icon={Trash2} onClick={confirmClear} autoFocus>
                      Sí, limpiar
                    </Button>
                  </div>
                ) : (
                  <Button size="sm" variant="danger" icon={Trash2} className="shrink-0" onClick={() => setClearArmed(true)}>
                    Limpiar contexto
                  </Button>
                )}
              </Card>
            </section>

            {/* Preferencias del sistema */}
            {autonomy && (
              <Collapsible
                title="Preferencias del sistema"
                icon={SlidersHorizontal}
                hint="Automatismos de Garmin, ciudad para el tiempo… Se cambian solo aquí; los avisos y la apariencia están en Configuración."
              >
                <Toggle
                  label="Automatismos"
                  hint="Vigías que trabajan solos sin gastar tokens mientras esperan"
                  checked={autonomy.config.enabled}
                  disabled={autonomySaving}
                  onChange={(v) => void patchAutonomy({ enabled: v })}
                />
                <div className="space-y-2">
                  <SectionLabel>Garmin</SectionLabel>
                  {(
                    [
                      ["garmin_to_calendar", "Pasar entrenos al calendario", "Con el tiempo y la música que sonaba"],
                      ["garmin_to_obsidian", "Guardar entrenos en tus notas", "Carpeta Gimnasio"],
                      ["garmin_notify", "Avisarme por Telegram tras cada entreno", undefined],
                    ] as const
                  ).map(([key, label, hint]) => (
                    <Toggle
                      key={key}
                      label={label}
                      hint={hint}
                      checked={Boolean(autonomy.config[key])}
                      disabled={autonomySaving}
                      onChange={(v) => void patchAutonomy({ [key]: v })}
                    />
                  ))}
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-3 sm:items-end gap-3">
                  <label className="block text-xs text-fg-2 space-y-1">
                    <span>Calendario de entrenos</span>
                    <select
                      value={autonomy.config.garmin_calendar_name}
                      disabled={autonomySaving}
                      onChange={(e) => void patchAutonomy({ garmin_calendar_name: e.target.value })}
                      className={FIELD}
                    >
                      <option value="">Por defecto</option>
                      {autonomy.available_calendars.map((c) => (
                        <option key={c.id || c.name} value={c.name}>
                          {c.name || c.id}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="block text-xs text-fg-2 space-y-1">
                    <span>Ciudad para el tiempo</span>
                    <input
                      type="text"
                      defaultValue={autonomy.config.default_city}
                      onBlur={(e) => {
                        const val = e.target.value.trim();
                        if (val && val !== autonomy.config.default_city) {
                          void patchAutonomy({ default_city: val });
                        }
                      }}
                      className={FIELD}
                    />
                  </label>
                  <label className="block text-xs text-fg-2 space-y-1">
                    <span>Consulta a Garmin cada (minutos)</span>
                    <input
                      type="number"
                      inputMode="numeric"
                      min={5}
                      max={180}
                      defaultValue={autonomy.config.garmin_poll_minutes}
                      onBlur={(e) => {
                        const num = Math.max(5, Math.min(180, Number(e.target.value) || 20));
                        if (num !== autonomy.config.garmin_poll_minutes) {
                          void patchAutonomy({ garmin_poll_minutes: num });
                        }
                      }}
                      className={`${FIELD} font-mono-tabular`}
                    />
                  </label>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  <Button
                    size="sm"
                    variant="primary"
                    icon={Play}
                    disabled={triggerBusy !== null}
                    onClick={() => void runAutonomyTrigger("garmin_sync", true)}
                  >
                    {triggerBusy === "garmin_sync" ? "Sincronizando…" : "Sincronizar Garmin ahora"}
                  </Button>
                  <Button size="sm" disabled={triggerBusy !== null} onClick={() => void runAutonomyTrigger("all", false)}>
                    <RefreshCw className={`w-3.5 h-3.5 ${triggerBusy === "all" ? "animate-spin" : ""}`} aria-hidden="true" />
                    Revisar tiempo y correo
                  </Button>
                </div>

                {triggerNote && (
                  <p role="status" data-kind="ok" className="drw-note text-xs text-ink-emerald bg-emerald-500/10 border border-emerald-400/20 rounded-xl px-3 py-2">
                    {triggerNote}
                  </p>
                )}

                <p className="text-xs text-fg-3">
                  El resumen de la mañana y los avisos de correo, viajes, lluvia y gastos se programan y pausan en Tareas
                  programadas.
                </p>

                {autonomy.recent_events.length > 0 && (
                  <div className="space-y-2">
                    <SectionLabel>Actividad reciente</SectionLabel>
                    <ul className="space-y-1.5 max-h-48 overflow-y-auto">
                      {autonomy.recent_events.slice(0, 8).map((ev) => (
                        <li
                          key={ev.id}
                          className="drw-subcard flex items-start justify-between gap-2 text-sm px-3 py-2 rounded-xl bg-fg/[0.02] border border-line"
                        >
                          <span className="min-w-0">
                            <span className="text-xs text-fg-3 mr-1.5">{eventSource(ev.source)}</span>
                            <span className="text-fg">{ev.summary || ev.event_key}</span>
                          </span>
                          <span className="text-[11px] text-fg-3 shrink-0">{ev.created_at ? fmtDayTime(ev.created_at, tz) : "—"}</span>
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
              </Collapsible>
            )}

            {/* Desarrollador */}
            <Collapsible title="Desarrollador" icon={Code2} hint="Cronología de cada turno, registro de herramientas y memoria del proceso">
              <div className="space-y-2">
                <SectionLabel>Cronología de la traza</SectionLabel>
                <div className="drw-trace"><TraceWaterfall traces={data.recent_traces || []} /></div>
              </div>

              <div className="space-y-2">
                <SectionLabel>Registro de herramientas</SectionLabel>
                {data.recent_tools.length === 0 ? (
                  <EmptyState title="Sin herramientas usadas todavía." />
                ) : (
                  <ul className="space-y-1.5 max-h-72 overflow-y-auto">
                    {data.recent_tools.map((t, idx) => (
                      <li key={`${t.created_at}-${idx}`} className="drw-subcard rounded-xl bg-fg/[0.02] border border-line">
                        <details className="group">
                          <summary className={`cursor-pointer list-none flex items-center justify-between gap-2 px-3 py-2 rounded-xl ${FOCUS}`}>
                            <span className="min-w-0">
                              <span className="block text-sm text-fg truncate first-letter:uppercase">{humanToolLabel(t.tool_name)}</span>
                              <span className="block text-[11px] text-fg-3 truncate">
                                {areaLabel(t.agent_name)} · <span className="font-mono-tabular">{t.tool_name}</span>
                                {t.created_at ? ` · ${fmtTime(t.created_at, tz)}` : ""}
                              </span>
                            </span>
                            <span
                              className={`px-2 py-0.5 rounded-full text-[11px] shrink-0 ${
                                t.status === "error" ? "bg-rose-500/15 text-ink-rose" : "bg-emerald-500/15 text-ink-emerald"
                              }`}
                            >
                              {t.status === "error" ? "Error" : "Correcto"}
                            </span>
                          </summary>
                          <pre className="mx-3 mb-3 max-h-48 overflow-auto rounded-lg bg-well border border-line p-2 text-[11px] text-fg-2 font-mono-tabular whitespace-pre-wrap break-all">
                            {t.result_preview || "—"}
                          </pre>
                        </details>
                      </li>
                    ))}
                  </ul>
                )}
              </div>

              <div className="space-y-2">
                <SectionLabel
                  right={
                    data.context_snapshot?.updated_at ? (
                      <span className="text-xs text-fg-3">actualizada a las {fmtTime(data.context_snapshot.updated_at, tz)}</span>
                    ) : undefined
                  }
                >
                  Memoria del proceso
                </SectionLabel>
                {data.context_snapshot?.prompt_block ? (
                  <pre className="max-h-56 overflow-auto rounded-xl bg-well border border-line p-3 text-[11px] text-fg-2 font-mono-tabular whitespace-pre-wrap">
                    {data.context_snapshot.prompt_block}
                  </pre>
                ) : (
                  <p className="text-xs text-fg-3">—</p>
                )}
              </div>

              <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-xs">
                <dt className="text-fg-3">Zona horaria</dt>
                <dd className="text-fg-2 font-mono-tabular truncate">{data.services.timezone || "—"}</dd>
                <dt className="text-fg-3">Carpeta de notas</dt>
                <dd className="text-fg-2 font-mono-tabular truncate" title={data.services.vault_path}>
                  {data.services.vault_path || "—"}
                </dd>
                <dt className="text-fg-3">Proveedores</dt>
                <dd className="text-fg-2 truncate">
                  {data.services.llm_mode} · {data.services.google_mode}
                </dd>
              </dl>
            </Collapsible>
          </>
        )}
      </div>
    </div>
  );
};

export const BackendDrawer: React.FC<BackendDrawerProps> = ({ open, onClose, ...rest }) => (
  <DrawerShell open={open} onClose={onClose} labelledBy="backend-drawer-title" maxWidthClass="max-w-2xl">
    <BackendPanel open={open} onClose={onClose} {...rest} />
  </DrawerShell>
);
