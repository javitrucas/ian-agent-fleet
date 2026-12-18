import React from "react";
import { AlertTriangle, Check, X } from "lucide-react";
import { agentColor, agentProfile, agentRole, AGENT_STATE_LABEL } from "../../utils/agents";
import { humanToolLabel } from "../../utils/toolLabels";
import { fmtNumber, plural } from "../../utils/format";
import { AgentOrb, MOLA_KEY } from "../../pages/agents/AgentOrb";
import {
  fmtTokens,
  fmtUsd,
  plainLine,
  relTime,
  requestDetailView,
  toolDisplayName,
  type AgentJobs,
  type FleetAgent,
  type ToolFilter,
} from "../../pages/agents/agentUtils";
import { RecentFailures } from "./DetailParts";
import { todayStats, type AgentActivity, type TodayStats } from "../../pages/agents/activityTypes";

/** Datos que comparten las vistas de la flota (Visión y Juguete). */
export interface FleetCardData {
  agent: FleetAgent;
  jobs?: AgentJobs;
  activity?: AgentActivity;
  working: boolean;
  model: string;
}

export interface FleetViewProps {
  items: FleetCardData[];
  loaded: boolean;
  showSubagents: boolean;
  reducedMotion: boolean;
  selectedId?: string;
  onOpen: (id: string) => void;
}

export function doingOf(jobs: AgentJobs | undefined): string {
  const job = jobs?.running[0];
  if (!job) return "";
  return job.current_tool ? humanToolLabel(job.current_tool) : job.task;
}

/** Lo que el agente hace, o lo último que hizo, en una línea. */
export function taskLine(d: FleetCardData): string {
  const doing = doingOf(d.jobs);
  if (d.working) return doing || AGENT_STATE_LABEL.working;
  if (d.jobs?.last?.task) return `Último: ${plainLine(d.jobs.last.task, 90)}`;
  const run = d.activity?.recent_runs?.[0];
  if (run?.summary) return `Último: ${plainLine(run.summary, 90)}`;
  return "Sin trabajo reciente";
}

export function statusText(d: FleetCardData): string {
  if (d.working) {
    const doing = doingOf(d.jobs);
    return doing ? `${AGENT_STATE_LABEL.working} · ${doing}` : AGENT_STATE_LABEL.working;
  }
  const last = d.jobs?.last ? relTime(d.jobs.last.finished_at || d.jobs.last.started_at) : relTime(d.activity?.recent_runs?.[0]?.created_at);
  return last ? `${AGENT_STATE_LABEL.calm} · ${last}` : AGENT_STATE_LABEL.calm;
}

export function cardLabel(d: FleetCardData, t: TodayStats): string {
  return `${d.agent.name}, ${d.agent.profession}. ${statusText(d)}. Hoy: ${plural(t.ok, "llamada correcta", "llamadas correctas")}, ${plural(t.errors, "fallo", "fallos")}, ${fmtUsd(t.costUsd)}. Ver su ficha`;
}

/** Barras de llamadas por día (correctas + errores apiladas). Decorativa con alternativa textual. */
export const Spark: React.FC<{ activity?: AgentActivity; days?: number; className?: string }> = ({ activity, days = 14, className = "" }) => {
  const series = (activity?.series || []).slice(-days);
  if (!series.length) return <span className={`ag-spark ${className}`} aria-hidden="true" />;
  const max = Math.max(1, ...series.map((d) => d.tool_calls));
  const label = `Llamadas por día, últimos ${series.length} días: ${series
    .map((d) => `${d.date.slice(5)} ${d.tool_calls - d.errors} correctas${d.errors ? ` y ${d.errors} con error` : ""}`)
    .join("; ")}`;
  return (
    <span className={`ag-spark ${className}`} role="img" aria-label={label}>
      {series.map((d, i) => {
        const h = Math.max(d.tool_calls ? 10 : 4, (100 * d.tool_calls) / max);
        const errH = d.tool_calls ? (100 * d.errors) / d.tool_calls : 0;
        return (
          <i key={d.date} className={i === series.length - 1 ? "is-today" : undefined} style={{ height: `${h}%` }} title={`${d.date}: ${d.tool_calls} llamadas`}>
            {d.errors > 0 && <b style={{ height: `${Math.max(20, errH)}%` }} />}
          </i>
        );
      })}
    </span>
  );
};

