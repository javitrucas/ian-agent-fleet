import React, { useCallback, useEffect, useState } from "react";
import { Activity, Brain, Database, Gauge, History, Play, Plus, RefreshCw, Sparkles, Trash2, X } from "lucide-react";
import type { AutonomyConfig, AutonomyStatusResponse, BackendOverviewResponse } from "../types";
import { AgentTitle } from "./AgentTitle";
import { TraceWaterfall } from "./TraceWaterfall";
import { ConfirmClearButton, DrawerShell } from "./uiMotion";

interface BackendDrawerProps {
  open: boolean;
  loading: boolean;
  data: BackendOverviewResponse | null;
  onRefresh: () => void;
  onClearHistory: () => void;
  onLearnFromChat?: () => Promise<void>;
  onAddPreference?: (payload: { scope: string; pref_key: string; rule_text: string }) => Promise<void>;
  onSupersedePreference?: (id: number) => Promise<void>;
  onAddFact?: (payload: { category: string; fact_key: string; summary: string }) => Promise<void>;
  onInvalidateFact?: (id: number) => Promise<void>;
  onClose: () => void;
}

export const BackendDrawer: React.FC<BackendDrawerProps> = ({
  open,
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
}) => {
  const [memTab, setMemTab] = useState<"prefs" | "facts" | "history">("prefs");
  const [learningNow, setLearningNow] = useState(false);
  const [showAddForm, setShowAddForm] = useState(false);
  const [formScope, setFormScope] = useState("global");
  const [formKey, setFormKey] = useState("");
  const [formText, setFormText] = useState("");
  const [formError, setFormError] = useState<string | null>(null);
  const [autonomy, setAutonomy] = useState<AutonomyStatusResponse | null>(null);
  const [autonomySaving, setAutonomySaving] = useState(false);
  const [triggerBusy, setTriggerBusy] = useState<string | null>(null);
  const [triggerNote, setTriggerNote] = useState<string | null>(null);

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
              ? `Garmin: ${syncedCount} entreno(s) sincronizado(s) con clima + Spotify.`
              : `Garmin (${status}): ${String(results.garmin_sync.reason || "sin cambios")}`
          );
        } else {
          setTriggerNote("Revisión proactiva completada.");
        }
      }
    } finally {
      setTriggerBusy(null);
    }
  };

  const facts = data?.facts || [];
  const historyPrefs = data?.history_preferences || [];
  const historyFacts = data?.history_facts || [];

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
    const keyClean = formKey.trim() || `regla_${Date.now()}`;
    const textClean = formText.trim();
    if (textClean.length < 10) {
      setFormError("Escribe al menos 10 caracteres claros para evitar ruido en memoria.");
      return;
    }
    try {
      if (memTab === "facts" && onAddFact) {
        await onAddFact({ category: formScope, fact_key: keyClean, summary: textClean });
      } else if (onAddPreference) {
        await onAddPreference({ scope: formScope, pref_key: keyClean, rule_text: textClean });
      }
      setFormKey("");
      setFormText("");
      setShowAddForm(false);
    } catch (err) {
      setFormError(err instanceof Error ? err.message : "No se pudo guardar.");
    }
  };
  return (
    <DrawerShell open={open} onClose={onClose} labelledBy="backend-drawer-title" maxWidthClass="max-w-3xl">
      <div className="flex items-center justify-between px-6 py-5 border-b border-fg/10">
        <div className="flex items-center gap-3">
          <div className="w-8 h-8 rounded-xl bg-violet-500/15 border border-violet-400/30 flex items-center justify-center text-ink-indigo">
            <Database className="w-4 h-4" aria-hidden="true" />
          </div>
          <div>
            <h2 id="backend-drawer-title" className="font-display text-lg font-semibold text-fg">
              Gestión & Backend
            </h2>
            <p className="text-xs text-fg-2">Consumo, logs SQLite, herramientas y estado de la flota</p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <ConfirmClearButton onConfirm={onClearHistory} variant="pill" />
          <button
            type="button"
            onClick={onRefresh}
            aria-label="Actualizar telemetría"
            className="pressable p-2 rounded-lg text-fg-2 hover:text-fg hover:bg-fg/5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400/70"
            title="Actualizar"
          >
            <RefreshCw className={`w-4 h-4 ${loading ? "animate-spin" : ""}`} aria-hidden="true" />
          </button>
          <button
            type="button"
            onClick={onClose}
            aria-label="Cerrar panel de backend"
            className="pressable p-2 rounded-lg text-fg-2 hover:text-fg hover:bg-fg/5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400/70"
            title="Cerrar (Esc)"
          >
            <X className="w-4 h-4" aria-hidden="true" />
          </button>
        </div>
      </div>

      <div className="flex-1 overflow-y-auto p-6 space-y-6">
        {!data ? (
          <p className="text-sm text-fg-2 text-center py-12">Cargando telemetría del backend…</p>
        ) : (
          <>
            {/* Services & Totals */}
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
              <div className="glass-pill rounded-2xl p-3.5">
                <p className="text-[11px] text-fg-2">Proveedor LLM</p>
                <p className="text-xs font-semibold text-fg mt-1">{data.services.llm_mode}</p>
              </div>
              <div className="glass-pill rounded-2xl p-3.5">
                <p className="text-[11px] text-fg-2">Google APIs</p>
                <p className="text-xs font-semibold text-fg mt-1">{data.services.google_mode}</p>
              </div>
              <div className="glass-pill rounded-2xl p-3.5">
                <p className="text-[11px] text-fg-2">Tokens Totales</p>
                <p className="text-xs font-mono-tabular text-ink-sky mt-1">
                  {data.totals.input_tokens.toLocaleString("es-ES")} / {data.totals.output_tokens.toLocaleString("es-ES")}
                </p>
              </div>
              <div className="glass-pill rounded-2xl p-3.5">
                <p className="text-[11px] text-fg-2">Coste Estimado</p>
                <p className="text-xs font-mono-tabular text-ink-emerald mt-1">
                  ${data.totals.estimated_cost_usd.toFixed(5)}
                </p>
              </div>
            </div>

            {/* By agent & model breakdown */}
            <div className="glass-pill rounded-2xl p-4">
              <h3 className="text-xs uppercase tracking-wider text-fg-2 mb-3 flex items-center gap-1.5">
                <Activity className="w-3.5 h-3.5" aria-hidden="true" /> Consumo por Agente y Modelo
              </h3>
              {data.by_agent_model.length === 0 ? (
                <p className="text-xs text-fg-2">Aún no hay ejecuciones registradas.</p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-xs">
                    <thead>
                      <tr className="text-left text-fg-2 border-b border-fg/10">
                        <th className="py-2 pr-3">Agente</th>
                        <th className="py-2 pr-3">Modelo</th>
                        <th className="py-2 pr-3 text-right">Turnos</th>
                        <th className="py-2 pr-3 text-right">Tokens In/Out</th>
                        <th className="py-2 text-right">Coste Est.</th>
                      </tr>
                    </thead>
                    <tbody>
                      {data.by_agent_model.map((row, idx) => (
                        <tr key={idx} className="border-b border-fg/5 last:border-0">
                          <td className="py-2 pr-3">
                            <AgentTitle name={row.display_name} profession={row.profession} color={row.color} compact />
                          </td>
                          <td className="py-2 pr-3 font-mono-tabular text-fg-2">{row.model_name}</td>
                          <td className="py-2 pr-3 text-right font-mono-tabular">{row.runs_count}</td>
                          <td className="py-2 pr-3 text-right font-mono-tabular text-fg-2">
                            {row.input_tokens.toLocaleString("es-ES")} / {row.output_tokens.toLocaleString("es-ES")}
                          </td>
                          <td className="py-2 text-right font-mono-tabular text-ink-emerald">
                            ${row.estimated_cost_usd.toFixed(5)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>

            {/* Observability Waterfall (TTFT, routing, spans) */}
            <div className="glass-pill rounded-2xl p-4 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-xs uppercase tracking-wider text-fg-2 font-semibold flex items-center gap-1.5">
                  <Gauge className="w-3.5 h-3.5 text-ink-amber" aria-hidden="true" />
                  Observabilidad · Waterfall de Latencia
                </h3>
                {data.context_snapshot?.updated_at && (
                  <span className="text-[10.5px] font-mono-tabular text-fg-2">
                    Snapshot RAM: {String(data.context_snapshot.updated_at).slice(11, 19)}
                  </span>
                )}
              </div>
              <TraceWaterfall traces={data.recent_traces || []} />
            </div>

            {/* Hybrid Memory & Learning */}
            <div className="glass-pill rounded-2xl p-4 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-xs uppercase tracking-wider text-fg-2 flex items-center gap-1.5">
                  <Brain className="w-3.5 h-3.5 text-ink-rose" aria-hidden="true" /> Memoria Híbrida
                </h3>
                <div className="flex items-center gap-1.5">
                  {onLearnFromChat && (
                    <button
                      type="button"
                      onClick={handleTriggerLearn}
                      disabled={learningNow}
                      className="pressable px-2.5 py-1 rounded-lg bg-pink-500/15 hover:bg-pink-500/25 border border-pink-400/30 text-[11px] text-ink-rose disabled:opacity-40"
                    >
                      {learningNow ? "Aprendiendo…" : "Analizar chat"}
                    </button>
                  )}
                  {(onAddPreference || onAddFact) && (
                    <button
                      type="button"
                      onClick={() => {
                        setShowAddForm((prev) => !prev);
                        setFormError(null);
                        setFormScope(memTab === "facts" ? "perfil" : "global");
                      }}
                      className="pressable px-2 py-1 rounded-lg bg-fg/5 hover:bg-fg/10 border border-fg/10 text-[11px] text-fg flex items-center gap-1"
                    >
                      <Plus className="w-3 h-3" /> Añadir
                    </button>
                  )}
                </div>
              </div>

              <div className="flex items-center gap-1.5 text-[11px]">
                <button
                  type="button"
                  onClick={() => setMemTab("prefs")}
                  className={`px-2.5 py-1 rounded-lg border transition-colors ${
                    memTab === "prefs"
                      ? "bg-pink-500/20 border-pink-400/35 text-ink-rose"
                      : "bg-fg/[0.02] border-fg/10 text-fg-2 hover:text-fg"
                  }`}
                >
                  Preferencias ({data.preferences.length})
                </button>
                <button
                  type="button"
                  onClick={() => setMemTab("facts")}
                  className={`px-2.5 py-1 rounded-lg border transition-colors ${
                    memTab === "facts"
                      ? "bg-sky-500/20 border-sky-400/35 text-ink-sky"
                      : "bg-fg/[0.02] border-fg/10 text-fg-2 hover:text-fg"
                  }`}
                >
                  Hechos ({facts.length})
                </button>
                <button
                  type="button"
                  onClick={() => setMemTab("history")}
                  className={`px-2.5 py-1 rounded-lg border transition-colors flex items-center gap-1 ${
                    memTab === "history"
                      ? "bg-amber-500/20 border-amber-400/35 text-ink-amber"
                      : "bg-fg/[0.02] border-fg/10 text-fg-2 hover:text-fg"
                  }`}
                >
                  <History className="w-3 h-3" />
                  Caducadas ({historyPrefs.length + historyFacts.length})
                </button>
              </div>

              {showAddForm && memTab !== "history" && (
                <form onSubmit={handleSubmitMemory} className="rounded-xl p-3 bg-fg/[0.03] border border-fg/10 space-y-2">
                  <div className="grid grid-cols-2 gap-2">
                    <select
                      value={formScope}
                      onChange={(e) => setFormScope(e.target.value)}
                      className="rounded-lg bg-popover border border-fg/10 px-2.5 py-1.5 text-xs text-fg"
                    >
                      {memTab === "facts" ? (
                        <>
                          <option value="perfil">perfil</option>
                          <option value="rutina">rutina</option>
                          <option value="objetivo">objetivo</option>
                          <option value="salud">salud</option>
                          <option value="gusto">gusto</option>
                          <option value="contexto">contexto</option>
                        </>
                      ) : (
                        <>
                          <option value="global">global</option>
                          <option value="orchestrator">orchestrator</option>
                          <option value="calendar">agenda</option>
                          <option value="librarian">notas</option>
                          <option value="finance">finanzas</option>
                          <option value="memory">memoria</option>
                          <option value="music">música</option>
                          <option value="trainer">entreno</option>
                          <option value="graphics">Natalia</option>
                          <option value="browser">Elias</option>
                          <option value="engineer">Valencia</option>
                        </>
                      )}
                    </select>
                    <input
                      type="text"
                      value={formKey}
                      onChange={(e) => setFormKey(e.target.value)}
                      placeholder={memTab === "facts" ? "clave_hecho (ej: rutina_hyrox)" : "clave_regla (ej: vista_semanal)"}
                      className="rounded-lg bg-popover border border-fg/10 px-2.5 py-1.5 text-xs text-fg placeholder:text-fg-3"
                    />
                  </div>
                  <input
                    type="text"
                    value={formText}
                    onChange={(e) => setFormText(e.target.value)}
                    placeholder={
                      memTab === "facts"
                        ? "Ej: Entreno Hyrox los martes y domingos por la tarde."
                        : "Ej: Cuando pregunte por agenda en general, mostrar vista semanal."
                    }
                    className="w-full rounded-lg bg-popover border border-fg/10 px-2.5 py-1.5 text-xs text-fg placeholder:text-fg-3"
                  />
                  {formError && <p className="text-[11px] text-ink-rose">{formError}</p>}
                  <div className="flex justify-end gap-2">
                    <button
                      type="button"
                      onClick={() => setShowAddForm(false)}
                      className="px-2.5 py-1 rounded-lg text-[11px] text-fg-2 hover:text-fg"
                    >
                      Cancelar
                    </button>
                    <button
                      type="submit"
                      className="px-3 py-1 rounded-lg bg-pink-500/25 border border-pink-400/40 text-[11px] text-ink-rose"
                    >
                      Guardar en memoria
                    </button>
                  </div>
                </form>
              )}

              {memTab === "prefs" && (
                data.preferences.length === 0 ? (
                  <p className="text-xs text-fg-2">Sin preferencias aprendidas todavía.</p>
                ) : (
                  <div className="space-y-1.5">
                    {data.preferences.map((p) => (
                      <div
                        key={p.id}
                        className="text-xs bg-fg/[0.03] rounded-xl px-3 py-2 border border-fg/5 flex items-center justify-between gap-2"
                      >
                        <div className="min-w-0">
                          <span className="text-ink-rose font-mono-tabular mr-2">
                            [{p.scope}:{p.pref_key}]
                          </span>
                          <span className="text-fg">{p.rule_text}</span>
                          {p.evidence_count && p.evidence_count > 1 && (
                            <span className="ml-2 text-[10px] text-ink-emerald font-mono-tabular">x{p.evidence_count}</span>
                          )}
                        </div>
                        {onSupersedePreference && (
                          <button
                            type="button"
                            onClick={() => onSupersedePreference(p.id)}
                            title="Caducar regla"
                            className="p-1 rounded-lg text-fg-3 hover:text-ink-rose hover:bg-fg/5 shrink-0"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        )}
                      </div>
                    ))}
                  </div>
                )
              )}

              {memTab === "facts" && (
                facts.length === 0 ? (
                  <p className="text-xs text-fg-2">Sin hechos personales atómicos registrados todavía.</p>
                ) : (
                  <div className="space-y-1.5">
                    {facts.map((f) => (
                      <div
                        key={f.id}
                        className="text-xs bg-fg/[0.03] rounded-xl px-3 py-2 border border-fg/5 flex items-center justify-between gap-2"
                      >
                        <div className="min-w-0">
                          <span className="text-ink-sky font-mono-tabular mr-2">
                            [{f.category}:{f.fact_key}]
                          </span>
                          <span className="text-fg">{f.summary}</span>
                          <span className="ml-2 text-[10px] text-fg-3">
                            desde {String(f.valid_from || "").slice(0, 10)}
                          </span>
                        </div>
                        {onInvalidateFact && (
                          <button
                            type="button"
                            onClick={() => onInvalidateFact(f.id)}
                            title="Caducar hecho"
                            className="p-1 rounded-lg text-fg-3 hover:text-ink-rose hover:bg-fg/5 shrink-0"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        )}
                      </div>
                    ))}
                  </div>
                )
              )}

              {memTab === "history" && (
                historyPrefs.length === 0 && historyFacts.length === 0 ? (
                  <p className="text-xs text-fg-2">Sin reglas ni hechos caducados aún.</p>
                ) : (
                  <div className="space-y-1.5 max-h-48 overflow-y-auto">
                    {historyPrefs.map((h) => (
                      <div key={`hp-${h.id}`} className="text-xs bg-fg/[0.015] rounded-xl px-3 py-2 border border-fg/5 opacity-70">
                        <span className="text-fg-2 font-mono-tabular mr-2">[{h.scope}:{h.pref_key}]</span>
                        <span className="line-through text-fg-2">{h.rule_text}</span>
                      </div>
                    ))}
                    {historyFacts.map((hf) => (
                      <div key={`hf-${hf.id}`} className="text-xs bg-fg/[0.015] rounded-xl px-3 py-2 border border-fg/5 opacity-70">
                        <span className="text-fg-2 font-mono-tabular mr-2">[hecho:{hf.fact_key}]</span>
                        <span className="line-through text-fg-2">{hf.summary}</span>
                      </div>
                    ))}
                  </div>
                )
              )}
            </div>

            {/* Proactive Autonomy & Event Triggers */}
            {autonomy && (
              <div className="glass-pill rounded-2xl p-4 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <Sparkles className="w-4 h-4 text-ink-amber" />
                    <h3 className="text-xs uppercase tracking-wider text-fg-2 font-semibold">
                      Autonomía y Vigías Proactivos (0 tokens en espera)
                    </h3>
                  </div>
                  <button
                    type="button"
                    disabled={autonomySaving}
                    onClick={() => void patchAutonomy({ enabled: !autonomy.config.enabled })}
                    className={`px-2.5 py-1 rounded-full text-[11px] font-medium border transition-colors ${
                      autonomy.config.enabled
                        ? "bg-emerald-500/20 text-ink-emerald border-emerald-400/30"
                        : "bg-fg/5 text-fg-2 border-fg/10"
                    }`}
                  >
                    {autonomy.config.enabled ? "Motor activo" : "Motor pausado"}
                  </button>
                </div>

                <p className="text-[11px] text-fg-2">
                  Correo, viajes, lluvia en entrenos, gastos y el resto de automáticas se programan y pausan en{" "}
                  <span className="text-fg">Más → Tareas programadas</span>.
                </p>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 text-xs">
                  {(
                    [
                      ["garmin_to_calendar", "Garmin → Calendario (clima + Spotify)"],
                      ["garmin_to_obsidian", "Garmin → Obsidian (Gimnasio/)"],
                      ["garmin_notify", "Avisar en Telegram tras cada entreno"],
                    ] as const
                  ).map(([key, label]) => {
                    const active = Boolean(autonomy.config[key]);
                    return (
                      <button
                        key={key}
                        type="button"
                        disabled={autonomySaving}
                        onClick={() => void patchAutonomy({ [key]: !active })}
                        className={`flex items-center justify-between gap-2 px-3 py-2 rounded-xl border text-left transition-colors ${
                          active
                            ? "bg-cyan-500/10 border-cyan-400/25 text-fg"
                            : "bg-fg/[0.02] border-fg/10 text-fg-2"
                        }`}
                      >
                        <span className="truncate">{label}</span>
                        <span
                          className={`text-[10px] px-1.5 py-0.5 rounded-full shrink-0 ${
                            active ? "bg-emerald-500/25 text-ink-emerald" : "bg-fg/10 text-fg-2"
                          }`}
                        >
                          {active ? "ON" : "OFF"}
                        </span>
                      </button>
                    );
                  })}
                </div>

                <p className="text-[11px] text-fg-2">
                  El briefing ahora es un schedule (Programación): créalo o edítalo allí con la hora y los días que quieras.
                </p>

                <div className="grid grid-cols-1 sm:grid-cols-3 gap-2 text-xs">
                  <label className="flex flex-col gap-1 text-[11px] text-fg-2">
                    Calendario entrenos
                    <select
                      value={autonomy.config.garmin_calendar_name}
                      disabled={autonomySaving}
                      onChange={(e) => void patchAutonomy({ garmin_calendar_name: e.target.value })}
                      className="rounded-xl bg-popover border border-fg/15 px-2.5 py-1.5 text-xs text-fg focus:outline-none focus:border-cyan-400/50"
                    >
                      <option value="">Por defecto (.env)</option>
                      {autonomy.available_calendars.map((c) => (
                        <option key={c.id || c.name} value={c.name}>
                          {c.name || c.id}
                        </option>
                      ))}
                    </select>
                  </label>

                  <label className="flex flex-col gap-1 text-[11px] text-fg-2">
                    Ciudad clima por defecto
                    <input
                      type="text"
                      defaultValue={autonomy.config.default_city}
                      onBlur={(e) => {
                        const val = e.target.value.trim();
                        if (val && val !== autonomy.config.default_city) {
                          void patchAutonomy({ default_city: val });
                        }
                      }}
                      className="rounded-xl bg-fg/5 border border-fg/15 px-2.5 py-1.5 text-xs text-fg focus:outline-none focus:border-cyan-400/50"
                    />
                  </label>

                  <label className="flex flex-col gap-1 text-[11px] text-fg-2">
                    Polling Garmin (min)
                    <input
                      type="number"
                      min={5}
                      max={180}
                      defaultValue={autonomy.config.garmin_poll_minutes}
                      onBlur={(e) => {
                        const num = Math.max(5, Math.min(180, Number(e.target.value) || 20));
                        if (num !== autonomy.config.garmin_poll_minutes) {
                          void patchAutonomy({ garmin_poll_minutes: num });
                        }
                      }}
                      className="rounded-xl bg-fg/5 border border-fg/15 px-2.5 py-1.5 text-xs text-fg font-mono-tabular focus:outline-none focus:border-cyan-400/50"
                    />
                  </label>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    disabled={triggerBusy !== null}
                    onClick={() => void runAutonomyTrigger("garmin_sync", true)}
                    className="inline-flex items-center gap-1.5 text-xs px-3 py-1.5 rounded-xl bg-amber-500/15 hover:bg-amber-500/25 text-ink-amber border border-amber-400/30 disabled:opacity-50"
                  >
                    <Play className="w-3.5 h-3.5" />
                    {triggerBusy === "garmin_sync" ? "Sincronizando..." : "Sincronizar Garmin ahora"}
                  </button>
                  <button
                    type="button"
                    disabled={triggerBusy !== null}
                    onClick={() => void runAutonomyTrigger("all", false)}
                    className="inline-flex items-center gap-1.5 text-xs px-3 py-1.5 rounded-xl bg-fg/5 hover:bg-fg/10 text-fg border border-fg/15 disabled:opacity-50"
                  >
                    <RefreshCw className={`w-3.5 h-3.5 ${triggerBusy === "all" ? "animate-spin" : ""}`} />
                    Revisar Clima & Gmail
                  </button>
                </div>

                {triggerNote && (
                  <p className="text-[11px] text-ink-emerald bg-emerald-500/10 border border-emerald-400/20 rounded-xl px-3 py-1.5">
                    {triggerNote}
                  </p>
                )}

                {autonomy.recent_events.length > 0 && (
                  <div className="space-y-1.5 max-h-40 overflow-y-auto pt-1 border-t border-fg/10">
                    {autonomy.recent_events.slice(0, 8).map((ev) => (
                      <div
                        key={ev.id}
                        className="flex items-center justify-between gap-2 text-xs px-3 py-1.5 rounded-xl bg-fg/[0.02] border border-fg/5"
                      >
                        <div className="min-w-0">
                          <span className="font-mono-tabular text-ink-amber mr-2">[{ev.source}]</span>
                          <span className="text-fg">{ev.summary || ev.event_key}</span>
                        </div>
                        <span className="text-[10px] text-fg-3 shrink-0">
                          {String(ev.created_at || "").slice(0, 16).replace("T", " ")}
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}

            {/* Recent Tool Calls */}
            <div className="glass-pill rounded-2xl p-4">
              <h3 className="text-xs uppercase tracking-wider text-fg-2 mb-2">
                Registro de Herramientas Recientes
              </h3>
              <div className="space-y-1.5 max-h-64 overflow-y-auto">
                {data.recent_tools.map((t, idx) => (
                  <div
                    key={idx}
                    className="flex items-center justify-between gap-2 text-xs px-3 py-2 rounded-xl bg-fg/[0.02] border border-fg/5"
                  >
                    <div className="min-w-0">
                      <span className="font-mono-tabular text-ink-sky mr-2">[{t.agent_name}]</span>
                      <span className="font-medium text-fg">{t.tool_name}</span>
                      <p className="text-[11px] text-fg-2 truncate mt-0.5">{t.result_preview}</p>
                    </div>
                    <span
                      className={`px-2 py-0.5 rounded-full text-[10px] shrink-0 ${
                        t.status === "error"
                          ? "bg-rose-500/20 text-ink-rose"
                          : "bg-emerald-500/20 text-ink-emerald"
                      }`}
                    >
                      {t.status}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          </>
        )}
      </div>
    </DrawerShell>
  );
};
