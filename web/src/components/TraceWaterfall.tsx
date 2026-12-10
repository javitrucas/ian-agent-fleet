import React, { useMemo, useState } from "react";
import { Clock, Cpu, Gauge, Layers, Zap } from "lucide-react";
import type { TraceSpan, TurnTrace } from "../types";
import { ROLE_PROFILES } from "./IanFace";

interface TraceWaterfallProps {
  traces: TurnTrace[];
  highlightAgent?: string;
  emptyLabel?: string;
}

const ROUTE_META: Record<string, { label: string; cls: string }> = {
  direct_chat: {
    label: "Fast-Path · Direct",
    cls: "bg-emerald-500/15 border-emerald-400/35 text-emerald-200",
  },
  single_agent: {
    label: "Fast-Path · Single",
    cls: "bg-amber-500/15 border-amber-400/35 text-amber-200",
  },
  multi_agent: {
    label: "Orquestador · Multi",
    cls: "bg-violet-500/15 border-violet-400/35 text-violet-200",
  },
};

const SPAN_COLORS: Record<string, string> = {
  routing: "#e89b48",
  llm: "#60a5fa",
  tool: "#34d399",
  agent: "#a78bfa",
  tts: "#f472b6",
};

function spanBarColor(span: TraceSpan): string {
  if (span.status === "error") return "#df6c4f";
  if (span.agent && span.agent in ROLE_PROFILES && span.kind === "agent") {
    return ROLE_PROFILES[span.agent as keyof typeof ROLE_PROFILES].color;
  }
  return SPAN_COLORS[span.kind] || "#e89b48";
}

function fmtMs(ms: number): string {
  if (ms >= 1000) return `${(ms / 1000).toFixed(2)}s`;
  return `${Math.round(ms)}ms`;
}

export const TraceWaterfall: React.FC<TraceWaterfallProps> = ({
  traces,
  highlightAgent,
  emptyLabel = "Sin trazas de latencia registradas todavía.",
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
      <div className="rounded-2xl border border-white/10 bg-white/[0.02] px-4 py-6 text-center text-xs text-slate-400">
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
            cls: "bg-white/5 border-white/15 text-slate-300",
          };
          return (
            <button
              key={tr.turn_id}
              type="button"
              onClick={() => setSelectedTurnId(tr.turn_id)}
              className={`pressable w-full text-left px-3 py-2 rounded-xl border transition-colors flex items-center justify-between gap-2.5 ${
                isSelected
                  ? "bg-amber-500/10 border-amber-400/40"
                  : "bg-white/[0.02] border-white/8 hover:bg-white/[0.05]"
              }`}
            >
              <div className="min-w-0 flex-1 space-y-1">
                <div className="flex items-center gap-1.5 flex-wrap">
                  <span className={`px-2 py-0.5 rounded-full text-[10px] border font-medium ${rMeta.cls}`}>
                    {rMeta.label}
                  </span>
                  {tr.routed_agent && tr.routed_agent !== "orchestrator" && (
                    <span className="font-mono-tabular text-[10px] text-slate-300">
                      → {tr.routed_agent}
                    </span>
                  )}
                  <span className="font-mono-tabular text-[10px] text-slate-400">
                    {tr.llm_calls} LLM
                  </span>
                </div>
                <p className="text-xs text-slate-200 truncate">{tr.user_message || tr.turn_id}</p>
              </div>

              <div className="text-right shrink-0 space-y-0.5 font-mono-tabular">
                <div className="text-xs font-semibold text-amber-200">{fmtMs(tr.total_ms)}</div>
                <div className="text-[10px] text-emerald-300">TTFT {fmtMs(tr.ttft_ms)}</div>
              </div>
            </button>
          );
        })}
      </div>

      {/* DevTools Network-style Waterfall for selected turn */}
      {activeTrace && (
        <div className="rounded-2xl border border-white/10 bg-[#14121a]/80 p-3.5 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2 pb-2 border-b border-white/8 text-[11px]">
            <div className="flex items-center gap-3 flex-wrap font-mono-tabular">
              <span className="inline-flex items-center gap-1 text-amber-200">
                <Clock className="w-3 h-3" aria-hidden="true" />
                Total {fmtMs(activeTrace.total_ms)}
              </span>
              <span className="inline-flex items-center gap-1 text-emerald-300">
                <Zap className="w-3 h-3" aria-hidden="true" />
                TTFT {fmtMs(activeTrace.ttft_ms)}
              </span>
              <span className="inline-flex items-center gap-1 text-sky-300">
                <Cpu className="w-3 h-3" aria-hidden="true" />
                {activeTrace.tokens_in.toLocaleString()} / {activeTrace.tokens_out.toLocaleString()} tok
              </span>
              <span className="inline-flex items-center gap-1 text-slate-300">
                <Gauge className="w-3 h-3" aria-hidden="true" />
                ${Number(activeTrace.estimated_cost_usd || 0).toFixed(5)}
              </span>
            </div>
            <span className="text-[10px] font-mono-tabular text-slate-400">
              {activeTrace.spans.length} spans
            </span>
          </div>

          {/* Timeline Header Ruler */}
          <div className="grid grid-cols-[minmax(120px,36%)_1fr_62px] items-center gap-2 text-[10px] font-mono-tabular text-slate-400 px-1">
            <span>Span / Agente</span>
            <div className="flex items-center justify-between border-b border-white/10 pb-0.5">
              <span>0ms</span>
              <span>{fmtMs(totalScaleMs / 2)}</span>
              <span>{fmtMs(totalScaleMs)}</span>
            </div>
            <span className="text-right">Duración</span>
          </div>

          {/* Waterfall Rows */}
          <div className="space-y-1.5 max-h-64 overflow-y-auto">
            {activeTrace.spans.length === 0 ? (
              <p className="text-xs text-slate-400 py-2 text-center">Sin spans detallados en este turno.</p>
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
                      isDimmed ? "opacity-45" : "bg-white/[0.02]"
                    }`}
                    title={[
                      `${sp.name} (${sp.kind})`,
                      sp.model ? `Modelo: ${sp.model}` : "",
                      sp.tokens_in || sp.tokens_out ? `Tokens: ${sp.tokens_in} in / ${sp.tokens_out} out` : "",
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
                        <span className="font-mono-tabular text-slate-200 truncate">{sp.name}</span>
                      </div>
                      <div className="flex items-center gap-1.5 text-[9.5px] text-slate-400 truncate pl-3">
                        <span>{sp.agent}</span>
                        {sp.model && <span className="font-mono-tabular truncate">· {sp.model}</span>}
                      </div>
                    </div>

                    {/* Horizontal proportional bar track */}
                    <div className="relative h-4 rounded bg-white/[0.035] overflow-hidden">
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
                      <span className={sp.status === "error" ? "text-rose-300" : "text-slate-200"}>
                        {fmtMs(sp.duration_ms)}
                      </span>
                    </div>
                  </div>
                );
              })
            )}
          </div>

          <div className="flex items-center gap-3 flex-wrap pt-1 border-t border-white/8 text-[10px] text-slate-400">
            <span className="inline-flex items-center gap-1">
              <Layers className="w-3 h-3 text-slate-400" aria-hidden="true" />
              Leyenda:
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="w-2 h-2 rounded-full bg-[#e89b48]" /> Routing
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="w-2 h-2 rounded-full bg-[#60a5fa]" /> LLM
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="w-2 h-2 rounded-full bg-[#34d399]" /> Tool
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="w-2 h-2 rounded-full bg-[#a78bfa]" /> Agente
            </span>
          </div>
        </div>
      )}
    </div>
  );
};
