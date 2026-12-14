import React, { useEffect, useMemo, useState } from "react";
import { AlertCircle, CheckCircle2, ChevronDown, ChevronUp, Cpu, GitBranch, Loader2, Route, Wrench } from "lucide-react";
import type { ChatMessageRecord, TraceSpan, TurnSummaryInfo, TurnTrace } from "../../types";
import { fmtCost, fmtMs, profileFor } from "./agentMeta";

// Session-wide cache so re-opening a timeline doesn't refetch.
const traceCache = new Map<string, TurnTrace | null>();

const ROUTE_LABEL: Record<string, string> = {
  direct_chat: "Respuesta directa",
  single_agent: "Directo al especialista",
  multi_agent: "Ian coordina",
};

function summarizeTrace(trace: TurnTrace): TurnSummaryInfo {
  const agents: string[] = [];
  let tools = 0;
  let errors = 0;
  for (const sp of trace.spans || []) {
    if (sp.agent && sp.agent !== "orchestrator" && !agents.includes(sp.agent)) agents.push(sp.agent);
    if (sp.kind === "tool") tools += 1;
    if (sp.status === "error") errors += 1;
  }
  return {
    route: trace.route,
    routed_agent: trace.routed_agent,
    total_ms: trace.total_ms,
    llm_calls: trace.llm_calls,
    cost_usd: trace.estimated_cost_usd,
    status: trace.status,
    agents,
    tool_count: tools,
    error_count: errors,
  };
}

/** Readable label for one span of the turn. */
function spanLabel(sp: TraceSpan): string {
  const who = profileFor(sp.agent).name;
  if (sp.kind === "routing") return `Enrutado: ${sp.detail || sp.name}`;
  if (sp.kind === "agent") return `${who} trabaja`;
  if (sp.kind === "tool") {
    const tool = sp.name.replace(/^tool:/, "");
    if (tool.startsWith("delegate_to_")) return `Ian delega en ${profileFor(tool.slice("delegate_to_".length)).name}`;
    return `${who} · ${tool}`;
  }
  if (sp.kind === "llm") return `${who} piensa${sp.model ? ` (${sp.model})` : ""}`;
  if (sp.kind === "tts") return "Voz sintetizada";
  return `${who} · ${sp.name}`;
}

function SpanIcon({ sp }: { sp: TraceSpan }) {
  const cls = "w-3 h-3 shrink-0";
  if (sp.status === "error") return <AlertCircle className={`${cls} text-rose-400`} aria-label="Error" />;
  if (sp.kind === "routing") return <Route className={`${cls} text-amber-300`} aria-hidden="true" />;
  if (sp.kind === "tool") return <Wrench className={`${cls} text-emerald-300`} aria-hidden="true" />;
  if (sp.kind === "agent") return <GitBranch className={`${cls}`} style={{ color: profileFor(sp.agent).color }} aria-hidden="true" />;
  if (sp.kind === "llm") return <Cpu className={`${cls} text-sky-300`} aria-hidden="true" />;
  return <CheckCircle2 className={`${cls} text-emerald-400`} aria-hidden="true" />;
}

interface TurnSummaryProps {
  message: ChatMessageRecord;
}

