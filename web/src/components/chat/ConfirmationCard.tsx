import React, { useState } from "react";
import { AlertTriangle, CalendarClock, Check, Loader2, Trash2, X } from "lucide-react";
import type { PendingConfirmation } from "../../types";

const ACTION_META: Record<string, { label: string; icon: React.ElementType }> = {
  delete_event: { label: "Borrar evento", icon: Trash2 },
  update_event: { label: "Mover / editar evento", icon: CalendarClock },
  force_overlap: { label: "Se solapa con otro evento", icon: AlertTriangle },
};

const OVERLAP_RE = /solap|conflict|coincide|overlap/i;

interface ConfirmationCardProps {
  confirmation: PendingConfirmation;
  onResolve: (id: number, approve: boolean, allowOverlap: boolean) => Promise<void> | void;
}

/** Pending action rendered inline in the chat with one-tap Aprobar / Cancelar. */
export const ConfirmationCard: React.FC<ConfirmationCardProps> = ({ confirmation: c, onResolve }) => {
  const [busy, setBusy] = useState<null | "approve" | "overlap" | "cancel">(null);
  const meta = ACTION_META[c.action_type] || { label: "Acción pendiente", icon: AlertTriangle };
  const Icon = meta.icon;
  const isOverlapOnly = c.action_type === "force_overlap";
  const mentionsOverlap = !isOverlapOnly && OVERLAP_RE.test(c.summary_text || "");

  const run = async (kind: "approve" | "overlap" | "cancel") => {
    if (busy) return;
    setBusy(kind);
    try {
      await onResolve(c.confirmation_id, kind !== "cancel", kind === "overlap");
    } finally {
      setBusy(null);
    }
  };

  const btn =
    "pressable inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2";

  return (
    <div
      role="group"
      aria-label={`Confirmación pendiente: ${meta.label}`}
      className="w-full rounded-2xl border border-amber-400/35 bg-amber-500/[0.07] px-4 py-3 animate-specialist-enter"
    >
      <div className="flex items-start gap-2.5">
        <span className="mt-0.5 p-1.5 rounded-lg bg-amber-500/15 text-amber-300 shrink-0">
          <Icon className="w-3.5 h-3.5" aria-hidden="true" />
        </span>
        <div className="min-w-0 flex-1">
          <p className="text-[10.5px] uppercase tracking-wider text-amber-300/90 font-medium">
            Necesito tu OK · {meta.label}
          </p>
          <p className="text-sm text-slate-100 mt-0.5 whitespace-pre-wrap break-words">{c.summary_text}</p>
        </div>
      </div>
      <div className="flex flex-wrap gap-2 mt-3 sm:pl-9">
        {isOverlapOnly ? (
          <button
            type="button"
            disabled={Boolean(busy)}
            onClick={() => run("overlap")}
            className={`${btn} bg-emerald-500/20 border border-emerald-400/35 text-emerald-200 focus-visible:ring-emerald-400/70`}
          >
            {busy === "overlap" ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Check className="w-3.5 h-3.5" />}
            Ignorar solapamiento
          </button>
        ) : (
          <button
            type="button"
            disabled={Boolean(busy)}
            onClick={() => run("approve")}
            className={`${btn} bg-emerald-500/20 border border-emerald-400/35 text-emerald-200 focus-visible:ring-emerald-400/70`}
          >
            {busy === "approve" ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Check className="w-3.5 h-3.5" />}
            Aprobar
          </button>
        )}
        {mentionsOverlap && (
          <button
            type="button"
            disabled={Boolean(busy)}
            onClick={() => run("overlap")}
            className={`${btn} bg-amber-500/15 border border-amber-400/35 text-amber-200 focus-visible:ring-amber-400/70`}
          >
            {busy === "overlap" ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <AlertTriangle className="w-3.5 h-3.5" />}
            Ignorar solapamiento
          </button>
        )}
        <button
          type="button"
          disabled={Boolean(busy)}
          onClick={() => run("cancel")}
          className={`${btn} bg-white/5 border border-white/10 text-slate-300 hover:text-white focus-visible:ring-cyan-400/70`}
        >
          {busy === "cancel" ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <X className="w-3.5 h-3.5" />}
          Cancelar
        </button>
      </div>
    </div>
  );
};