/** ✓ N · ✗ N: las llamadas de hoy; con texto, nunca solo color. */
export const CallPair: React.FC<{ stats: TodayStats; interactive?: { agent: string; onOpen: (id: string) => void }; light?: boolean }> = ({ stats, interactive }) => {
  const open = (filter: ToolFilter) => {
    if (!interactive) return;
    requestDetailView(interactive.agent, "logs", filter);
    interactive.onOpen(interactive.agent);
  };
  const okEl = (
    <>
      <Check className="w-3.5 h-3.5" aria-hidden="true" />
      <span className="font-mono-tabular">{stats.ok}</span>
    </>
  );
  const erEl = (
    <>
      <X className="w-3.5 h-3.5" aria-hidden="true" />
      <span className="font-mono-tabular">{stats.errors}</span>
    </>
  );
  return (
    <span className="ag-calls">
      {interactive ? (
        <button type="button" className="ag-cc" onClick={() => open("ok")} aria-label={`${plural(stats.ok, "llamada correcta", "llamadas correctas")} hoy. Abrir el registro`}>
          {okEl}
        </button>
      ) : (
        <span className="ag-cc" aria-label={`${stats.ok} correctas`}>{okEl}</span>
      )}
      {interactive ? (
        <button
          type="button"
          className={`ag-cc ${stats.errors ? "is-bad" : "is-zero"}`}
          onClick={() => open("error")}
          aria-label={`${plural(stats.errors, "llamada con error", "llamadas con error")} hoy. Abrir el registro de errores`}
        >
          {erEl}
        </button>
      ) : (
        <span className={`ag-cc ${stats.errors ? "is-bad" : "is-zero"}`} aria-label={`${stats.errors} con error`}>{erEl}</span>
      )}
      <span className="ag-calls__lbl">llamadas hoy</span>
    </span>
  );
};

const SubBadge: React.FC<{ jobs?: AgentJobs; show: boolean }> = ({ jobs, show }) => {
  const n = (jobs?.subagents || []).filter((s) => s.status === "running").length;
  if (!show || n === 0) return null;
  return (
    <span className="ag-subbadge font-mono-tabular" title={plural(n, "subagente trabajando", "subagentes trabajando")}>
      +{n}
    </span>
  );
};

/** Herramientas del agente (14 días): en la tesela grande, las más usadas con sus fallos; en las pequeñas, solo las que fallan. */
const ToolMini: React.FC<{ activity?: AgentActivity; all?: boolean }> = ({ activity, all }) => {
  const tools = activity?.top_tools || [];
  if (!tools.length) return null;
  if (all) {
    const max = Math.max(1, ...tools.map((t) => t.count));
    return (
      <div className="ag-toolmini">
        <p className="ag-toolmini__h">Herramientas · 14 días</p>
        <ul>
          {tools.slice(0, 8).map((t) => (
            <li key={t.name} className={t.errors ? "has-errors" : undefined}>
              <span className="ag-toolmini__n first-letter:uppercase" title={t.name}>{toolDisplayName(t.name)}</span>
              <span className="ag-track" role="img" aria-label={`${t.count - t.errors} correctas y ${t.errors} con error`}>
                <i className="is-agent" style={{ width: `${(100 * (t.count - t.errors)) / max}%` }} />
                {t.errors > 0 && <i className="is-bad" style={{ width: `${(100 * t.errors) / max}%` }} />}
              </span>
              <span className="ag-toolmini__c font-mono-tabular">
                {t.count}
                {t.errors > 0 && <b> · {t.errors} ✗</b>}
              </span>
            </li>
          ))}
        </ul>
      </div>
    );
  }
  const failing = tools.filter((t) => t.errors > 0).sort((a, b) => b.errors - a.errors).slice(0, 3);
  return (
    <div className="ag-toolmini is-compact">
      <p className="ag-toolmini__h">Herramientas con fallos · 14 días</p>
      {failing.length ? (
        <ul className="ag-toolmini__chips">
          {failing.map((t) => (
            <li key={t.name} title={`${t.name}: ${t.errors} de ${t.count} llamadas con error`}>
              <span className="ag-toolmini__cn first-letter:uppercase">{toolDisplayName(t.name)}</span>
              <b className="font-mono-tabular">{t.errors} ✗</b>
            </li>
          ))}
        </ul>
      ) : (
        <p className="ag-toolmini__ok">Ninguna ha fallado.</p>
      )}
    </div>
  );
};

