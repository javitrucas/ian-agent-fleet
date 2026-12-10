import React, { useState } from "react";
import { Activity, Brain, Database, History, Plus, RefreshCw, Trash2, X } from "lucide-react";
import type { BackendOverviewResponse } from "../types";
import { AgentTitle } from "./AgentTitle";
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
                  {data.totals.input_tokens.toLocaleString()} / {data.totals.output_tokens.toLocaleString()}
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
                            {row.input_tokens} / {row.output_tokens}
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
