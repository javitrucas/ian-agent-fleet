import React from "react";
import { Cpu, Layers, Mic, Wrench, X, Zap } from "lucide-react";
import type { AgentDetailResponse } from "../types";
import { AgentTitle } from "./AgentTitle";
import { ModalShell } from "./uiMotion";

interface AgentInspectorModalProps {
  open: boolean;
  loading: boolean;
  agent: AgentDetailResponse | null;
  onClose: () => void;
}

export const AgentInspectorModal: React.FC<AgentInspectorModalProps> = ({
  open,
  loading,
  agent,
  onClose,
}) => {
  return (
    <ModalShell
      open={open}
      onClose={onClose}
      labelledBy="agent-inspector-title"
      panelClassName="w-full max-w-2xl max-h-[85vh] glass-drawer rounded-3xl border border-white/15 shadow-2xl flex flex-col overflow-hidden"
    >
      <div className="flex items-center justify-between px-6 py-4 border-b border-white/10">
        {agent ? (
          <div className="flex items-center gap-3 min-w-0">
            <span
              aria-hidden="true"
              className="w-3.5 h-3.5 rounded-full shrink-0"
              style={{ backgroundColor: agent.color, boxShadow: `0 0 14px ${agent.color}` }}
            />
            <div className="min-w-0">
              <h2 id="agent-inspector-title">
                <AgentTitle name={agent.name} profession={agent.profession} color={agent.color} />
              </h2>
              <p className="text-xs text-slate-400 mt-0.5">{agent.description}</p>
            </div>
          </div>
        ) : (
          <h2 id="agent-inspector-title" className="text-sm text-slate-300">
            Cargando ficha del agente…
          </h2>
        )}

        <button
          type="button"
          onClick={onClose}
          aria-label="Cerrar ficha del agente"
          className="pressable p-2 rounded-xl text-slate-400 hover:text-white hover:bg-white/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400/70"
          title="Cerrar (Esc)"
        >
          <X className="w-4 h-4" aria-hidden="true" />
        </button>
      </div>

      <div className="flex-1 overflow-y-auto p-6 space-y-5">
        {loading || !agent ? (
          <p className="text-sm text-slate-400 text-center py-10">Consultando métricas y herramientas en SQLite…</p>
        ) : (
          <>
            {/* Key specs grid */}
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
              <div className="glass-pill rounded-2xl p-3">
                <div className="flex items-center gap-1.5 text-[11px] text-slate-400">
                  <Cpu className="w-3.5 h-3.5" aria-hidden="true" /> Modelo
                </div>
                <p className="text-xs font-mono-tabular text-white mt-1 truncate" title={agent.model}>
                  {agent.model}
                </p>
              </div>

              <div className="glass-pill rounded-2xl p-3">
                <div className="flex items-center gap-1.5 text-[11px] text-slate-400">
                  <Mic className="w-3.5 h-3.5" aria-hidden="true" /> Voz (es-ES)
                </div>
                <p className="text-xs font-mono-tabular text-white mt-1 truncate">
                  {agent.voice.replace("es-ES-", "").replace("Neural", "")} ({agent.rate})
                </p>
              </div>

              <div className="glass-pill rounded-2xl p-3">
                <div className="flex items-center gap-1.5 text-[11px] text-slate-400">
                  <Zap className="w-3.5 h-3.5" aria-hidden="true" /> Tokens In / Out
                </div>
                <p className="text-xs font-mono-tabular text-white mt-1">
                  {agent.metrics.input_tokens.toLocaleString()} / {agent.metrics.output_tokens.toLocaleString()}
                </p>
              </div>

              <div className="glass-pill rounded-2xl p-3">
                <div className="flex items-center gap-1.5 text-[11px] text-slate-400">
                  <Layers className="w-3.5 h-3.5" aria-hidden="true" /> Coste / Turnos
                </div>
                <p className="text-xs font-mono-tabular text-emerald-300 mt-1">
                  ${agent.metrics.estimated_cost_usd.toFixed(5)} · {agent.metrics.runs_count}
                </p>
              </div>
            </div>

            {/* Skills */}
            <div>
              <h3 className="text-xs uppercase tracking-wider text-slate-400 mb-2">Skills & Capacidades</h3>
              <div className="flex flex-wrap gap-2">
                {agent.skills.map((skill) => (
                  <span
                    key={skill}
                    className="px-3 py-1 rounded-full text-xs border border-white/10 bg-white/5 text-slate-200"
                  >
                    {skill}
                  </span>
                ))}
              </div>
            </div>

            {/* Tools */}
            <div>
              <h3 className="text-xs uppercase tracking-wider text-slate-400 mb-2 flex items-center gap-1.5">
                <Wrench className="w-3.5 h-3.5" aria-hidden="true" /> Herramientas ({agent.tools.length})
              </h3>
              <div className="space-y-2">
                {agent.tools.map((t) => (
                  <div key={t.name} className="glass-pill rounded-xl px-3.5 py-2.5">
                    <span className="font-mono-tabular text-xs font-semibold" style={{ color: agent.color }}>
                      {t.name}
                    </span>
                    <p className="text-xs text-slate-400 mt-0.5">{t.description}</p>
                  </div>
                ))}
              </div>
            </div>

            {/* Learned preferences */}
            {agent.learned_preferences.length > 0 && (
              <div>
                <h3 className="text-xs uppercase tracking-wider text-slate-400 mb-2">
                  Preferencias aprendidas por Maia
                </h3>
                <div className="space-y-1.5">
                  {agent.learned_preferences.map((p) => (
                    <div key={p.id} className="glass-pill rounded-xl px-3 py-2 text-xs text-slate-200">
                      <span className="text-pink-300 font-mono-tabular mr-2">[{p.scope}]</span>
                      {p.rule_text}
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* Recent runs */}
            <div>
              <h3 className="text-xs uppercase tracking-wider text-slate-400 mb-2">Últimas ejecuciones</h3>
              {agent.metrics.recent_runs.length === 0 ? (
                <p className="text-xs text-slate-400">Todavía no hay ejecuciones registradas para este agente.</p>
              ) : (
                <div className="space-y-2">
                  {agent.metrics.recent_runs.slice(0, 5).map((r, i) => (
                    <div key={i} className="glass-pill rounded-xl px-3.5 py-2 text-xs space-y-1">
                      <div className="flex items-center justify-between text-slate-400 font-mono-tabular">
                        <span>{r.model_name}</span>
                        <span>
                          {r.input_tokens} in / {r.output_tokens} out · {r.created_at.slice(0, 16).replace("T", " ")}
                        </span>
                      </div>
                      <p className="text-slate-200 line-clamp-2">{r.summary}</p>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </>
        )}
      </div>
    </ModalShell>
  );
};
