import React from "react";
import { Activity, Database, RefreshCw, X } from "lucide-react";
import type { BackendOverviewResponse } from "../types";
import { AgentTitle } from "./AgentTitle";
import { ConfirmClearButton, DrawerShell } from "./uiMotion";

interface BackendDrawerProps {
  open: boolean;
  loading: boolean;
  data: BackendOverviewResponse | null;
  onRefresh: () => void;
  onClearHistory: () => void;
  onClose: () => void;
}

export const BackendDrawer: React.FC<BackendDrawerProps> = ({
  open,
  loading,
  data,
  onRefresh,
  onClearHistory,
  onClose,
}) => {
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

            {/* Active learned preferences */}
            <div className="glass-pill rounded-2xl p-4">
              <h3 className="text-xs uppercase tracking-wider text-slate-400 mb-2">
                Preferencias Activas ({data.preferences.length})
              </h3>
              {data.preferences.length === 0 ? (
                <p className="text-xs text-slate-400">Sin preferencias aprendidas todavía.</p>
              ) : (
                <div className="space-y-1.5">
                  {data.preferences.map((p) => (
                    <div key={p.id} className="text-xs bg-white/[0.03] rounded-xl px-3 py-2 border border-white/5">
                      <span className="text-pink-300 font-mono-tabular mr-2">
                        [{p.scope}:{p.pref_key}]
                      </span>
                      <span className="text-slate-200">{p.rule_text}</span>
                    </div>
                  ))}
                </div>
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
