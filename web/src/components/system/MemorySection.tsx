import React, { useCallback, useState } from "react";
import { GitMerge, Layers, Undo2 } from "lucide-react";
import type { MemoryMerge, MergesResponse } from "../../types/system";
import { apiSend, errorText } from "./api";
import { ActionStatus, Chip, ConfirmButton, Empty, ErrorNotice, SkeletonRows } from "./parts";
import type { Resource } from "./useResource";
import { agoText, whenText } from "./text";

export const MemorySection: React.FC<{ merges: Resource<MergesResponse>; tz?: string }> = ({ merges, tz }) => {
  const [message, setMessage] = useState<{ tone: "ok" | "error"; text: string } | null>(null);
  const dismiss = useCallback(() => setMessage(null), []);

  const undo = async (m: MemoryMerge) => {
    try {
      const res = await apiSend<{ status: string; message?: string; restored?: { summary?: string } }>("POST", `/api/memory/merges/${m.id}/undo`);
      if (res.status === "undone") {
        setMessage({ tone: "ok", text: `Fusión deshecha: la pista «${res.restored?.summary || m.dropped_key || ""}» vuelve a estar activa.` });
      } else if (res.status === "already_undone") {
        setMessage({ tone: "ok", text: "Esa fusión ya se había deshecho." });
      } else {
        setMessage({ tone: "error", text: res.message || `No se pudo deshacer la fusión (${res.status}).` });
      }
    } catch (err) {
      setMessage({ tone: "error", text: `No se pudo deshacer la fusión: ${errorText(err)}` });
    } finally {
      await merges.refresh();
    }
  };

  const list = merges.data?.merges ?? [];
  return (
    <div className="sys-stack">
      <p className="sys-intro">
        De vez en cuando Ian junta pistas de memoria casi idénticas en una sola. Aquí ves cada fusión y puedes deshacerla: la pista retirada vuelve a estar activa.
      </p>
      <ActionStatus message={message} onDismiss={dismiss} />
      {merges.error && <ErrorNotice error={merges.error} onRetry={() => void merges.refresh()} />}
      {merges.loading ? (
        <SkeletonRows rows={3} label="Cargando fusiones" />
      ) : list.length === 0 ? (
        !merges.error && (
          <Empty
            icon={Layers}
            title="Ninguna fusión reciente"
            hint="Cuando Ian consolide dos pistas parecidas de la memoria, la verás aquí con lo que conservó y lo que retiró."
          />
        )
      ) : (
        <ul className="sys-list">
          {list.map((m) => (
            <li key={m.id} className={`sys-item sys-item--col ${m.undone ? "sys-item--dim" : ""}`}>
              <div className="sys-item__row">
                <span className="sys-item__icon" aria-hidden="true">
                  <GitMerge className="w-4 h-4" />
                </span>
                <div className="min-w-0 flex-1">
                  <p className="sys-item__title">Se quedó con: {m.kept_summary || m.kept_key || `pista ${m.kept_id}`}</p>
                  <p className="sys-item__meta sys-item__meta--wrap">
                    Retiró: {m.dropped_summary || m.dropped_key || `pista ${m.dropped_id}`}
                  </p>
                  <p className="sys-item__meta">
                    <time dateTime={m.merged_at} title={whenText(m.merged_at, tz)}>
                      {agoText(m.merged_at)}
                    </time>{" "}
                    · {Math.round((m.similarity || 0) * 100)} % de parecido · suma {m.evidence_carried} {m.evidence_carried === 1 ? "evidencia" : "evidencias"}
                  </p>
                </div>
                {m.undone ? (
                  <Chip tone="info">Deshecha</Chip>
                ) : (
                  <ConfirmButton
                    label="Deshacer fusión"
                    icon={Undo2}
                    question="¿Separar de nuevo las dos pistas?"
                    confirmLabel="Sí, deshacer"
                    ariaLabel={`Deshacer la fusión de ${m.dropped_key || m.dropped_id}`}
                    onConfirm={() => undo(m)}
                  />
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
};