/* ───────────── Visión: fila de molas flotando, con estado, tarea, coste y fallos de hoy ───────────── */

export const VisionFleet: React.FC<FleetViewProps> = ({ items, loaded, showSubagents, reducedMotion, selectedId, onOpen }) => (
  <div className="ag-vfleet" role="group" aria-label="Elige un agente">
    {items.map((d, i) => {
      const role = agentRole(d.agent.id);
      const color = agentColor(d.agent.id, d.agent.color);
      const profile = agentProfile(d.agent.id);
      const t = todayStats(d.activity);
      const selected = selectedId === d.agent.id;
      const main = d.agent.id === "orchestrator";
      return (
        <button
          key={d.agent.id}
          type="button"
          className={`ag-vcard pressable ${main ? "is-main" : ""} ${d.working ? "is-working" : ""}`}
          data-mola={MOLA_KEY[role]}
          aria-pressed={selectedId ? selected : undefined}
          aria-label={cardLabel(d, t)}
          onClick={() => onOpen(d.agent.id)}
          style={{ "--i": i } as React.CSSProperties}
        >
          <span className="ag-vcard__orb group">
            <AgentOrb
              role={role}
              color={color}
              ring={profile.ringStyle}
              working={d.working}
              orbSize={main ? "w-[104px] h-[104px]" : "w-[84px] h-[84px]"}
              faceSize={main ? "w-[72px] h-[52px]" : "w-[58px] h-[42px]"}
              reducedMotion={reducedMotion}
            />
            <SubBadge jobs={d.jobs} show={showSubagents} />
          </span>
          <span className="ag-vcard__name font-display">{d.agent.name}</span>
          <span className="ag-vcard__role">{d.agent.profession}</span>
          <span className={`ag-pill ${d.working ? "is-live" : ""}`} title={taskLine(d)}>
            {d.working && <span aria-hidden="true" className="ag-dot" />}
            <span className="truncate">{statusText(d)}</span>
          </span>
          <span className="ag-vcard__task">{taskLine(d)}</span>
          <span className="ag-vcard__stats">
            {loaded ? (
              <>
                <span className="font-mono-tabular">{fmtUsd(t.costUsd)}</span>
                <span className="ag-sep" aria-hidden="true">·</span>
                <span>
                  <span className="font-mono-tabular">{t.calls}</span> llamadas
                </span>
                {t.errors > 0 ? (
                  <span className="ag-vcard__bad">
                    <AlertTriangle className="w-3.5 h-3.5" aria-hidden="true" />
                    <span className="font-mono-tabular">{t.errors}</span> {t.errors === 1 ? "fallo" : "fallos"}
                  </span>
                ) : t.calls > 0 ? (
                  <span className="ag-vcard__good">
                    <Check className="w-3.5 h-3.5" aria-hidden="true" />
                    sin fallos
                  </span>
                ) : (
                  <span className="ag-vcard__idle">sin actividad hoy</span>
                )}
              </>
            ) : (
              <span className="ag-skel" aria-hidden="true" />
            )}
          </span>
        </button>
      );
    })}
  </div>
);

/* ───────────── Juguete: bento con una tesela rica por agente + teselas de flota ───────────── */

