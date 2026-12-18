import React, { useCallback, useState } from "react";
import { Check, Handshake } from "lucide-react";
import { Button } from "../ui/kit";
import type { Commitment, CommitmentsResponse } from "../../types/system";
import { apiSend, errorText } from "./api";
import { ActionStatus, Chip, ConfirmButton, Empty, ErrorNotice, SkeletonRows } from "./parts";
import type { Resource } from "./useResource";
import { agoText, untilText, whenText } from "./text";

export function commitmentKind(kind: string, who: string): string {
  const w = who.trim();
  if (kind === "promesa_ian") return `Ian prometió${w ? ` a ${w}` : ""}`;
  if (kind === "promesa_usuario") return `Prometiste${w ? ` a ${w}` : ""}`;
  return w ? `Esperando a ${w}` : "Esperando respuesta";
}

export const CommitmentsSection: React.FC<{ commitments: Resource<CommitmentsResponse>; tz?: string }> = ({ commitments, tz }) => {
  const [message, setMessage] = useState<{ tone: "ok" | "error"; text: string } | null>(null);
  const [busyId, setBusyId] = useState<number | null>(null);
  const dismiss = useCallback(() => setMessage(null), []);

  const close = async (c: Commitment, status: "hecho" | "descartado") => {
    setBusyId(c.id);
    try {
      const res = await apiSend<{ result?: { status?: string; message?: string } }>("POST", `/api/commitments/${c.id}/close`, { status });
      const st = res.result?.status;
      if (st === "ok" || st === "already_closed") {
        setMessage({ tone: "ok", text: status === "hecho" ? "Marcado como hecho." : "Compromiso descartado." });
      } else {
        setMessage({ tone: "error", text: res.result?.message || `No se pudo cerrar (${st ?? "error"}).` });
      }
    } catch (err) {
      setMessage({ tone: "error", text: `No se pudo cerrar: ${errorText(err)}` });
    } finally {
      setBusyId(null);
      await commitments.refresh();
    }
  };

  const list = commitments.data?.commitments ?? [];
  return (
    <div className="sys-stack">
      <p className="sys-intro">Lo que Ian ha prometido, lo que tú has prometido y lo que estás esperando de otros. Ian te lo recuerda cuando vence.</p>
      <ActionStatus message={message} onDismiss={dismiss} />
      {commitments.error && <ErrorNotice error={commitments.error} onRetry={() => void commitments.refresh()} />}
      {commitments.loading ? (
        <SkeletonRows rows={3} label="Cargando compromisos" />
      ) : list.length === 0 ? (
        !commitments.error && (
          <Empty
            icon={Handshake}
            title="Sin compromisos abiertos"
            hint="Cuando prometas algo, Ian prometa algo o quede pendiente una respuesta, lo apuntará aquí hasta que lo cierres."
          />
        )
      ) : (
        <ul className="sys-list">
          {list.map((c) => {
            const overdue = c.status === "vencido" || (c.due_at ? new Date(c.due_at).getTime() < Date.now() : false);
            return (
              <li key={c.id} className="sys-item sys-item--col">
                <div className="sys-item__row">
                  <div className="min-w-0 flex-1">
                    <p className="sys-item__title sys-item__title--wrap">{c.text}</p>
                    <p className="sys-item__meta">
                      {commitmentKind(c.kind, c.counterparty)} · apuntado {agoText(c.created_at)}
                    </p>
                    {c.quote && <p className="sys-quote">«{c.quote}»</p>}
                  </div>
                  {c.due_at ? (
                    <Chip tone={overdue ? "bad" : "neutral"} title={whenText(c.due_at, tz)}>
                      {overdue ? "Vencido" : `Vence ${untilText(c.due_at)}`}
                    </Chip>
                  ) : (
                    <Chip>Sin fecha</Chip>
                  )}
                </div>
                <div className="sys-item__actions">
                  <Button size="sm" variant="primary" icon={Check} disabled={busyId === c.id} onClick={() => void close(c, "hecho")} aria-label={`Marcar como hecho: ${c.text}`}>
                    Hecho
                  </Button>
                  <ConfirmButton
                    label="Descartar"
                    variant="ghost"
                    question="¿Descartarlo sin hacerlo?"
                    confirmLabel="Sí, descartar"
                    ariaLabel={`Descartar el compromiso: ${c.text}`}
                    disabled={busyId === c.id}
                    onConfirm={() => close(c, "descartado")}
                  />
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
};
