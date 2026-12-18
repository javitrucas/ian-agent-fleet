import React, { useCallback, useState } from "react";
import { ChevronDown, ListChecks, Loader2, RefreshCw, ShieldAlert, ShieldCheck, Undo2 } from "lucide-react";
import { Button, Segmented } from "../ui/kit";
import type { ActionEntry, ActionsResponse, UndoResult, VerifyResult } from "../../types/system";
import { apiSend, errorText } from "./api";
import { ActionStatus, Chip, ConfirmButton, Empty, ErrorNotice, SkeletonRows } from "./parts";
import type { Resource } from "./useResource";
import { ACTION_STATUS_LABEL, VERDICT_LABEL, agoText, argsSummary, prettyJson, sourceLabel, toolTitle, whenText } from "./text";
import { plural } from "../../utils/format";

interface ActionLogProps {
  actions: Resource<ActionsResponse>;
  verify: Resource<VerifyResult>;
  onlyUndoable: boolean;
  onOnlyUndoable: (v: boolean) => void;
  limit: number;
  onMore: () => void;
  tz?: string;
}

const Stamp: React.FC<{ verify: Resource<VerifyResult> }> = ({ verify }) => {
  const v = verify.data;
  let body: React.ReactNode;
  let tone = "idle";
  if (verify.error && !v) {
    tone = "error";
    body = <span>No se pudo comprobar la cadena</span>;
  } else if (!v) {
    body = (
      <>
        <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" />
        <span>Comprobando la cadena…</span>
      </>
    );
  } else if (v.ok) {
    tone = "ok";
    body = (
      <>
        <ShieldCheck className="w-4 h-4" aria-hidden="true" />
        <span>Cadena verificada ✓</span>
        <span className="sys-stamp__n">{v.checked === 0 ? "sin entradas todavía" : plural(v.checked, "entrada", "entradas")}</span>
      </>
    );
  } else {
    tone = "bad";
    body = (
      <>
        <ShieldAlert className="w-4 h-4" aria-hidden="true" />
        <span>Cadena alterada</span>
        <span className="sys-stamp__n">se rompe en la entrada n.º {v.first_bad_id}</span>
      </>
    );
  }
  return (
    <div className={`sys-stamp sys-stamp--${tone}`} role="status">
      {body}
      <Button size="sm" variant="ghost" icon={RefreshCw} onClick={() => void verify.refresh()} disabled={verify.refreshing} className="ml-auto">
        {verify.refreshing && v ? "Verificando…" : "Verificar"}
      </Button>
    </div>
  );
};

const ActionRow: React.FC<{ a: ActionEntry; tz?: string; onUndo: (a: ActionEntry) => Promise<void> }> = ({ a, tz, onUndo }) => {
  const [open, setOpen] = useState(false);
  const sum = argsSummary(a.args_json);
  const taint = a.taint_sources ? a.taint_sources.split(",").map((s) => s.trim()).filter(Boolean) : [];
  const undone = a.status === "undone";
  return (
    <li className={`sys-act ${undone ? "sys-act--undone" : ""}`}>
      <div className="sys-act__main">
        <div className="min-w-0 flex-1">
          <p className="sys-act__title">{toolTitle(a.tool)}</p>
          {sum && <p className="sys-act__sum">{sum}</p>}
          <p className="sys-act__meta">
            <time dateTime={a.created_at} title={whenText(a.created_at, tz)}>
              {agoText(a.created_at)}
            </time>
            {a.agent && <span> · {a.agent}</span>}
          </p>
          <div className="sys-act__chips">
            {VERDICT_LABEL[a.verdict] && <Chip tone={a.verdict === "confirm_taint" ? "warn" : "neutral"}>{VERDICT_LABEL[a.verdict]}</Chip>}
            {undone && <Chip tone="info">Deshecha</Chip>}
            {a.status === "undo_failed" && <Chip tone="bad">{ACTION_STATUS_LABEL.undo_failed}</Chip>}
            {a.status !== "done" && !undone && a.status !== "undo_failed" && <Chip>{ACTION_STATUS_LABEL[a.status] ?? a.status}</Chip>}
            {taint.length > 0 && <Chip tone="warn" title="Fuentes externas que la conversación había leído">Tras leer {taint.map(sourceLabel).join(", ")}</Chip>}
          </div>
        </div>
        <div className="sys-act__side">
          {a.undoable ? (
            <ConfirmButton
              label="Deshacer"
              icon={Undo2}
              question={a.inverse?.label ? `¿Seguro? Se va a ${a.inverse.label}.` : "¿Deshacer esta acción?"}
              confirmLabel="Sí, deshacer"
              ariaLabel={`Deshacer: ${toolTitle(a.tool)}${sum ? ` ${sum}` : ""}`}
              onConfirm={() => onUndo(a)}
            />
          ) : (
            !undone &&
            a.status === "done" && <span className="sys-act__no">No se puede deshacer</span>
          )}
        </div>
      </div>
      <button type="button" className="sys-act__more pressable" aria-expanded={open} onClick={() => setOpen((v) => !v)}>
        <ChevronDown className={`w-3.5 h-3.5 transition-transform ${open ? "rotate-180" : ""}`} aria-hidden="true" />
        {open ? "Ocultar detalle" : "Ver detalle"}
      </button>
      {open && (
        <div className="sys-act__detail">
          <p className="sys-muted">Entrada n.º {a.id} · {whenText(a.created_at, tz)}</p>
          <pre>{prettyJson(a.args_json)}</pre>
          {a.undo_note && <p className="sys-muted">Al deshacer: {a.undo_note}</p>}
        </div>
      )}
    </li>
  );
};

