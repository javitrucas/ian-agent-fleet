import React, { useEffect, useState } from "react";
import { Cpu, Layers, Mic, Sparkles, Wrench, X, Zap } from "lucide-react";
import type { AgentDetailResponse, AgentId } from "../types";
import { OrganicFaceSvg, ROLE_PROFILES } from "./IanFace";
import { ModalShell, useReducedMotion } from "./uiMotion";

interface AgentInspectorModalProps {
  open: boolean;
  loading: boolean;
  agent: AgentDetailResponse | null;
  onClose: () => void;
}

type InspectorTab = "overview" | "tools" | "activity";

export const AgentInspectorModal: React.FC<AgentInspectorModalProps> = ({
  open,
  loading,
  agent,
  onClose,
}) => {
  const [tab, setTab] = useState<InspectorTab>("overview");
  const reducedMotion = useReducedMotion();

  useEffect(() => {
    if (open) setTab("overview");
  }, [open, agent?.id]);

  const roleKey = (agent?.id && agent.id in ROLE_PROFILES ? agent.id : "orchestrator") as Exclude<AgentId, "stt">;
  const profile = ROLE_PROFILES[roleKey];
  const accent = agent?.color || profile.color;

  return (
    <ModalShell
      open={open}
      onClose={onClose}
      labelledBy="inspector-agent-title"
      backdropClassName="bg-black/65 backdrop-blur-sm"
      panelClassName="glass-dropdown w-full max-w-2xl max-h-[88vh] rounded-3xl overflow-hidden flex flex-col shadow-2xl border border-white/10"
    >
      {/* Backstage Spotlight Header with Live Portrait */}
      <div
        className="relative px-6 pt-6 pb-5 border-b border-white/10 flex items-center justify-between gap-4 shrink-0 overflow-hidden"
        style={{
          background: `radial-gradient(65% 120% at 12% 15%, ${accent}24 0%, transparent 72%)`,
        }}
      >
        <div className="flex items-center gap-4 min-w-0">
          <div
            className="w-16 h-16 sm:w-[74px] sm:h-[74px] rounded-full shrink-0 flex items-center justify-center agent-orb-surface"
            style={
              {
                border: `1.5px solid ${accent}`,
                boxShadow: `0 6px 26px ${accent}38, inset 0 0 18px ${accent}1a`,
                "--agent-color": accent,
              } as React.CSSProperties
            }
          >
            <OrganicFaceSvg
              role={roleKey}
              state="idle"
              sizeClass="w-14 h-10 sm:w-16 sm:h-11"
              paused={!open}
              reducedMotion={reducedMotion}
            />
          </div>

          <div className="min-w-0">
            <div className="flex flex-wrap items-baseline gap-2">
              <h2
                id="inspector-agent-title"
                className="font-display text-2xl font-medium tracking-tight text-slate-100"
              >
                {agent?.name || profile.name}
              </h2>
              <span className="text-xs uppercase tracking-[0.14em] font-medium" style={{ color: accent }}>
                {agent?.profession || profile.profession}
              </span>
            </div>
            <p className="text-xs text-slate-400 mt-1 leading-relaxed max-w-md">
              {agent?.description || "Cargando ficha del especialista…"}
            </p>
          </div>
        </div>

        <button
          type="button"
          onClick={onClose}
          aria-label="Cerrar ficha de agente"
          className="pressable p-2 rounded-xl text-slate-400 hover:text-white hover:bg-white/10 shrink-0 self-start focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75"
        >
          <X className="w-4 h-4" aria-hidden="true" />
        </button>
      </div>

      {/* Continuous Hairline Telemetry Strip (no boxed widgets) */}
      {agent && (
        <div className="grid grid-cols-2 sm:grid-cols-4 divide-y sm:divide-y-0 sm:divide-x divide-white/10 border-b border-white/10 bg-white/[0.015] shrink-0">
          <div className="px-4 py-2.5 min-w-0">
            <div className="flex items-center gap-1.5 text-[10px] uppercase tracking-[0.12em] text-slate-400">
              <Cpu className="w-3 h-3 shrink-0" style={{ color: accent }} aria-hidden="true" />
              <span>Modelo</span>
            </div>
            <p className="text-[11px] font-mono text-slate-100 mt-1 break-all leading-snug">
              {agent.model}
            </p>
          </div>

          <div className="px-4 py-2.5 min-w-0">
            <div className="flex items-center gap-1.5 text-[10px] uppercase tracking-[0.12em] text-slate-400">
              <Mic className="w-3 h-3 shrink-0" style={{ color: accent }} aria-hidden="true" />
              <span>Voz es-ES</span>
            </div>
            <p className="text-xs font-mono text-slate-100 mt-1">
              {agent.voice.replace("es-ES-", "").replace("Neural", "")}
              <span className="text-slate-400 text-[11px]"> ({agent.rate})</span>
            </p>
          </div>

          <div className="px-4 py-2.5 min-w-0">
            <div className="flex items-center gap-1.5 text-[10px] uppercase tracking-[0.12em] text-slate-400">
              <Zap className="w-3 h-3 shrink-0" style={{ color: accent }} aria-hidden="true" />
              <span>Tokens In / Out</span>
            </div>
            <p className="text-xs font-mono-tabular text-slate-100 mt-1">
              {agent.metrics.input_tokens.toLocaleString()} / {agent.metrics.output_tokens.toLocaleString()}
            </p>
          </div>

          <div className="px-4 py-2.5 min-w-0">
            <div className="flex items-center gap-1.5 text-[10px] uppercase tracking-[0.12em] text-slate-400">
              <Layers className="w-3 h-3 shrink-0" style={{ color: accent }} aria-hidden="true" />
              <span>Actividad</span>
            </div>
            <p className="text-xs font-mono-tabular text-emerald-300 mt-1">
              {agent.metrics.runs_count} turnos · ${agent.metrics.estimated_cost_usd.toFixed(4)}
            </p>
          </div>
        </div>
      )}

      {/* Segmented View Bar */}
      {agent && (
        <div className="px-6 py-2.5 border-b border-white/10 flex items-center justify-between gap-3 shrink-0">
          <div className="inline-flex items-center gap-1 p-1 rounded-full bg-white/[0.03] border border-white/10">
            {(
              [
                ["overview", "Capacidades y Memoria"],
                ["tools", `Herramientas (${agent.tools.length})`],
                ["activity", `Historial (${agent.metrics.recent_runs.length})`],
              ] as const
            ).map(([id, label]) => {
              const active = tab === id;
              return (
                <button
                  key={id}
                  type="button"
                  onClick={() => setTab(id)}
                  className={`pressable px-3 py-1 rounded-full text-xs font-medium transition-colors ${
                    active ? "text-slate-100 bg-white/10" : "text-slate-400 hover:text-slate-200"
                  }`}
                  style={active ? { boxShadow: `inset 0 -1.5px 0 ${accent}` } : undefined}
                >
                  {label}
                </button>
              );
            })}
          </div>
        </div>
      )}

      {/* Body */}
      <div className="flex-1 overflow-y-auto px-6 py-5 space-y-5">
        {loading ? (
          <div className="py-12 text-center text-sm text-slate-400">Cargando ficha de agente…</div>
        ) : !agent ? (
          <div className="py-12 text-center text-sm text-slate-400">No se pudo cargar la ficha técnica.</div>
        ) : (
          <>
            {tab === "overview" && (
              <div className="space-y-6">
                {/* Capabilities as sleek editorial index rows */}
                <div>
                  <div className="flex items-center gap-2 text-[11px] uppercase tracking-[0.14em] text-slate-400 mb-3">
                    <Sparkles className="w-3.5 h-3.5" style={{ color: accent }} aria-hidden="true" />
                    <span>Capacidades del rol</span>
                  </div>
                  <div className="divide-y divide-white/8 border-y border-white/8">
                    {agent.skills.map((skill, idx) => (
                      <div key={skill} className="py-2.5 flex items-center gap-3 text-sm text-slate-200">
                        <span className="text-[11px] font-mono-tabular text-slate-500 w-5">
                          {String(idx + 1).padStart(2, "0")}
                        </span>
                        <span>{skill}</span>
                      </div>
                    ))}
                  </div>
                </div>

                {/* Quick model distribution if multi-model history exists */}
                {agent.metrics.by_model.length > 0 && (
                  <div>
                    <p className="text-[11px] uppercase tracking-[0.14em] text-slate-400 mb-2.5">
                      Desglose por modelo usado
                    </p>
                    <div className="divide-y divide-white/8 border-y border-white/8">
                      {agent.metrics.by_model.map((m) => (
                        <div key={m.model_name} className="py-2 flex items-center justify-between gap-4 text-xs">
                          <span className="font-mono text-slate-200">{m.model_name}</span>
                          <span className="font-mono-tabular text-slate-400">
                            {m.runs_count} runs · {(m.input_tokens + m.output_tokens).toLocaleString()} tok
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {/* Learned preferences (Maia) */}
                <div>
                  <div className="flex items-center justify-between mb-2.5">
                    <p className="text-[11px] uppercase tracking-[0.14em] text-slate-400">
                      Reglas aprendidas (Maia)
                    </p>
                    <span className="text-[11px] font-mono-tabular text-slate-500">
                      {agent.learned_preferences.length}
                    </span>
                  </div>
                  {agent.learned_preferences.length === 0 ? (
                    <p className="text-xs text-slate-500 py-2">
                      Aún no hay preferencias guardadas para este agente.
                    </p>
                  ) : (
                    <div className="divide-y divide-white/8 border-y border-white/8">
                      {agent.learned_preferences.map((p) => (
                        <div key={p.id} className="py-2.5 text-xs space-y-0.5">
                          <div className="flex items-center justify-between text-[10px] font-mono text-slate-400">
                            <span style={{ color: accent }}>{p.pref_key}</span>
                            <span>{p.updated_at.slice(0, 10)}</span>
                          </div>
                          <p className="text-slate-200 leading-relaxed">{p.rule_text}</p>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            )}

            {tab === "tools" && (
              <div>
                <div className="flex items-center gap-2 text-[11px] uppercase tracking-[0.14em] text-slate-400 mb-3">
                  <Wrench className="w-3.5 h-3.5" style={{ color: accent }} aria-hidden="true" />
                  <span>Herramientas conectadas ({agent.tools.length})</span>
                </div>
                <div className="divide-y divide-white/8 border-y border-white/8">
                  {agent.tools.map((t) => (
                    <div key={t.name} className="py-3 flex flex-col sm:flex-row sm:items-baseline gap-1.5 sm:gap-4">
                      <div className="flex items-center gap-2 sm:w-52 shrink-0">
                        <span className="w-1.5 h-1.5 rounded-full shrink-0" style={{ backgroundColor: accent }} />
                        <span className="font-mono text-xs font-medium text-slate-100">{t.name}</span>
                      </div>
                      <p className="text-xs text-slate-400 leading-relaxed flex-1">{t.description}</p>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {tab === "activity" && (
              <div className="space-y-5">
                {agent.metrics.recent_runs.length === 0 ? (
                  <p className="text-xs text-slate-500 py-8 text-center">
                    Este agente aún no tiene ejecuciones registradas en la sesión actual.
                  </p>
                ) : (
                  <div className="divide-y divide-white/8 border-y border-white/8">
                    {agent.metrics.recent_runs.map((r, i) => (
                      <div key={i} className="py-3 space-y-1">
                        <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] font-mono-tabular">
                          <span className="text-amber-300">{r.model_name}</span>
                          <span className="text-slate-400">
                            {r.input_tokens.toLocaleString()} in / {r.output_tokens.toLocaleString()} out ·{" "}
                            {r.created_at.slice(0, 16).replace("T", " ")}
                          </span>
                        </div>
                        <p className="text-xs text-slate-300 leading-relaxed line-clamp-2">{r.summary}</p>
                      </div>
                    ))}
                  </div>
                )}

                {agent.metrics.recent_tools.length > 0 && (
                  <div>
                    <p className="text-[11px] uppercase tracking-[0.14em] text-slate-400 mb-2">
                      Últimas llamadas a herramientas
                    </p>
                    <div className="divide-y divide-white/8 border-y border-white/8">
                      {agent.metrics.recent_tools.slice(0, 6).map((tl, idx) => (
                        <div key={idx} className="py-2 flex items-center justify-between gap-3 text-xs">
                          <span className="font-mono text-slate-200">{tl.tool_name}</span>
                          <span className="text-[11px] font-mono-tabular text-slate-400 truncate max-w-xs">
                            {tl.status} · {tl.created_at.slice(11, 16)}
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            )}
          </>
        )}
      </div>
    </ModalShell>
  );
};