const JugueteTile: React.FC<{ d: FleetCardData; variant: "hero" | "wide" | "stack"; cls: string; loaded: boolean; props: FleetViewProps }> = ({
  d,
  variant,
  cls,
  loaded,
  props,
}) => {
  const role = agentRole(d.agent.id);
  const color = agentColor(d.agent.id, d.agent.color);
  const profile = agentProfile(d.agent.id);
  const t = todayStats(d.activity);
  const orb =
    variant === "hero"
      ? { o: "w-[88px] h-[88px] md:w-[132px] md:h-[132px]", f: "w-[60px] h-[44px] md:w-[92px] md:h-[66px]" }
      : variant === "wide"
        ? { o: "w-[80px] h-[80px] md:w-[104px] md:h-[104px]", f: "w-[56px] h-[40px] md:w-[72px] md:h-[52px]" }
        : { o: "w-[80px] h-[80px] md:w-[84px] md:h-[84px]", f: "w-[56px] h-[40px] md:w-[58px] md:h-[42px]" };
  return (
    <article className={`ag-tile ag-jtile is-${variant} ${cls} ${d.working ? "is-working" : ""}`} data-mola={MOLA_KEY[role]}>
      <div className="ag-jtile__top">
        <span className="ag-jtile__orb group">
          <AgentOrb role={role} color={color} ring={profile.ringStyle} working={d.working} orbSize={orb.o} faceSize={orb.f} reducedMotion={props.reducedMotion} />
          <SubBadge jobs={d.jobs} show={props.showSubagents} />
        </span>
        <div className="ag-jtile__head">
          <div className="ag-jtile__title">
            <h3>
              <button type="button" className="ag-stretch" onClick={() => props.onOpen(d.agent.id)} aria-label={cardLabel(d, t)}>
                {d.agent.name}
              </button>
            </h3>
            <span className="ag-jtile__role">{d.agent.profession}</span>
          </div>
          <span className={`ag-pill ${d.working ? "is-live" : ""}`}>
            {d.working && <span aria-hidden="true" className="ag-dot" />}
            <span className="truncate">{statusText(d)}</span>
          </span>
          <p className="ag-jtile__task">{taskLine(d)}</p>
          <CallPair stats={t} interactive={{ agent: d.agent.id, onOpen: props.onOpen }} />
        </div>
      </div>
      <ToolMini activity={d.activity} all={variant === "hero"} />
      {variant === "hero" && d.activity && (
        <div className="ag-toolmini ag-failbox">
          <p className="ag-toolmini__h">Últimos fallos</p>
          <RecentFailures
            calls={d.activity.recent_tool_calls}
            limit={3}
            onOpenLog={() => {
              requestDetailView(d.agent.id, "logs", "error");
              props.onOpen(d.agent.id);
            }}
          />
        </div>
      )}
      <div className="ag-jtile__meta">
        <div>
          <b className="ag-big font-mono-tabular">{loaded ? fmtUsd(t.costUsd) : "—"}</b>
          <span>coste hoy</span>
        </div>
        <div>
          <b className={`ag-mid font-mono-tabular ${t.errors ? "is-bad" : ""}`}>{loaded ? `${fmtNumber(t.errorPct, 1)} %` : "—"}</b>
          <span>de error</span>
        </div>
        <div className="ag-jtile__model">
          <span className="font-mono-tabular ag-model" title={d.model}>{d.model || "—"}</span>
          <span>modelo</span>
        </div>
        <div className="ag-jtile__spark">
          <Spark activity={d.activity} />
          <span>llamadas por día · 14 días</span>
        </div>
      </div>
    </article>
  );
};

