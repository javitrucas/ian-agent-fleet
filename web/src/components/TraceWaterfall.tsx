import React, { useMemo, useState } from "react";
import { Clock, Cpu, Gauge, Layers, Zap } from "lucide-react";
import type { TraceSpan, TurnTrace } from "../types";
import { ROLE_PROFILES } from "./IanFace";
import { fmtMoney, fmtNumber, plural } from "../utils/format";

interface TraceWaterfallProps {
  traces: TurnTrace[];
  highlightAgent?: string;
  emptyLabel?: string;
}

const ROUTE_META: Record<string, { label: string; cls: string }> = {
  direct_chat: {
    label: "Ruta rápida · respuesta directa",
    cls: "bg-emerald-500/15 border-emerald-400/35 text-ink-emerald",
  },
  single_agent: {
    label: "Ruta rápida · un especialista",
    cls: "bg-accent/15 border-accent/35 text-ink-amber",
  },
  multi_agent: {
    label: "Ian coordina · varios",
    cls: "bg-ian/12 border-ian/35 text-ink-indigo",
  },
};

/** Colores por tipo de paso: variables del tema, así se ven bien en claro y en oscuro. */
const SPAN_COLORS: Record<string, string> = {
  routing: "var(--accent-amber)",
  llm: "var(--ink-sky)",
  tool: "var(--ink-emerald)",
  agent: "var(--ink-indigo)",
  tts: "var(--ink-rose)",
};

const LEGEND: Array<[string, string]> = [
  ["routing", "Reparto"],
  ["llm", "Modelo"],
  ["tool", "Herramienta"],
  ["agent", "Agente"],
];