export const TurnSummary: React.FC<TurnSummaryProps> = ({ message: m }) => {
  const [open, setOpen] = useState(false);
  const [trace, setTrace] = useState<TurnTrace | null>(() => m.trace || (m.turn_id ? traceCache.get(m.turn_id) || null : null));
  const [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (m.trace) setTrace(m.trace);
  }, [m.trace]);

  useEffect(() => {
    if (!open || trace || !m.turn_id || failed) return;
    const turnId = m.turn_id;
    const ctrl = new AbortController();
    setLoading(true);
    fetch(`/api/turns/${encodeURIComponent(turnId)}`, { signal: ctrl.signal })
      .then((r) => (r.ok ? r.json() : null))
      .then((data: TurnTrace | null) => {
        traceCache.set(turnId, data);
        if (data) setTrace(data);
        else setFailed(true);
      })
      .catch((err) => {
        if ((err as Error)?.name !== "AbortError") setFailed(true);
      })
      .finally(() => setLoading(false));
    return () => ctrl.abort();
  }, [open, trace, m.turn_id, failed]);

  const summary: TurnSummaryInfo | null = useMemo(
    () => (trace ? summarizeTrace(trace) : m.turn_summary || null),
    [trace, m.turn_summary],
  );

  // Agents: trace/summary first, then whatever the live stream reported.
  const agents = useMemo(() => {
    const out: string[] = [];
    const push = (a?: string) => {
      if (a && a !== "orchestrator" && !out.includes(a)) out.push(a);
    };
    summary?.agents.forEach(push);
    m.agents_used?.forEach(push);
    if (!out.length && m.agent_id) push(m.agent_id);
    return out;
  }, [summary, m.agents_used, m.agent_id]);

  const toolCount = summary?.tool_count ?? m.tools_executed?.length ?? 0;
  const errorCount =
    summary?.error_count ?? (m.tools_executed || []).filter((t) => t.status && t.status !== "ok" && t.status !== "success").length;
  const hasAnything = Boolean(summary || m.turn_id || toolCount || (m.execution_steps && m.execution_steps.length));
  if (!hasAnything) return null;

  const spans = (trace?.spans || []).slice().sort((a, b) => a.start_ms - b.start_ms);
  const total = Math.max(1, trace?.total_ms || summary?.total_ms || 1);

  return (
    <div className="mt-2.5 pt-2 border-t border-white/[0.06]">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        className="pressable w-full flex items-center gap-2 text-[10.5px] text-slate-400 hover:text-slate-200 rounded-lg -mx-1 px-1 py-0.5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/60"
      >
        <span className="flex items-center -space-x-1 shrink-0">
          {(agents.length ? agents : ["orchestrator"]).slice(0, 4).map((a) => (
            <span
              key={a}
              title={profileFor(a).name}
              className="w-3.5 h-3.5 rounded-full border border-black/30"
              style={{ backgroundColor: profileFor(a).color }}
            />
          ))}
        </span>
        <span className="truncate text-left">
          {agents.length ? agents.map((a) => profileFor(a).name).join(", ") : "Ian"}
          {summary?.route ? ` · ${ROUTE_LABEL[summary.route] || summary.route}` : ""}
          {` · ${toolCount} ${toolCount === 1 ? "herramienta" : "herramientas"}`}
          {summary ? ` · ${fmtMs(summary.total_ms)} · ${fmtCost(summary.cost_usd)}` : ""}
        </span>
        {errorCount > 0 && (
          <span className="shrink-0 px-1.5 rounded-full bg-rose-500/15 border border-rose-400/30 text-rose-200">
            {errorCount} {errorCount === 1 ? "error" : "errores"}
          </span>
        )}
        <span className="ml-auto shrink-0">{open ? <ChevronUp className="w-3 h-3" /> : <ChevronDown className="w-3 h-3" />}</span>
      </button>

      {open && (
        <div className="mt-2 rounded-xl bg-white/[0.025] border border-white/8 px-3 py-2 text-[11px] space-y-1">
          {loading && (
            <div className="flex items-center gap-2 text-slate-400">
              <Loader2 className="w-3 h-3 animate-spin" /> Cargando pasos…
            </div>
          )}

          {spans.length > 0 ? (
            <ol className="space-y-1">
              {spans.map((sp, idx) => {
                const isErr = sp.status === "error";
                const left = Math.min(100, (sp.start_ms / total) * 100);
                const width = Math.max(1.5, Math.min(100 - left, (sp.duration_ms / total) * 100));
                return (
                  <li
                    key={sp.span_id || `${sp.name}-${idx}`}
                    className={`grid grid-cols-[auto_1fr_auto] items-center gap-x-2 gap-y-0.5 rounded-md px-1.5 py-1 ${
                      isErr ? "bg-rose-500/10 border border-rose-400/25" : ""
                    } ${sp.kind === "agent" ? "" : sp.kind === "routing" ? "" : "pl-4"}`}
                  >
                    <SpanIcon sp={sp} />
                    <span className={`truncate ${isErr ? "text-rose-200" : "text-slate-300"}`} title={sp.detail || sp.name}>
                      {spanLabel(sp)}
                    </span>
                    <span className="font-mono text-[10px] text-slate-500 shrink-0">{fmtMs(sp.duration_ms)}</span>
                    <span className="col-start-2 col-span-2 h-1 rounded-full bg-white/[0.04] relative overflow-hidden">
                      <span
                        className="absolute inset-y-0 rounded-full"
                        style={{
                          left: `${left}%`,
                          width: `${width}%`,
                          backgroundColor: isErr ? "#df6c4f" : sp.kind === "agent" ? profileFor(sp.agent).color : sp.kind === "tool" ? "#34d399" : sp.kind === "llm" ? "#60a5fa" : "#e89b48",
                        }}
                      />
                    </span>
                    {isErr && sp.detail && (
                      <span className="col-start-2 col-span-2 text-[10px] text-rose-300/90 break-words">{sp.detail}</span>
                    )}
                  </li>
                );
              })}
            </ol>
          ) : !loading && m.execution_steps && m.execution_steps.length > 0 ? (
            m.execution_steps.map((st) => (
              <div key={st.id} className="flex items-center gap-1.5 text-slate-300">
                {st.status === "error" ? (
                  <AlertCircle className="w-3 h-3 text-rose-400 shrink-0" />
                ) : (
                  <CheckCircle2 className="w-3 h-3 text-emerald-400 shrink-0" />
                )}
                <span className="truncate">{st.label}</span>
              </div>
            ))
          ) : !loading && m.tools_executed && m.tools_executed.length > 0 ? (
            m.tools_executed.map((te, idx) => (
              <div key={`${te.tool}-${idx}`} className="flex items-center gap-1.5 text-slate-300 font-mono text-[10.5px]">
                <Wrench className="w-3 h-3 text-emerald-300 shrink-0" />
                {profileFor(te.agent).name} · {te.tool}
                {te.status && te.status !== "ok" && <span className="text-rose-300">({te.status})</span>}
              </div>
            ))
          ) : (
            !loading && <p className="text-slate-500">No hay detalle guardado para este turno.</p>
          )}

          {summary && (
            <p className="pt-1 text-[10px] text-slate-500 font-mono">
              {summary.llm_calls} llamadas LLM · {fmtMs(summary.total_ms)} · {fmtCost(summary.cost_usd)}
              {trace ? ` · ${trace.tokens_in}→${trace.tokens_out} tokens` : ""}
            </p>
          )}
        </div>
      )}
    </div>
  );
};