export const JugueteBento: React.FC<FleetViewProps> = (props) => {
  const { items, loaded } = props;
  const byId = new Map(items.map((i) => [i.agent.id, i]));
  const ian = byId.get("orchestrator");
  const rest = items.filter((i) => i.agent.id !== "orchestrator");
  const stats = items.map((d) => ({ d, t: todayStats(d.activity) }));
  const totalCost = stats.reduce((s, x) => s + x.t.costUsd, 0);
  const calls = stats.reduce((s, x) => s + x.t.calls, 0);
  const errs = stats.reduce((s, x) => s + x.t.errors, 0);
  const tokIn = stats.reduce((s, x) => s + x.t.tokensIn, 0);
  const tokOut = stats.reduce((s, x) => s + x.t.tokensOut, 0);
  const maxE = Math.max(0, ...stats.map((x) => x.t.errorPct));
  const maxT = Math.max(1, ...stats.map((x) => x.t.tokensIn + x.t.tokensOut));
  const variants: Array<["wide" | "stack", string]> = [["wide", "a-two"], ["stack", "a-one"], ["stack", "a-one"]];
  return (
    <div className="ag-bento">
      {ian && <JugueteTile d={ian} variant="hero" cls="a-hero" loaded={loaded} props={props} />}
      {rest.map((d, i) => {
        const [v, c] = variants[i] || ["stack", "a-one"];
        return <JugueteTile key={d.agent.id} d={d} variant={v} cls={c} loaded={loaded} props={props} />;
      })}

      <section className="ag-tile ag-ftile a-f1" aria-label="Coste de hoy">
        <h2>Coste de hoy</h2>
        <p className="ag-bigp font-mono-tabular">{loaded ? fmtUsd(totalCost) : "—"}</p>
        <p className="ag-fsub">{loaded ? `${plural(calls, "llamada", "llamadas")} entre toda la flota` : "Cargando…"}</p>
        <div className="ag-stackbar" role="img" aria-label={`Reparto del gasto de hoy: ${stats.map((x) => `${x.d.agent.name} ${fmtUsd(x.t.costUsd)}`).join(", ")}`}>
          {stats
            .filter((x) => x.t.costUsd > 0)
            .map((x) => (
              <span key={x.d.agent.id} data-mola={MOLA_KEY[agentRole(x.d.agent.id)]} style={{ flexGrow: Math.max(1, x.t.costUsd * 1000) }} />
            ))}
        </div>
        <ul className="ag-legend">
          {stats.map((x) => (
            <li key={x.d.agent.id} data-mola={MOLA_KEY[agentRole(x.d.agent.id)]}>
              <i aria-hidden="true" />
              {x.d.agent.name} <b className="font-mono-tabular">{fmtUsd(x.t.costUsd)}</b>
            </li>
          ))}
        </ul>
      </section>

      <section className="ag-tile ag-ftile a-f2" aria-label="Tasa de error de hoy">
        <h2>Tasa de error</h2>
        <p className="ag-bigp font-mono-tabular">{loaded ? `${fmtNumber(calls ? (100 * errs) / calls : 0, 1)} %` : "—"}</p>
        <p className="ag-fsub">{loaded ? `${errs} de ${calls} llamadas han fallado hoy` : "Cargando…"}</p>
        <ul className="ag-rows">
          {stats.map((x) => (
            <li key={x.d.agent.id}>
              <span>{x.d.agent.name}</span>
              <span className="ag-track" aria-hidden="true">
                <i className={x.t.errors ? "is-bad" : "is-ok"} style={{ width: `${maxE ? (100 * x.t.errorPct) / maxE : 0}%` }} />
              </span>
              <span className="ag-v font-mono-tabular">{fmtNumber(x.t.errorPct, 1)} %</span>
            </li>
          ))}
        </ul>
      </section>

      <section className="ag-tile ag-ftile a-f3" aria-label="Tokens de hoy">
        <h2>Tokens por agente</h2>
        <p className="ag-bigp font-mono-tabular">{loaded ? fmtTokens(tokIn) : "—"}</p>
        <p className="ag-fsub">{loaded ? `de entrada · ${fmtTokens(tokOut)} de salida (hoy)` : "Cargando…"}</p>
        <ul className="ag-rows">
          {stats.map((x) => (
            <li key={x.d.agent.id} data-mola={MOLA_KEY[agentRole(x.d.agent.id)]}>
              <span>{x.d.agent.name}</span>
              <span className="ag-track" aria-hidden="true">
                <i className="is-agent" style={{ width: `${(100 * (x.t.tokensIn + x.t.tokensOut)) / maxT}%` }} />
              </span>
              <span className="ag-v font-mono-tabular">{fmtTokens(x.t.tokensIn + x.t.tokensOut)}</span>
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
};