export const ActionLogSection: React.FC<ActionLogProps> = ({ actions, verify, onlyUndoable, onOnlyUndoable, limit, onMore, tz }) => {
  const [message, setMessage] = useState<{ tone: "ok" | "error"; text: string } | null>(null);
  const dismiss = useCallback(() => setMessage(null), []);

  const undo = async (a: ActionEntry) => {
    try {
      const res = await apiSend<UndoResult>("POST", `/api/actions/${a.id}/undo`);
      setMessage({ tone: res.status === "undone" ? "ok" : "error", text: res.message || (res.status === "undone" ? "Deshecho." : `No se pudo deshacer (${res.status}).`) });
    } catch (err) {
      setMessage({ tone: "error", text: `No se pudo deshacer: ${errorText(err)}` });
    } finally {
      await Promise.all([actions.refresh(), verify.refresh()]);
    }
  };

  const list = actions.data?.actions ?? [];
  return (
    <div className="sys-stack">
      <Stamp verify={verify} />
      <div className="sys-toolbar">
        <Segmented
          label="Filtro del registro"
          size="sm"
          value={onlyUndoable ? "undo" : "all"}
          onChange={(v) => onOnlyUndoable(v === "undo")}
          options={[
            { id: "all", label: "Todas" },
            { id: "undo", label: "Solo deshacibles" },
          ]}
        />
        {actions.refreshing && !actions.loading && <Loader2 className="w-4 h-4 animate-spin text-fg-3" aria-label="Actualizando" />}
      </div>

      <ActionStatus message={message} onDismiss={dismiss} />
      {actions.error && <ErrorNotice error={actions.error} onRetry={() => void actions.refresh()} />}

      {actions.loading ? (
        <SkeletonRows rows={4} label="Cargando el registro" />
      ) : list.length === 0 ? (
        !actions.error && (
          <Empty
            icon={ListChecks}
            title={onlyUndoable ? "No hay nada que se pueda deshacer" : "Aún no hay acciones registradas"}
            hint={
              onlyUndoable
                ? "Aquí aparecerán los eventos, recordatorios, gastos y notas que Ian cree y que se pueden revertir."
                : "Ian apunta aquí cada cosa con efectos duraderos (crear eventos, apuntar gastos, escribir notas…) y, si se puede, te deja deshacerla."
            }
          />
        )
      ) : (
        <>
          <ul className="sys-acts">
            {list.map((a) => (
              <ActionRow key={a.id} a={a} tz={tz} onUndo={undo} />
            ))}
          </ul>
          {list.length >= limit && limit < 500 && (
            <Button variant="secondary" size="sm" onClick={onMore} className="self-center">
              Ver más antiguas
            </Button>
          )}
        </>
      )}
    </div>
  );
};
