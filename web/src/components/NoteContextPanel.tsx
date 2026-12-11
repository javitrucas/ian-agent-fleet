import React, { useState } from "react";
import { ArrowDownLeft, ArrowUpRight, Check, GitCommitHorizontal, GitFork, Link2, Loader2, Plus, Sparkles, X } from "lucide-react";
import type { NoteHistoryEntry, NoteRelationCard, NoteRelationsResponse } from "../types";
import { ORIGIN_META, agentName, originOf, relativeDay } from "../utils/notes";

export type LinkReviewAction = "accept" | "reject" | "link";

interface NoteContextPanelProps {
  relations: NoteRelationsResponse | null;
  history: NoteHistoryEntry[] | null;
  loading: boolean;
  onOpen: (path: string) => void;
  onReview: (target: string, action: LinkReviewAction) => Promise<void>;
  onShowGraph: () => void;
}

const Section: React.FC<{ title: string; count?: number; hint?: string; icon: React.ReactNode; children: React.ReactNode }> = ({
  title,
  count,
  hint,
  icon,
  children,
}) => (
  <section className="space-y-1.5">
    <h4 className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wide text-slate-400">
      {icon}
      {title}
      {typeof count === "number" && <span className="ml-auto font-mono-tabular text-slate-500 normal-case">{count}</span>}
    </h4>
    {hint && <p className="text-[10.5px] text-slate-500 leading-snug">{hint}</p>}
    {children}
  </section>
);

const OriginDot: React.FC<{ origin?: string; path?: string | null }> = ({ origin, path }) => (
  <span
    className={`w-1.5 h-1.5 rounded-full shrink-0 ${ORIGIN_META[originOf(origin, path || "")].dot}`}
    title={ORIGIN_META[originOf(origin, path || "")].label}
    aria-hidden="true"
  />
);

const LinkRow: React.FC<{ card: NoteRelationCard; onOpen: (p: string) => void }> = ({ card, onOpen }) =>
  card.path ? (
    <button
      type="button"
      onClick={() => onOpen(card.path!)}
      className="pressable w-full text-left rounded-lg px-2 py-1.5 hover:bg-white/[0.05] flex items-center gap-2 text-xs text-slate-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/70"
      title={card.summary || card.title}
    >
      <OriginDot origin={card.origin} path={card.path} />
      <span className="truncate">{card.title}</span>
    </button>
  ) : (
    <p className="px-2 py-1.5 text-xs text-slate-500 flex items-center gap-2" title="Enlace a una nota que todavía no existe">
      <span className="w-1.5 h-1.5 rounded-full border border-slate-500 shrink-0" aria-hidden="true" />
      <span className="truncate italic">{card.title}</span>
    </p>
  );

