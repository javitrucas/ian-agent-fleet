import React, { useCallback, useState } from "react";
import { AlertTriangle, Check, CheckCircle2, Clock, Loader2, ShieldAlert, X } from "lucide-react";
import { Button, Segmented } from "../ui/kit";
import type { ApprovalStats, ApprovalsResponse, PendingApproval } from "../../types/system";
import { apiSend, errorText } from "./api";
import { ActionStatus, Chip, Empty, ErrorNotice, SkeletonRows, Stat } from "./parts";
import type { Resource } from "./useResource";
import { agoText, approvalTitle, parseApproval, secondsText, sourceLabel } from "./text";
import { plural } from "../../utils/format";

const OVERLAP_RE = /solap|conflict|coincide|overlap/i;

interface ApprovalsProps {
  approvals: Resource<ApprovalsResponse>;
  stats: Resource<ApprovalStats>;
  statsDays: number;
  onStatsDays: (d: number) => void;
}

const ApprovalCard: React.FC<{
  item: PendingApproval;
  ttlHours: number;
  onResolve: (item: PendingApproval, approve: boolean, allowOverlap: boolean) => Promise<void>;
}> = ({ item, ttlHours, onResolve }) => {
  const [busy, setBusy] = useState<null | "approve" | "overlap" | "reject">(null);
  const parsed = parseApproval(item.summary_text);
  const suspicious = parsed.tainted || parsed.suspects.length > 0;
  const overlapOnly = item.action_type === "force_overlap";
  const mentionsOverlap = !overlapOnly && OVERLAP_RE.test(item.summary_text || "");
  const expires = (() => {
    const t = new Date(item.created_at).getTime();
    if (Number.isNaN(t) || !ttlHours) return "";
    const left = t + ttlHours * 3600_000 - Date.now();
    if (left <= 0) return "caduca ya";
    const h = left / 3600_000;
    return h < 1 ? `caduca en ${Math.max(1, Math.round(h * 60))} min` : `caduca en ${Math.round(h)} h`;
  })();

  const run = async (kind: "approve" | "overlap" | "reject") => {
    if (busy) return;
    setBusy(kind);
    try {
      await onResolve(item, kind !== "reject", kind === "overlap");
    } finally {
      setBusy(null);
    }
  };

  return (
    <article className={`sys-approval ${suspicious ? "sys-approval--alert" : ""}`} aria-label={`Aprobación pendiente: ${approvalTitle(item.action_type)}`}>
      <header className="sys-approval__head">
        <span className="sys-approval__icon" aria-hidden="true">
          {suspicious ? <ShieldAlert className="w-4 h-4" /> : <AlertTriangle className="w-4 h-4" />}
        </span>
        <div className="min-w-0 flex-1">
          <h3 className="sys-approval__title">{approvalTitle(item.action_type)}</h3>
          <p className="sys-approval__meta">
            <Clock className="w-3 h-3 shrink-0" aria-hidden="true" />
            <span>
              {agoText(item.created_at)}
              {expires ? ` · ${expires}` : ""}
            </span>
          </p>
          {parsed.tainted && (
            <div className="mt-1.5">
              <Chip tone="warn">Tras leer contenido externo</Chip>
            </div>
          )}
        </div>
      </header>

      {parsed.args.length > 0 ? (
        <dl className="sys-args">
          {parsed.args.map(([k, v], i) => (
            <div key={`${k}-${i}`}>
              <dt>{k}</dt>
              <dd>{v}</dd>
            </div>
          ))}
        </dl>
      ) : (
        <p className="sys-approval__text">{parsed.headline || item.summary_text}</p>
      )}

      {parsed.sources.length > 0 && (
        <p className="sys-approval__src">
          Ian había leído: {parsed.sources.map((s) => sourceLabel(s)).join(", ")}.
        </p>
      )}

      {parsed.suspects.length > 0 && (
        <div className="sys-suspect" role="group" aria-label="Argumento sospechoso">
          <p className="sys-suspect__label">Argumento sospechoso: sale de lo que se leyó, no de ti</p>
          <ul>
            {parsed.suspects.map((s, i) => (
              <li key={`${s.token}-${i}`}>
                <code className="sys-suspect__tok">{s.token}</code>
                <span className="sys-suspect__from">apareció en {sourceLabel(s.source)}</span>
              </li>
            ))}
          </ul>
        </div>
      )}

      <footer className="sys-approval__actions">
        <Button
          variant="primary"
          icon={busy === "approve" || busy === "overlap" ? undefined : Check}
          disabled={Boolean(busy)}
          onClick={() => void run(overlapOnly ? "overlap" : "approve")}
        >
          {(busy === "approve" || busy === "overlap") && <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" />}
          {overlapOnly ? "Ignorar solapamiento" : "Aprobar"}
        </Button>
        {mentionsOverlap && (
          <Button variant="secondary" icon={AlertTriangle} disabled={Boolean(busy)} onClick={() => void run("overlap")}>
            Aprobar ignorando el solapamiento
          </Button>
        )}
        <Button variant="secondary" icon={busy === "reject" ? undefined : X} disabled={Boolean(busy)} onClick={() => void run("reject")}>
          {busy === "reject" && <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" />}
          Rechazar
        </Button>
      </footer>
    </article>
  );
};

export const ApprovalsSection: React.FC<ApprovalsProps> = ({ approvals, stats, statsDays, onStatsDays }) => {
  const [message, setMessage] = useState<{ tone: "ok" | "error"; text: string } | null>(null);
  const dismiss = useCallback(() => setMessage(null), []);

  const resolve = async (item: PendingApproval, approve: boolean, allowOverlap: boolean) => {
    try {
      const res = await apiSend<{ reply?: string }>("POST", `/api/confirmations/${item.confirmation_id}`, {
        session_id: item.session_id,
        approve,
        allow_overlap: allowOverlap,
      });
      const reply = String(res?.reply || "").replace(/\s+/g, " ").trim();
      setMessage({ tone: "ok", text: `${approve ? "Aprobada" : "Rechazada"}. ${reply.length > 220 ? `${reply.slice(0, 219)}…` : reply}`.trim() });
    } catch (err) {
      setMessage({ tone: "error", text: `No se pudo ${approve ? "aprobar" : "rechazar"}: ${errorText(err)}` });
    } finally {
      await Promise.all([approvals.refresh(), stats.refresh()]);
    }
  };

  const pending = approvals.data?.pending ?? [];
  const s = stats.data;
  const decided = s ? s.confirmed + s.cancelled : 0;
  const rate = s?.approval_rate ?? null;
  const rubberStamp = rate !== null && decided >= 5 && rate >= 0.9;

  return (
    <div className="sys-stack">
      <ActionStatus message={message} onDismiss={dismiss} />

      {approvals.error && <ErrorNotice error={approvals.error} onRetry={() => void approvals.refresh()} />}

      {approvals.loading ? (
        <SkeletonRows rows={2} label="Cargando aprobaciones" />
      ) : pending.length === 0 ? (
        !approvals.error && (
          <Empty
            icon={CheckCircle2}
            title="Nada espera tu OK"
            hint="Cuando Ian quiera hacer algo delicado (borrar un evento, enviar un correo o actuar tras leer contenido externo) te lo pedirá aquí, en el chat y en Telegram."
          />
        )
      ) : (
        <div className="sys-approvals" role="list">
          {pending.map((p) => (
            <div role="listitem" key={p.confirmation_id}>
              <ApprovalCard item={p} ttlHours={approvals.data?.ttl_hours ?? 0} onResolve={resolve} />
            </div>
          ))}
        </div>
      )}

      <section className="sys-sub" aria-label="Estadísticas de aprobación">
        <div className="sys-sub__head">
          <h3 className="sys-sub__title">Cómo apruebas</h3>
          <Segmented
            label="Periodo"
            size="sm"
            value={String(statsDays)}
            onChange={(v) => onStatsDays(Number(v))}
            options={[
              { id: "7", label: "7 días" },
              { id: "30", label: "30 días" },
              { id: "90", label: "90 días" },
            ]}
          />
        </div>
        {stats.error && !s ? (
          <ErrorNotice compact error={stats.error} onRetry={() => void stats.refresh()} />
        ) : !s ? (
          <SkeletonRows rows={1} label="Cargando estadísticas" />
        ) : s.total === 0 ? (
          <p className="sys-muted">Sin aprobaciones en los últimos {plural(s.days, "día", "días")}.</p>
        ) : (
          <>
            <div className="sys-stats">
              <Stat label="Aprobadas" value={s.confirmed} tone="ok" />
              <Stat label="Rechazadas" value={s.cancelled} />
              <Stat label="Sin resolver" value={s.pending} tone={s.pending ? "warn" : "neutral"} />
              <Stat label="Tasa de aprobación" value={rate === null ? "—" : `${Math.round(rate * 100)} %`} tone={rubberStamp ? "warn" : "neutral"} />
              <Stat label="Mediana hasta aprobar" value={secondsText(s.median_seconds_to_approve)} />
            </div>
            {rubberStamp && (
              <p className="sys-hint">
                <ShieldAlert className="w-4 h-4 shrink-0" aria-hidden="true" />
                {s.note} Puedes crear uno en «Permisos permanentes».
              </p>
            )}
          </>
        )}
      </section>
    </div>
  );
};
