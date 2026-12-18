import React, { useMemo, useState } from "react";
import { AlertTriangle, CalendarClock, Check, Loader2, Search, ShieldAlert, Trash2, X } from "lucide-react";
import type { PendingConfirmation } from "../../types";

const ACTION_META: Record<string, { label: string; icon: React.ElementType }> = {
  delete_event: { label: "Borrar evento", icon: Trash2 },
  update_event: { label: "Mover / editar evento", icon: CalendarClock },
  force_overlap: { label: "Se solapa con otro evento", icon: AlertTriangle },
};

const OVERLAP_RE = /solap|conflict|coincide|overlap/i;
/** El backend añade « 🔎 Ojo: aparece en lo leído de fuera: `valor` (de herramienta), …» al resumen. */
const PROVENANCE_MARK = "🔎";
const PROVENANCE_ITEM_RE = /`([^`]+)`\s*\(de ([^)]+)\)/g;
const TAINT_RE = /contenido externo/i;

interface Provenance {
  value: string;
  source: string;
}

/** Separa el resumen en el texto de la acción y el origen del argumento sospechoso (si el backend lo envía). */
export function splitConfirmationSummary(summary: string): { main: string; provenance: Provenance[]; external: boolean } {
  const text = summary || "";
  const at = text.indexOf(PROVENANCE_MARK);
  const main = (at >= 0 ? text.slice(0, at) : text).trim();
  const provenance: Provenance[] = [];
  if (at >= 0) {
    for (const m of text.slice(at).matchAll(PROVENANCE_ITEM_RE)) provenance.push({ value: m[1], source: m[2].trim() });
  }
  return { main, provenance, external: provenance.length > 0 || TAINT_RE.test(main) };
}

/** Marca en el texto los valores sospechosos (por ejemplo, la dirección copiada de un correo). */
function highlight(text: string, values: string[]): React.ReactNode {
  const vals = values.filter(Boolean).sort((a, b) => b.length - a.length);
  if (vals.length === 0) return text;
  const esc = vals.map((v) => v.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  const parts = text.split(new RegExp(`(${esc.join("|")})`, "g"));
  return parts.map((p, i) =>
    vals.includes(p) ? (
      <mark key={i} className="conf-card__mark">
        {p}
      </mark>
    ) : (
      <React.Fragment key={i}>{p}</React.Fragment>
    ),
  );
}

interface ConfirmationCardProps {
  confirmation: PendingConfirmation;
  onResolve: (id: number, approve: boolean, allowOverlap: boolean) => Promise<void> | void;
}

/** Pending action rendered inline in the chat with one-tap Aprobar / Cancelar. */
export const ConfirmationCard: React.FC<ConfirmationCardProps> = ({ confirmation: c, onResolve }) => {
  const [busy, setBusy] = useState<null | "approve" | "overlap" | "cancel">(null);
  const isGeneric = c.action_type.startsWith("tool:");
  const meta = ACTION_META[c.action_type] || { label: "Acción pendiente", icon: isGeneric ? ShieldAlert : AlertTriangle };
  const Icon = meta.icon;
  const isOverlapOnly = c.action_type === "force_overlap";
  const mentionsOverlap = !isOverlapOnly && OVERLAP_RE.test(c.summary_text || "");
  const { main, provenance, external } = useMemo(() => splitConfirmationSummary(c.summary_text || ""), [c.summary_text]);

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
    "conf-card__btn pressable inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2";

  return (
    <div
      role="group"
      aria-label={`Confirmación pendiente: ${meta.label}${external ? " (contenido externo)" : ""}`}
      data-external={external ? "" : undefined}
      className="conf-card w-full rounded-2xl border border-amber-400/35 bg-amber-500/[0.07] px-4 py-3 animate-specialist-enter"
    >
      <div className="flex items-start gap-2.5">
        <span className="conf-card__icon mt-0.5 p-1.5 rounded-lg bg-amber-500/15 text-ink-amber shrink-0">
          <Icon className="w-3.5 h-3.5" aria-hidden="true" />
        </span>
        <div className="min-w-0 flex-1">
          <p className="conf-card__kicker text-[10.5px] uppercase tracking-wider text-ink-amber/90 font-medium">
            Necesito tu OK · {meta.label}
          </p>
          <p className="conf-card__text text-sm text-fg mt-0.5 whitespace-pre-wrap break-words">{highlight(main, provenance.map((p) => p.value))}</p>

          {provenance.length > 0 && (
            <div className="conf-card__origin" role="note">
              <p className="conf-card__origin-title">
                <Search className="w-3.5 h-3.5" aria-hidden="true" />
                Ojo: este dato viene de contenido externo
              </p>
              <ul>
                {provenance.map((p, i) => (
                  <li key={`${p.value}-${i}`}>
                    <code className="conf-card__mark">{p.value}</code>
                    <span>
                      lo leíste en <b translate="no">{p.source}</b>, no lo dijiste tú
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {provenance.length === 0 && external && (
            <p className="conf-card__origin-title conf-card__origin-title--solo" role="note">
              <Search className="w-3.5 h-3.5" aria-hidden="true" />
              Ian leyó contenido externo en este turno: revisa los datos antes de aprobar.
            </p>
          )}
        </div>
      </div>
      <div className="conf-card__actions flex flex-wrap gap-2 mt-3 sm:pl-9">
        {isOverlapOnly ? (
          <button
            type="button"
            disabled={Boolean(busy)}
            onClick={() => run("overlap")}
            className={`${btn} conf-card__btn--ok bg-emerald-500/20 border border-emerald-400/35 text-ink-emerald focus-visible:ring-emerald-400/70`}
          >
            {busy === "overlap" ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Check className="w-3.5 h-3.5" />}
            Ignorar solapamiento
          </button>
        ) : (
          <button
            type="button"
            disabled={Boolean(busy)}
            onClick={() => run("approve")}
            className={`${btn} conf-card__btn--ok bg-emerald-500/20 border border-emerald-400/35 text-ink-emerald focus-visible:ring-emerald-400/70`}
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
            className={`${btn} bg-amber-500/15 border border-amber-400/35 text-ink-amber focus-visible:ring-amber-400/70`}
          >
            {busy === "overlap" ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <AlertTriangle className="w-3.5 h-3.5" />}
            Ignorar solapamiento
          </button>
        )}
        <button
          type="button"
          disabled={Boolean(busy)}
          onClick={() => run("cancel")}
          className={`${btn} conf-card__btn--no bg-fg/5 border border-fg/10 text-fg-2 hover:text-fg focus-visible:ring-accent/70`}
        >
          {busy === "cancel" ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <X className="w-3.5 h-3.5" />}
          Cancelar
        </button>
      </div>
    </div>
  );
};