export const NoteContextPanel: React.FC<NoteContextPanelProps> = ({ relations, history, loading, onOpen, onReview, onShowGraph }) => {
  const [busy, setBusy] = useState<string | null>(null);

  const review = async (target: string, action: LinkReviewAction) => {
    setBusy(`${target}:${action}`);
    try {
      await onReview(target, action);
    } finally {
      setBusy(null);
    }
  };

  if (!relations) {
    return (
      <div className="p-4 text-xs text-slate-500 flex items-center gap-2">
        {loading ? <Loader2 className="w-3.5 h-3.5 animate-spin" aria-hidden="true" /> : null}
        {loading ? "Cargando conexiones…" : "Abre una nota para ver sus conexiones."}
      </div>
    );
  }

  const empty = (text: string) => <p className="px-2 text-[11px] text-slate-500">{text}</p>;
  const humanBacklinks = relations.backlinks.filter((c) => originOf(c.origin, c.path || "") !== "agente");
  const indexBacklinks = relations.backlinks.filter((c) => originOf(c.origin, c.path || "") === "agente");
  const total = relations.outgoing.length + humanBacklinks.length + relations.agent_links.length;

  return (
    <div className="p-4 space-y-5">
      <div className="flex items-center justify-between gap-2">
        <p className="text-xs text-slate-300">
          <span className="font-semibold text-white">{total}</span> conexiones
        </p>
        <button
          type="button"
          onClick={onShowGraph}
          className="pressable min-h-[30px] px-2.5 rounded-full text-[11px] border border-white/10 text-slate-300 hover:text-white hover:bg-white/[0.05] inline-flex items-center gap-1.5"
        >
          <GitFork className="w-3 h-3" aria-hidden="true" /> Ver en el grafo
        </button>
      </div>

      <Section title="Enlaza a" count={relations.outgoing.length} icon={<ArrowUpRight className="w-3 h-3" aria-hidden="true" />}>
        {relations.outgoing.length ? relations.outgoing.map((c, i) => <LinkRow key={`${c.path}-${i}`} card={c} onOpen={onOpen} />) : empty("Sin enlaces escritos en esta nota.")}
      </Section>

      <Section title="Enlazan aquí" count={humanBacklinks.length} icon={<ArrowDownLeft className="w-3 h-3" aria-hidden="true" />}>
        {humanBacklinks.length ? humanBacklinks.map((c) => <LinkRow key={c.path} card={c} onOpen={onOpen} />) : empty("Ninguna nota enlaza aquí todavía.")}
        {indexBacklinks.length > 0 && (
          <p className="px-2 pt-1 text-[10.5px] text-slate-500 leading-snug">
            También aparece en{" "}
            {indexBacklinks.map((c, i) => (
              <React.Fragment key={c.path}>
                {i > 0 && ", "}
                <button type="button" onClick={() => c.path && onOpen(c.path)} className="text-violet-300/90 hover:text-violet-200 underline-offset-2 hover:underline">
                  {c.title.replace(/^Mapa de Contenidos · /, "índice ")}
                </button>
              </React.Fragment>
            ))}{" "}
            (índices de Ian).
          </p>
        )}
      </Section>

      <Section
        title="Sugeridas por Ian"
        count={relations.agent_links.length}
        icon={<Sparkles className="w-3 h-3 text-violet-300" aria-hidden="true" />}
        hint={
          relations.agent_links.length
            ? "Ian las añadió solo. Mantén las que tengan sentido; las que quites no volverán a aparecer."
            : undefined
        }
      >
        {relations.agent_links.length
          ? relations.agent_links.map((c) => (
              <div key={c.path} className="rounded-xl border border-dashed border-violet-400/30 bg-violet-500/[0.05] p-2.5 space-y-1.5">
                <button
                  type="button"
                  onClick={() => c.path && onOpen(c.path)}
                  className="text-left text-xs font-medium text-slate-100 hover:text-white flex items-center gap-2 w-full"
                >
                  <OriginDot origin={c.origin} path={c.path} />
                  <span className="truncate">{c.title}</span>
                </button>
                {c.reason && <p className="text-[11px] text-slate-400 leading-snug">{c.reason}</p>}
                {typeof c.score === "number" && (
                  <div className="flex items-center gap-2" title={`Similitud ${Math.round(c.score * 100)}%`}>
                    <div className="h-1 flex-1 rounded-full bg-white/[0.06] overflow-hidden">
                      <div className="h-full rounded-full bg-violet-300/70" style={{ width: `${Math.round(c.score * 100)}%` }} />
                    </div>
                    <span className="font-mono-tabular text-[10px] text-slate-500">{Math.round(c.score * 100)}%</span>
                  </div>
                )}
                <div className="flex gap-1.5 pt-0.5">
                  <button
                    type="button"
                    disabled={!!busy}
                    onClick={() => c.path && review(c.path, "accept")}
                    className="pressable flex-1 min-h-[30px] rounded-lg text-[11px] bg-emerald-500/15 border border-emerald-400/30 text-emerald-200 hover:bg-emerald-500/25 inline-flex items-center justify-center gap-1 disabled:opacity-50"
                    title="Convertirla en un enlace normal en ambas notas"
                  >
                    {busy === `${c.path}:accept` ? <Loader2 className="w-3 h-3 animate-spin" aria-hidden="true" /> : <Check className="w-3 h-3" aria-hidden="true" />}
                    Mantener
                  </button>
                  <button
                    type="button"
                    disabled={!!busy}
                    onClick={() => c.path && review(c.path, "reject")}
                    className="pressable flex-1 min-h-[30px] rounded-lg text-[11px] bg-rose-500/10 border border-rose-400/25 text-rose-200 hover:bg-rose-500/20 inline-flex items-center justify-center gap-1 disabled:opacity-50"
                    title="Quitarla y que Ian no la vuelva a sugerir"
                  >
                    {busy === `${c.path}:reject` ? <Loader2 className="w-3 h-3 animate-spin" aria-hidden="true" /> : <X className="w-3 h-3" aria-hidden="true" />}
                    Quitar
                  </button>
                </div>
              </div>
            ))
          : empty("Ninguna relación automática pendiente.")}
      </Section>

      {relations.suggestions.length > 0 && (
        <Section
          title="Quizá relacionadas"
          count={relations.suggestions.length}
          icon={<Link2 className="w-3 h-3" aria-hidden="true" />}
          hint="Notas con contenido parecido. Enlázalas tú si tiene sentido."
        >
          {relations.suggestions.map((c) => (
            <div key={c.path} className="flex items-center gap-1 rounded-lg hover:bg-white/[0.03]">
              <div className="flex-1 min-w-0">
                <LinkRow card={c} onOpen={onOpen} />
              </div>
              {typeof c.score === "number" && <span className="font-mono-tabular text-[10px] text-slate-500">{Math.round(c.score * 100)}%</span>}
              <button
                type="button"
                disabled={!!busy}
                onClick={() => c.path && review(c.path, "link")}
                aria-label={`Enlazar con ${c.title}`}
                title="Enlazar"
                className="pressable w-7 h-7 rounded-lg text-slate-400 hover:text-amber-200 hover:bg-amber-500/10 flex items-center justify-center disabled:opacity-50"
              >
                {busy === `${c.path}:link` ? <Loader2 className="w-3 h-3 animate-spin" aria-hidden="true" /> : <Plus className="w-3.5 h-3.5" aria-hidden="true" />}
              </button>
            </div>
          ))}
        </Section>
      )}

      {relations.unlinked_mentions.length > 0 && (
        <Section
          title="Te mencionan sin enlace"
          count={relations.unlinked_mentions.length}
          icon={<Link2 className="w-3 h-3 opacity-60" aria-hidden="true" />}
        >
          {relations.unlinked_mentions.map((c) => (
            <LinkRow key={c.path} card={c} onOpen={onOpen} />
          ))}
        </Section>
      )}

      {history && history.length > 0 && (
        <Section title="Historial" icon={<GitCommitHorizontal className="w-3 h-3" aria-hidden="true" />}>
          <ol className="relative ml-1.5 border-l border-white/10 space-y-2.5 pl-3">
            {history.slice(0, 8).map((h) => {
              const meta = ORIGIN_META[h.origin] || ORIGIN_META.personal;
              const who = h.origin === "personal" ? "Tú" : agentName(h.agent) || (h.origin === "agente" ? "Ian" : "Agente");
              return (
                <li key={h.sha} className="relative">
                  <span className={`absolute -left-[17px] top-1 w-2 h-2 rounded-full ${meta.dot}`} aria-hidden="true" />
                  <p className="text-[11px] text-slate-200 leading-snug">
                    <span className="font-medium">{who}</span> <span className="text-slate-500">· {relativeDay(h.date)}</span>
                  </p>
                  <p className="text-[10.5px] text-slate-500 truncate" title={h.subject}>
                    {h.subject.replace(/^[a-záéíóú ()]+:\s*/i, "")}
                  </p>
                </li>
              );
            })}
          </ol>
        </Section>
      )}
    </div>
  );
};