/** Nombre humano del agente interno (orchestrator → Ian…). */
const AGENT_LABELS: Record<string, string> = {
  orchestrator: "Ian",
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

function spanBarColor(span: TraceSpan): string {
  if (span.status === "error") return "var(--accent-terracotta)";
  if (span.agent && span.agent in ROLE_PROFILES && span.kind === "agent") {
    return ROLE_PROFILES[span.agent as keyof typeof ROLE_PROFILES].color;
  }
  return SPAN_COLORS[span.kind] || "var(--accent-amber)";
}

function costText(n: number): string {
  if (!n || n <= 0) return "Gratis";
  if (n < 0.001) return `< ${fmtMoney(0.001, "USD")}`;
  return fmtMoney(n, "USD");
}

function fmtMs(ms: number): string {
  if (!Number.isFinite(ms) || ms < 0) return "—";
  if (ms >= 1000) return `${fmtNumber(ms / 1000, 2)} s`;
  return `${Math.round(ms)} ms`;
}

export const TraceWaterfall: React.FC<TraceWaterfallProps> = ({
  traces,
  highlightAgent,
  emptyLabel = "Todavía no hay turnos registrados.",
}) => {
  const [selectedTurnId, setSelectedTurnId] = useState<string>("");

  const activeTrace = useMemo(() => {
    if (!traces || traces.length === 0) return null;
    if (selectedTurnId) {
      const found = traces.find((t) => t.turn_id === selectedTurnId);
      if (found) return found;
    }
    return traces[0];
  }, [traces, selectedTurnId]);

  if (!traces || traces.length === 0) {
    return (
      <div className="rounded-2xl border border-line bg-fg/[0.02] px-4 py-6 text-center text-xs text-fg-2">
        {emptyLabel}
      </div>
    );
  }

  const totalScaleMs = Math.max(1, activeTrace?.total_ms || 1);

  return (
    <div className="space-y-3">
      {/* Turn selector list */}
      <div className="space-y-1.5 max-h-48 overflow-y-auto pr-0.5">
        {traces.map((tr) => {
          const isSelected = activeTrace?.turn_id === tr.turn_id;
          const rMeta = ROUTE_META[tr.route] || {
            label: tr.route,
            cls: "bg-fg/5 border-fg/15 text-fg-2",
          };
          return (
            <button
              key={tr.turn_id}
              type="button"
              onClick={() => setSelectedTurnId(tr.turn_id)}
              className={`pressable w-full text-left px-3 py-2 rounded-xl border transition-colors flex items-center justify-between gap-2.5 ${
                isSelected
                  ? "bg-accent/10 border-accent/40"
                  : "bg-fg/[0.02] border-line hover:bg-fg/[0.05]"
              } focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70`}
              aria-pressed={isSelected}
            >
              <div className="min-w-0 flex-1 space-y-1">
                <div className="flex items-center gap-1.5 flex-wrap">
                  <span className={`px-2 py-0.5 rounded-full text-[10px] border font-medium ${rMeta.cls}`}>
                    {rMeta.label}
                  </span>
                  {tr.routed_agent && tr.routed_agent !== "orchestrator" && (
                    <span className="text-[10px] text-fg-2">
                      → {AGENT_LABELS[tr.routed_agent] || tr.routed_agent}
                    </span>
                  )}
                  <span className="text-[10px] text-fg-2">
                    {plural(tr.llm_calls, "llamada", "llamadas")}
                  </span>
                </div>
                <p className="text-xs text-fg truncate">{tr.user_message || tr.turn_id}</p>
              </div>

              <div className="text-right shrink-0 space-y-0.5 font-mono-tabular">
                <div className="text-xs font-semibold text-ink-amber">{fmtMs(tr.total_ms)}</div>
                <div className="text-[10px] text-ink-emerald" title="Tiempo hasta la primera palabra">Primer token {fmtMs(tr.ttft_ms)}</div>
              </div>
            </button>
          );
        })}
      </div>

      {/* Cronología del turno seleccionado */}
      {activeTrace && (
        <div className="rounded-2xl border border-line bg-well p-3.5 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2 pb-2 border-b border-line text-[11px]">
            <div className="flex items-center gap-3 flex-wrap font-mono-tabular">
              <span className="inline-flex items-center gap-1 text-ink-amber">
                <Clock className="w-3 h-3" aria-hidden="true" />
                Total {fmtMs(activeTrace.total_ms)}
              </span>
              <span className="inline-flex items-center gap-1 text-ink-emerald">
                <Zap className="w-3 h-3" aria-hidden="true" />
                Primer token {fmtMs(activeTrace.ttft_ms)}
              </span>
              <span className="inline-flex items-center gap-1 text-ink-sky">
                <Cpu className="w-3 h-3" aria-hidden="true" />
                {fmtNumber(activeTrace.tokens_in)} / {fmtNumber(activeTrace.tokens_out)} tokens
              </span>
              <span className="inline-flex items-center gap-1 text-fg-2">
                <Gauge className="w-3 h-3" aria-hidden="true" />
                {costText(Number(activeTrace.estimated_cost_usd || 0))}
              </span>
            </div>
            <span className="text-[10px] font-mono-tabular text-fg-2">
              {plural(activeTrace.spans.length, "paso", "pasos")}
            </span>
          </div>

          {/* Timeline Header Ruler */}
          <div className="grid grid-cols-[minmax(120px,36%)_1fr_62px] items-center gap-2 text-[10px] font-mono-tabular text-fg-2 px-1">
            <span>Paso / agente</span>
            <div className="flex items-center justify-between border-b border-line pb-0.5">
              <span>0 ms</span>
              <span>{fmtMs(totalScaleMs / 2)}</span>
              <span>{fmtMs(totalScaleMs)}</span>
            </div>
            <span className="text-right">Duración</span>
          </div>

          {/* Waterfall Rows */}
          <div className="space-y-1.5 max-h-64 overflow-y-auto">
            {activeTrace.spans.length === 0 ? (
              <p className="text-xs text-fg-2 py-2 text-center">Este turno no tiene pasos detallados.</p>
            ) : (
              activeTrace.spans.map((sp) => {
                const leftPct = Math.min(97, Math.max(0, (sp.start_ms / totalScaleMs) * 100));
                const rawWidthPct = (Math.max(1, sp.duration_ms) / totalScaleMs) * 100;
                const widthPct = Math.min(100 - leftPct, Math.max(2.2, rawWidthPct));
                const barColor = spanBarColor(sp);
                const isDimmed = Boolean(highlightAgent && sp.agent !== highlightAgent);

                return (
                  <div
                    key={sp.span_id}
                    className={`grid grid-cols-[minmax(120px,36%)_1fr_62px] items-center gap-2 text-[11px] px-1 py-1 rounded-lg ${
                      isDimmed ? "opacity-45" : "bg-fg/[0.03]"
                    }`}
                    title={[
                      sp.name,
                      sp.model ? `Modelo: ${sp.model}` : "",
                      sp.tokens_in || sp.tokens_out ? `Tokens: ${fmtNumber(sp.tokens_in)} de entrada / ${fmtNumber(sp.tokens_out)} de salida` : "",
                      sp.detail ? `Detalle: ${sp.detail}` : "",
                    ]
                      .filter(Boolean)
                      .join(" · ")}
                  >
                    <div className="min-w-0">
                      <div className="flex items-center gap-1.5 min-w-0">
                        <span
                          className="w-1.5 h-1.5 rounded-full shrink-0"
                          style={{ backgroundColor: barColor }}
                          aria-hidden="true"
                        />
                        <span className="font-mono-tabular text-fg truncate">{sp.name}</span>
                      </div>
                      <div className="flex items-center gap-1.5 text-[9.5px] text-fg-2 truncate pl-3">
                        <span>{AGENT_LABELS[sp.agent] || sp.agent}</span>
                        {sp.model && <span className="font-mono-tabular truncate">· {sp.model}</span>}
                      </div>
                    </div>

                    {/* Horizontal proportional bar track */}
                    <div className="relative h-4 rounded bg-fg/[0.035] overflow-hidden">
                      <div
                        className="absolute top-1 bottom-1 rounded-sm"
                        style={{
                          left: `${leftPct}%`,
                          width: `${widthPct}%`,
                          backgroundColor: barColor,
                          opacity: sp.status === "error" ? 0.95 : 0.85,
                        }}
                      />
                    </div>

                    <div className="text-right font-mono-tabular shrink-0">
                      <span className={sp.status === "error" ? "text-ink-rose" : "text-fg"}>
                        {fmtMs(sp.duration_ms)}
                      </span>
                    </div>
                  </div>
                );
              })
            )}
          </div>

          <div className="flex items-center gap-3 flex-wrap pt-1 border-t border-line text-[10px] text-fg-2">
            <span className="inline-flex items-center gap-1">
              <Layers className="w-3 h-3 text-fg-2" aria-hidden="true" />
              Leyenda:
            </span>
            {LEGEND.map(([kind, label]) => (
              <span key={kind} className="inline-flex items-center gap-1">
                <span className="w-2 h-2 rounded-full" style={{ backgroundColor: SPAN_COLORS[kind] }} aria-hidden="true" /> {label}
              </span>
            ))}
          </div>
        </div>
      )}
    </div>
  );
};
