import React, { useCallback, useState } from "react";
import { Cpu, Square } from "lucide-react";
import type { ExecutorStats, LiveAgentJob, LiveJobsResponse } from "../../types/system";
import { apiSend, errorText } from "./api";
import { ActionStatus, Chip, ConfirmButton, Empty, ErrorNotice, SkeletonRows, Stat } from "./parts";
import type { Resource } from "./useResource";
import { agoText, elapsedText } from "./text";
import { agentProfile, agentRole } from "../../utils/agents";
import { plural } from "../../utils/format";

interface JobsProps {
  live: Resource<LiveJobsResponse>;
  executor: Resource<ExecutorStats>;
}

const STATUS: Record<string, { label: string; tone: "ok" | "warn" | "bad" | "info" | "neutral" }> = {
  running: { label: "En curso", tone: "info" },
  queued: { label: "En cola", tone: "neutral" },
  done: { label: "Terminado", tone: "ok" },
  error: { label: "Con error", tone: "bad" },
  cancelled: { label: "Cancelado", tone: "neutral" },
  interrupted: { label: "Interrumpido", tone: "warn" },
  confirmation_required: { label: "Espera tu OK", tone: "warn" },
};
const MOLA: Record<string, string> = { orchestrator: "ian", engineer: "val", graphics: "nat", browser: "eli" };
const MODE: Record<string, string> = { foreground: "En el chat", background: "En segundo plano", subagent: "Subagente" };

const JobRow: React.FC<{ j: LiveAgentJob; active: boolean; onCancel?: (j: LiveAgentJob) => Promise<void> }> = ({ j, active, onCancel }) => {
  const st = STATUS[j.status] ?? { label: j.status, tone: "neutral" as const };
  const prof = agentProfile(j.agent_name);
  return (
    <li className="sys-item sys-item--col">
      <div className="sys-item__row">
        <span className="sys-agentdot" style={{ background: `var(--mola-${MOLA[agentRole(j.agent_name)]}-fg)` }} aria-hidden="true" />
        <div className="min-w-0 flex-1">
          <p className="sys-item__title sys-item__title--wrap">{j.task || "(sin descripción)"}</p>
          <p className="sys-item__meta">
            {prof.name} · {MODE[j.mode] ?? j.mode}
            {j.model_name ? ` · ${j.model_name}` : ""}
            {active && j.current_tool ? ` · ${j.current_tool}` : ""}
            {active ? ` · ${elapsedText(j.elapsed_ms)}` : j.finished_at ? ` · ${agoText(j.finished_at)}` : ""}
          </p>
          {!active && (j.error || j.reply_preview) && (
            <p className="sys-item__meta sys-item__meta--wrap">{(j.error || j.reply_preview).slice(0, 160)}</p>
          )}
        </div>
        <Chip tone={st.tone}>{j.cancel_requested && active ? "Cancelando…" : st.label}</Chip>
        {active && onCancel && !j.cancel_requested && (
          <ConfirmButton
            label="Cancelar"
            icon={Square}
            question="¿Parar este trabajo?"
            confirmLabel="Sí, cancelar"
            ariaLabel={`Cancelar el trabajo: ${j.task}`}
            onConfirm={() => onCancel(j)}
          />
        )}
      </div>
    </li>
  );
};

export const JobsSection: React.FC<JobsProps> = ({ live, executor }) => {
  const [message, setMessage] = useState<{ tone: "ok" | "error"; text: string } | null>(null);
  const dismiss = useCallback(() => setMessage(null), []);

  const cancel = async (j: LiveAgentJob) => {
    try {
      await apiSend("POST", `/api/agents/live/${encodeURIComponent(j.job_id)}/cancel`);
      setMessage({ tone: "ok", text: "Cancelación pedida: el trabajo parará en cuanto termine su paso actual." });
    } catch (err) {
      setMessage({ tone: "error", text: `No se pudo cancelar: ${errorText(err)}` });
    } finally {
      await live.refresh();
    }
  };

  const d = live.data;
  const running = d?.running ?? [];
  const queued = d?.queued ?? (d?.recent ?? []).filter((j) => j.status === "queued");
  const recent = (d?.recent ?? []).filter((j) => j.status !== "running" && j.status !== "queued").slice(0, 8);
  const ex = executor.data;

  return (
    <div className="sys-stack">
      {ex && (
        <div className="sys-stats">
          <Stat label="Trabajando" value={ex.running} tone={ex.running ? "info" : "neutral"} hint={`de ${ex.max_workers} hilos`} />
          <Stat label="Esperando hilo" value={ex.queued} tone={ex.queued ? "warn" : "neutral"} />
          <Stat label="Agentes en vivo" value={running.length + queued.length} />
        </div>
      )}
      <ActionStatus message={message} onDismiss={dismiss} />
      {live.error && <ErrorNotice error={live.error} onRetry={() => void live.refresh()} />}
      {live.loading ? (
        <SkeletonRows rows={2} label="Cargando la cola" />
      ) : running.length + queued.length === 0 ? (
        !live.error && (
          <Empty
            icon={Cpu}
            title="No hay trabajos en curso"
            hint="Cuando Ian o un compañero trabajen en segundo plano (informes, subagentes, tareas de código) los verás aquí y podrás cancelarlos."
          />
        )
      ) : (
        <>
          {running.length > 0 && (
            <section className="sys-sub" aria-label="En curso">
              <h3 className="sys-sub__title">En curso · {running.length}</h3>
              <ul className="sys-list">
                {running.map((j) => (
                  <JobRow key={j.job_id} j={j} active onCancel={cancel} />
                ))}
              </ul>
            </section>
          )}
          {queued.length > 0 && (
            <section className="sys-sub" aria-label="En cola">
              <h3 className="sys-sub__title">En cola · {queued.length}</h3>
              <ul className="sys-list">
                {queued.map((j) => (
                  <JobRow key={j.job_id} j={j} active onCancel={cancel} />
                ))}
              </ul>
            </section>
          )}
        </>
      )}
      {recent.length > 0 && (
        <section className="sys-sub" aria-label="Terminados">
          <h3 className="sys-sub__title">{plural(recent.length, "terminado reciente", "terminados recientes")}</h3>
          <ul className="sys-list">
            {recent.map((j) => (
              <JobRow key={j.job_id} j={j} active={false} />
            ))}
          </ul>
        </section>
      )}
    </div>
  );
};
