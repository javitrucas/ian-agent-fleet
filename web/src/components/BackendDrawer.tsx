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
        } else if (triggerName === "morning_briefing") {
          setTriggerNote("Briefing generado y enviado a tu Buzón / Telegram.");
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
      <div className="flex items-center justify-between px-6 py-5 border-b border-white/10">
        <div className="flex items-center gap-3">
          <div className="w-8 h-8 rounded-xl bg-violet-500/15 border border-violet-400/30 flex items-center justify-center text-violet-300">
            <Database className="w-4 h-4" aria-hidden="true" />
          </div>
          <div>
            <h2 id="backend-drawer-title" className="font-display text-lg font-semibold text-white">
              Gestión & Backend
            </h2>
            <p className="text-xs text-slate-400">Consumo, logs SQLite, herramientas y estado de la flota</p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <ConfirmClearButton onConfirm={onClearHistory} variant="pill" />
          <button
            type="button"
            onClick={onRefresh}
            aria-label="Actualizar telemetría"
            className="pressable p-2 rounded-lg text-slate-400 hover:text-white hover:bg-white/5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400/70"
            title="Actualizar"
          >
            <RefreshCw className={`w-4 h-4 ${loading ? "animate-spin" : ""}`} aria-hidden="true" />
          </button>
          <button
            type="button"
            onClick={onClose}
            aria-label="Cerrar panel de backend"
            className="pressable p-2 rounded-lg text-slate-400 hover:text-white hover:bg-white/5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400/70"
            title="Cerrar (Esc)"
          >
            <X className="w-4 h-4" aria-hidden="true" />
          </button>
        </div>
      </div>

      <div className="flex-1 overflow-y-auto p-6 space-y-6">
        {!data ? (
          <p className="text-sm text-slate-400 text-center py-12">Cargando telemetría del backend…</p>
        ) : (
          <>
            {/* Services & Totals */}
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
              <div className="glass-pill rounded-2xl p-3.5">
                <p className="text-[11px] text-slate-400">Proveedor LLM</p>
                <p className="text-xs font-semibold text-white mt-1">{data.services.llm_mode}</p>
              </div>
              <div className="glass-pill rounded-2xl p-3.5">
                <p className="text-[11px] text-slate-400">Google APIs</p>
                <p className="text-xs font-semibold text-white mt-1">{data.services.google_mode}</p>
              </div>
              <div className="glass-pill rounded-2xl p-3.5">
                <p className="text-[11px] text-slate-400">Tokens Totales</p>
                <p className="text-xs font-mono-tabular text-cyan-300 mt-1">
                  {data.totals.input_tokens.toLocaleString("es-ES")} / {data.totals.output_tokens.toLocaleString("es-ES")}
                </p>
              </div>
              <div className="glass-pill rounded-2xl p-3.5">
                <p className="text-[11px] text-slate-400">Coste Estimado</p>
                <p className="text-xs font-mono-tabular text-emerald-300 mt-1">
                  ${data.totals.estimated_cost_usd.toFixed(5)}
                </p>
              </div>
            </div>

            {/* By agent & model breakdown */}
            <div className="glass-pill rounded-2xl p-4">
              <h3 className="text-xs uppercase tracking-wider text-slate-400 mb-3 flex items-center gap-1.5">
                <Activity className="w-3.5 h-3.5" aria-hidden="true" /> Consumo por Agente y Modelo
              </h3>
              {data.by_agent_model.length === 0 ? (
                <p className="text-xs text-slate-400">Aún no hay ejecuciones registradas.</p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-xs">
                    <thead>
                      <tr className="text-left text-slate-400 border-b border-white/10">
                        <th className="py-2 pr-3">Agente</th>
                        <th className="py-2 pr-3">Modelo</th>
                        <th className="py-2 pr-3 text-right">Turnos</th>
                        <th className="py-2 pr-3 text-right">Tokens In/Out</th>
                        <th className="py-2 text-right">Coste Est.</th>
                      </tr>
                    </thead>
                    <tbody>
                      {data.by_agent_model.map((row, idx) => (
                        <tr key={idx} className="border-b border-white/5 last:border-0">
                          <td className="py-2 pr-3">
                            <AgentTitle name={row.display_name} profession={row.profession} color={row.color} compact />
                          </td>
                          <td className="py-2 pr-3 font-mono-tabular text-slate-300">{row.model_name}</td>
                          <td className="py-2 pr-3 text-right font-mono-tabular">{row.runs_count}</td>
                          <td className="py-2 pr-3 text-right font-mono-tabular text-slate-300">
                            {row.input_tokens.toLocaleString("es-ES")} / {row.output_tokens.toLocaleString("es-ES")}
                          </td>
                          <td className="py-2 text-right font-mono-tabular text-emerald-300">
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
                <h3 className="text-xs uppercase tracking-wider text-slate-300 font-semibold flex items-center gap-1.5">
                  <Gauge className="w-3.5 h-3.5 text-amber-300" aria-hidden="true" />
                  Observabilidad · Waterfall de Latencia
                </h3>
                {data.context_snapshot?.updated_at && (
                  <span className="text-[10.5px] font-mono-tabular text-slate-400">
                    Snapshot RAM: {String(data.context_snapshot.updated_at).slice(11, 19)}
                  </span>
                )}
              </div>
              <TraceWaterfall traces={data.recent_traces || []} />
            </div>

            {/* Hybrid Memory & Learning (Maia) */}
            <div className="glass-pill rounded-2xl p-4 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-xs uppercase tracking-wider text-slate-300 flex items-center gap-1.5">
                  <Brain className="w-3.5 h-3.5 text-pink-400" aria-hidden="true" /> Memoria Híbrida · Maia
                </h3>
                <div className="flex items-center gap-1.5">
                  {onLearnFromChat && (
                    <button
                      type="button"
                      onClick={handleTriggerLearn}
                      disabled={learningNow}
                      className="pressable px-2.5 py-1 rounded-lg bg-pink-500/15 hover:bg-pink-500/25 border border-pink-400/30 text-[11px] text-pink-200 disabled:opacity-40"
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
                      className="pressable px-2 py-1 rounded-lg bg-white/5 hover:bg-white/10 border border-white/10 text-[11px] text-slate-200 flex items-center gap-1"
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
                      ? "bg-pink-500/20 border-pink-400/35 text-pink-200"
                      : "bg-white/[0.02] border-white/10 text-slate-400 hover:text-white"
                  }`}
                >
                  Preferencias ({data.preferences.length})
                </button>
                <button
                  type="button"
                  onClick={() => setMemTab("facts")}
                  className={`px-2.5 py-1 rounded-lg border transition-colors ${
                    memTab === "facts"
                      ? "bg-sky-500/20 border-sky-400/35 text-sky-200"
                      : "bg-white/[0.02] border-white/10 text-slate-400 hover:text-white"
                  }`}
                >
                  Hechos ({facts.length})
                </button>
                <button
                  type="button"
                  onClick={() => setMemTab("history")}
                  className={`px-2.5 py-1 rounded-lg border transition-colors flex items-center gap-1 ${
                    memTab === "history"
                      ? "bg-amber-500/20 border-amber-400/35 text-amber-200"
                      : "bg-white/[0.02] border-white/10 text-slate-400 hover:text-white"
                  }`}
                >
                  <History className="w-3 h-3" />
                  Caducadas ({historyPrefs.length + historyFacts.length})
                </button>
              </div>

              {showAddForm && memTab !== "history" && (
                <form onSubmit={handleSubmitMemory} className="rounded-xl p-3 bg-white/[0.03] border border-white/10 space-y-2">
                  <div className="grid grid-cols-2 gap-2">
                    <select
                      value={formScope}
                      onChange={(e) => setFormScope(e.target.value)}
                      className="rounded-lg bg-slate-950/70 border border-white/10 px-2.5 py-1.5 text-xs text-white"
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
                          <option value="calendar">calendar</option>
                          <option value="librarian">librarian</option>
                          <option value="finance">finance</option>
                          <option value="engineer">engineer</option>
                          <option value="graphics">graphics</option>
                          <option value="memory">memory</option>
                          <option value="music">music</option>
                          <option value="trainer">trainer</option>
                        </>
                      )}
                    </select>
                    <input
                      type="text"
                      value={formKey}
                      onChange={(e) => setFormKey(e.target.value)}
                      placeholder={memTab === "facts" ? "clave_hecho (ej: rutina_hyrox)" : "clave_regla (ej: vista_semanal)"}
                      className="rounded-lg bg-slate-950/70 border border-white/10 px-2.5 py-1.5 text-xs text-white placeholder:text-slate-500"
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
                    className="w-full rounded-lg bg-slate-950/70 border border-white/10 px-2.5 py-1.5 text-xs text-white placeholder:text-slate-500"
                  />
                  {formError && <p className="text-[11px] text-rose-300">{formError}</p>}
                  <div className="flex justify-end gap-2">
                    <button
                      type="button"
                      onClick={() => setShowAddForm(false)}
                      className="px-2.5 py-1 rounded-lg text-[11px] text-slate-400 hover:text-white"
                    >
                      Cancelar
                    </button>
                    <button
                      type="submit"
                      className="px-3 py-1 rounded-lg bg-pink-500/25 border border-pink-400/40 text-[11px] text-pink-100"
                    >
                      Guardar en memoria
                    </button>
                  </div>
                </form>
              )}

              {memTab === "prefs" && (
                data.preferences.length === 0 ? (
                  <p className="text-xs text-slate-400">Sin preferencias aprendidas todavía.</p>
                ) : (
                  <div className="space-y-1.5">
                    {data.preferences.map((p) => (
                      <div
                        key={p.id}
                        className="text-xs bg-white/[0.03] rounded-xl px-3 py-2 border border-white/5 flex items-center justify-between gap-2"
                      >
                        <div className="min-w-0">
                          <span className="text-pink-300 font-mono-tabular mr-2">
                            [{p.scope}:{p.pref_key}]
                          </span>
                          <span className="text-slate-200">{p.rule_text}</span>
                          {p.evidence_count && p.evidence_count > 1 && (
                            <span className="ml-2 text-[10px] text-emerald-300 font-mono-tabular">x{p.evidence_count}</span>
                          )}
                        </div>
                        {onSupersedePreference && (
                          <button
                            type="button"
                            onClick={() => onSupersedePreference(p.id)}
                            title="Caducar regla"
                            className="p-1 rounded-lg text-slate-500 hover:text-rose-300 hover:bg-white/5 shrink-0"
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
                  <p className="text-xs text-slate-400">Sin hechos personales atómicos registrados todavía.</p>
                ) : (
                  <div className="space-y-1.5">
                    {facts.map((f) => (
                      <div
                        key={f.id}
                        className="text-xs bg-white/[0.03] rounded-xl px-3 py-2 border border-white/5 flex items-center justify-between gap-2"
                      >
                        <div className="min-w-0">
                          <span className="text-sky-300 font-mono-tabular mr-2">
                            [{f.category}:{f.fact_key}]
                          </span>
                          <span className="text-slate-200">{f.summary}</span>
                          <span className="ml-2 text-[10px] text-slate-500">
                            desde {String(f.valid_from || "").slice(0, 10)}
                          </span>
                        </div>
                        {onInvalidateFact && (
                          <button
                            type="button"
                            onClick={() => onInvalidateFact(f.id)}
                            title="Caducar hecho"
                            className="p-1 rounded-lg text-slate-500 hover:text-rose-300 hover:bg-white/5 shrink-0"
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
                  <p className="text-xs text-slate-400">Sin reglas ni hechos caducados aún.</p>
                ) : (
                  <div className="space-y-1.5 max-h-48 overflow-y-auto">
                    {historyPrefs.map((h) => (
                      <div key={`hp-${h.id}`} className="text-xs bg-white/[0.015] rounded-xl px-3 py-2 border border-white/5 opacity-70">
                        <span className="text-slate-400 font-mono-tabular mr-2">[{h.scope}:{h.pref_key}]</span>
                        <span className="line-through text-slate-400">{h.rule_text}</span>
                      </div>
                    ))}
                    {historyFacts.map((hf) => (
                      <div key={`hf-${hf.id}`} className="text-xs bg-white/[0.015] rounded-xl px-3 py-2 border border-white/5 opacity-70">
                        <span className="text-slate-400 font-mono-tabular mr-2">[hecho:{hf.fact_key}]</span>
                        <span className="line-through text-slate-400">{hf.summary}</span>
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
                    <Sparkles className="w-4 h-4 text-amber-300" />
                    <h3 className="text-xs uppercase tracking-wider text-slate-300 font-semibold">
                      Autonomía y Vigías Proactivos (0 tokens en espera)
                    </h3>
                  </div>
                  <button
                    type="button"
                    disabled={autonomySaving}
                    onClick={() => void patchAutonomy({ enabled: !autonomy.config.enabled })}
                    className={`px-2.5 py-1 rounded-full text-[11px] font-medium border transition-colors ${
                      autonomy.config.enabled
                        ? "bg-emerald-500/20 text-emerald-200 border-emerald-400/30"
                        : "bg-white/5 text-slate-400 border-white/10"
                    }`}
                  >
                    {autonomy.config.enabled ? "Motor activo" : "Motor pausado"}
                  </button>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 text-xs">
                  {(
                    [
                      ["garmin_to_calendar", "Garmin → Calendario (clima + Spotify)"],
                      ["garmin_to_obsidian", "Garmin → Obsidian (Gimnasio/)"],
                      ["morning_briefing", `Briefing matinal (${String(autonomy.config.morning_briefing_hour).padStart(2, "0")}:${String(autonomy.config.morning_briefing_minute).padStart(2, "0")})`],
                      ["outdoor_weather_alerts", "Alertas lluvia en entrenos outdoor"],
                      ["gmail_triage_alerts", "Alertas correos Gmail prioritarios"],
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
                            ? "bg-cyan-500/10 border-cyan-400/25 text-slate-100"
                            : "bg-white/[0.02] border-white/10 text-slate-400"
                        }`}
                      >
                        <span className="truncate">{label}</span>
                        <span
                          className={`text-[10px] px-1.5 py-0.5 rounded-full shrink-0 ${
                            active ? "bg-emerald-500/25 text-emerald-200" : "bg-white/10 text-slate-400"
                          }`}
                        >
                          {active ? "ON" : "OFF"}
                        </span>
                      </button>
                    );
                  })}
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-3 gap-2 text-xs">
                  <label className="flex flex-col gap-1 text-[11px] text-slate-400">
                    Calendario entrenos
                    <select
                      value={autonomy.config.garmin_calendar_name}
                      disabled={autonomySaving}
                      onChange={(e) => void patchAutonomy({ garmin_calendar_name: e.target.value })}
                      className="rounded-xl bg-[#0C1220] border border-white/15 px-2.5 py-1.5 text-xs text-white focus:outline-none focus:border-cyan-400/50"
                    >
                      <option value="">Por defecto (.env)</option>
                      {autonomy.available_calendars.map((c) => (
                        <option key={c.id || c.name} value={c.name}>
                          {c.name || c.id}
                        </option>
                      ))}
                    </select>
                  </label>

                  <label className="flex flex-col gap-1 text-[11px] text-slate-400">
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
                      className="rounded-xl bg-white/5 border border-white/15 px-2.5 py-1.5 text-xs text-white focus:outline-none focus:border-cyan-400/50"
                    />
                  </label>

                  <label className="flex flex-col gap-1 text-[11px] text-slate-400">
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
                      className="rounded-xl bg-white/5 border border-white/15 px-2.5 py-1.5 text-xs text-white font-mono-tabular focus:outline-none focus:border-cyan-400/50"
                    />
                  </label>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    disabled={triggerBusy !== null}
                    onClick={() => void runAutonomyTrigger("garmin_sync", true)}
                    className="inline-flex items-center gap-1.5 text-xs px-3 py-1.5 rounded-xl bg-amber-500/15 hover:bg-amber-500/25 text-amber-200 border border-amber-400/30 disabled:opacity-50"
                  >
                    <Play className="w-3.5 h-3.5" />
                    {triggerBusy === "garmin_sync" ? "Sincronizando..." : "Sincronizar Garmin ahora"}
                  </button>
                  <button
                    type="button"
                    disabled={triggerBusy !== null}
                    onClick={() => void runAutonomyTrigger("morning_briefing", true)}
                    className="inline-flex items-center gap-1.5 text-xs px-3 py-1.5 rounded-xl bg-cyan-500/15 hover:bg-cyan-500/25 text-cyan-200 border border-cyan-400/30 disabled:opacity-50"
                  >
                    <Play className="w-3.5 h-3.5" />
                    {triggerBusy === "morning_briefing" ? "Generando..." : "Probar Briefing"}
                  </button>
                  <button
                    type="button"
                    disabled={triggerBusy !== null}
                    onClick={() => void runAutonomyTrigger("all", false)}
                    className="inline-flex items-center gap-1.5 text-xs px-3 py-1.5 rounded-xl bg-white/5 hover:bg-white/10 text-slate-200 border border-white/15 disabled:opacity-50"
                  >
                    <RefreshCw className={`w-3.5 h-3.5 ${triggerBusy === "all" ? "animate-spin" : ""}`} />
                    Revisar Clima & Gmail
                  </button>
                </div>

                {triggerNote && (
                  <p className="text-[11px] text-emerald-200 bg-emerald-500/10 border border-emerald-400/20 rounded-xl px-3 py-1.5">
                    {triggerNote}
                  </p>
                )}

                {autonomy.recent_events.length > 0 && (
                  <div className="space-y-1.5 max-h-40 overflow-y-auto pt-1 border-t border-white/10">
                    {autonomy.recent_events.slice(0, 8).map((ev) => (
                      <div
                        key={ev.id}
                        className="flex items-center justify-between gap-2 text-xs px-3 py-1.5 rounded-xl bg-white/[0.02] border border-white/5"
                      >
                        <div className="min-w-0">
                          <span className="font-mono-tabular text-amber-300 mr-2">[{ev.source}]</span>
                          <span className="text-slate-100">{ev.summary || ev.event_key}</span>
                        </div>
                        <span className="text-[10px] text-slate-500 shrink-0">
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
              <h3 className="text-xs uppercase tracking-wider text-slate-400 mb-2">
                Registro de Herramientas Recientes
              </h3>
              <div className="space-y-1.5 max-h-64 overflow-y-auto">
                {data.recent_tools.map((t, idx) => (
                  <div
                    key={idx}
                    className="flex items-center justify-between gap-2 text-xs px-3 py-2 rounded-xl bg-white/[0.02] border border-white/5"
                  >
                    <div className="min-w-0">
                      <span className="font-mono-tabular text-cyan-300 mr-2">[{t.agent_name}]</span>
                      <span className="font-medium text-white">{t.tool_name}</span>
                      <p className="text-[11px] text-slate-400 truncate mt-0.5">{t.result_preview}</p>
                    </div>
                    <span
                      className={`px-2 py-0.5 rounded-full text-[10px] shrink-0 ${
                        t.status === "error"
                          ? "bg-rose-500/20 text-rose-200"
                          : "bg-emerald-500/20 text-emerald-200"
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
