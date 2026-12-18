import React, { useEffect, useMemo, useState } from "react";
import { AlertTriangle, ArrowDownLeft, ArrowUpRight, Check, GitCommitHorizontal, Link2, ListTree, Loader2, Minus, Network, Plus, RotateCcw, Shield, Sparkles, X } from "lucide-react";
import type { NoteGraphEdge, NoteGraphNode, NoteHistoryEntry, NoteRelationCard, NoteRelationsResponse } from "../../types";
import { agentName, isAgentPath } from "../../utils/notes";
import { fmtRelative } from "../../utils/format";
import { Button, IconButton, Segmented, SectionLabel } from "../ui/kit";
import { NotesGraph } from "./NotesGraph";

export type LinkReviewAction = "accept" | "reject" | "link";

/** Resultado de restaurar una versión: mensaje claro para mostrar bajo el historial. */
export interface RestoreOutcome {
  ok: boolean;
  message: string;
}
type Tab = "conexiones" | "grafo" | "indice";

interface Props {
  path: string;
  text: string;
  relations: NoteRelationsResponse | null;
  history: NoteHistoryEntry[] | null;
  loading: boolean;
  nodes: NoteGraphNode[];
  edges: NoteGraphEdge[];
  showIan: boolean;
  onOpen: (path: string) => void;
  onReview: (target: string, action: LinkReviewAction) => Promise<void>;
  onJumpToLine: (line: number) => void;
  /** Restaurar una versión del historial. `blockedReason` desactiva la acción con una explicación (p. ej. `_ian/Skills/`). */
  onRestore?: (sha: string) => Promise<RestoreOutcome>;
  restoreBlockedReason?: string | null;
  /** La nota vive en la zona automática de Ian (se avisa al restaurar). */
  inIanZone?: boolean;
}

const Dot: React.FC<{ path?: string | null }> = ({ path }) => (
  <span className={`w-1.5 h-1.5 rounded-full shrink-0 ${path && isAgentPath(path) ? "bg-ian" : "bg-accent"}`} aria-hidden="true" />
);

const Row: React.FC<{ card: NoteRelationCard; onOpen: (p: string) => void; right?: React.ReactNode }> = ({ card, onOpen, right }) => (
  <div className="group flex items-center gap-1 rounded-lg hover:bg-fg/[0.05]">
    {card.path ? (
      <button
        type="button"
        onClick={() => onOpen(card.path!)}
        title={card.summary || card.title}
        className="flex-1 min-w-0 text-left px-2 py-1.5 flex items-center gap-2 text-[13px] text-fg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70 rounded-lg"
      >
        <Dot path={card.path} />
        <span className="truncate">{card.title}</span>
      </button>
    ) : (
      <p className="flex-1 min-w-0 px-2 py-1.5 flex items-center gap-2 text-[13px] text-fg-3 italic" title="Enlace a una nota que todavía no existe">
        <span className="w-1.5 h-1.5 rounded-full border border-fg-3 shrink-0" aria-hidden="true" />
        <span className="truncate">{card.title}</span>
      </p>
    )}
    {right}
  </div>
);

function outline(text: string): Array<{ level: number; title: string; line: number }> {
  const out: Array<{ level: number; title: string; line: number }> = [];
  let inFence = false;
  let inFm = text.startsWith("---\n");
  text.split("\n").forEach((ln, i) => {
    if (inFm) { if (i > 0 && /^(---|\.\.\.)\s*$/.test(ln)) inFm = false; return; }
    if (/^```/.test(ln)) inFence = !inFence;
    if (inFence) return;
    const m = /^(#{1,6})\s+(.+?)\s*#*\s*$/.exec(ln);
    if (m) out.push({ level: m[1].length, title: m[2].replace(/[*_`]/g, ""), line: i + 1 });
  });
  return out;
}

/** Turns a vault commit subject ("actualizar Recetas/X.md", "attach foo.jpg") into plain Spanish. */
function describeCommit(subject: string, path: string): string {
  const s = subject.replace(/^[a-záéíóú ()]+:\s*/i, "").trim();
  const restored = /^restaurar\s+.+\s+a\s+([0-9a-f]{7,40})$/i.exec(s);
  if (restored) return `Restauró la versión ${restored[1].slice(0, 7)}`;
  const m = /^(\S+)\s+(.*)$/.exec(s);
  if (!m) return s;
  const verbs: Record<string, string> = {
    crear: "Creó la nota", create: "Creó la nota", actualizar: "Editó la nota", update: "Editó la nota",
    attach: "Adjuntó", adjuntar: "Adjuntó", borrar: "Borró", delete: "Borró", mover: "Movió", move: "Movió",
    editar: "Editó la nota", guardar: "Guardó la nota",
  };
  const verb = verbs[m[1].toLowerCase()];
  if (!verb) return s;
  const rest = m[2].trim();
  if (rest === path || rest.endsWith(".md")) return verb;
  return `${verb} ${rest}`;
}

export const NoteSidePanel: React.FC<Props> = ({ path, text, relations, history, loading, nodes, edges, showIan, onOpen, onReview, onJumpToLine, onRestore, restoreBlockedReason, inIanZone }) => {
  const [tab, setTab] = useState<Tab>("conexiones");
  const [depth, setDepth] = useState(1);
  const [busy, setBusy] = useState<string | null>(null);
  const [confirmSha, setConfirmSha] = useState<string | null>(null);
  const [restoring, setRestoring] = useState(false);
  const [restoreMsg, setRestoreMsg] = useState<RestoreOutcome | null>(null);
  const toc = useMemo(() => outline(text), [text]);

  const review = async (target: string, action: LinkReviewAction) => {
    setBusy(`${target}:${action}`);
    try { await onReview(target, action); } finally { setBusy(null); }
  };

  // Al cambiar de nota se descarta cualquier confirmación o mensaje de la anterior.
  useEffect(() => { setConfirmSha(null); setRestoreMsg(null); }, [path]);

  const restore = async (sha: string) => {
    if (!onRestore) return;
    setRestoring(true);
    try {
      const out = await onRestore(sha);
      setRestoreMsg(out);
      if (out.ok) setConfirmSha(null);
    } finally {
      setRestoring(false);
    }
  };

  const backlinks = relations?.backlinks.filter((c) => !c.path || !isAgentPath(c.path)) || [];
  const fromIan = relations?.backlinks.filter((c) => c.path && isAgentPath(c.path)) || [];
  const linked = (relations?.outgoing.length || 0) + backlinks.length;

  return (
    <div className="notes-panel h-full flex flex-col min-h-0">
      <div className="px-4 pt-3 pb-2 shrink-0">
        <Segmented<Tab>
          label="Panel de la nota"
          size="sm"
          value={tab}
          onChange={setTab}
          options={[
            { id: "conexiones", label: "Conexiones", icon: Link2 },
            { id: "grafo", label: "Grafo", icon: Network },
            { id: "indice", label: "Índice", icon: ListTree },
          ]}
        />
      </div>

      {tab === "grafo" && (
        <div className="flex-1 min-h-0 flex flex-col">
          <div className="px-4 pb-2 flex items-center justify-between text-xs text-fg-2">
            <span>Notas a {depth === 1 ? "un salto" : `${depth} saltos`}</span>
            <span className="flex items-center gap-1">
              <IconButton size="sm" label="Menos profundidad" disabled={depth <= 1} onClick={() => setDepth((d) => Math.max(1, d - 1))}>
                <Minus className="w-3.5 h-3.5" aria-hidden="true" />
              </IconButton>
              <IconButton size="sm" label="Más profundidad" disabled={depth >= 3} onClick={() => setDepth((d) => Math.min(3, d + 1))}>
                <Plus className="w-3.5 h-3.5" aria-hidden="true" />
              </IconButton>
            </span>
          </div>
          <NotesGraph nodes={nodes} edges={edges} focus={path} depth={depth} showIan={showIan} onOpen={onOpen} compact className="notes-panel__graph flex-1 min-h-[260px] mx-3 mb-3 rounded-2xl border border-line bg-well" />
        </div>
      )}

      {tab === "indice" && (
        <nav aria-label="Índice de la nota" className="flex-1 min-h-0 overflow-y-auto px-3 pb-4">
          {toc.length ? (
            toc.map((h, i) => (
              <button
                key={`${h.line}-${i}`}
                type="button"
                onClick={() => onJumpToLine(h.line)}
                className="w-full text-left rounded-lg py-1.5 pr-2 text-[13px] text-fg-2 hover:text-fg hover:bg-fg/[0.05] truncate"
                style={{ paddingLeft: `${8 + (h.level - 1) * 14}px` }}
              >
                {h.title}
              </button>
            ))
          ) : (
            <p className="px-2 py-6 text-center text-xs text-fg-3">Esta nota no tiene títulos. Usa # para crear secciones.</p>
          )}
        </nav>
      )}

      {tab === "conexiones" && (
        <div className="flex-1 min-h-0 overflow-y-auto px-3 pb-6 space-y-5">
          {!relations ? (
            <p className="px-2 py-6 text-xs text-fg-3 flex items-center gap-2">
              {loading && <Loader2 className="w-3.5 h-3.5 animate-spin" aria-hidden="true" />}
              {loading ? "Buscando conexiones…" : "Sin conexiones."}
            </p>
          ) : (
            <>
              <section className="space-y-1">
                <div className="px-2"><SectionLabel icon={ArrowUpRight} right={relations.outgoing.length || undefined}>Enlaza a</SectionLabel></div>
                {relations.outgoing.length ? relations.outgoing.map((c, i) => <Row key={`${c.path}-${i}`} card={c} onOpen={onOpen} />) : <p className="px-2 text-xs text-fg-3">Escribe [[ en la nota para enlazar otra.</p>}
              </section>

              <section className="space-y-1">
                <div className="px-2"><SectionLabel icon={ArrowDownLeft} right={backlinks.length || undefined}>Enlazan aquí</SectionLabel></div>
                {backlinks.length ? backlinks.map((c) => <Row key={c.path} card={c} onOpen={onOpen} />) : <p className="px-2 text-xs text-fg-3">Ninguna nota enlaza aquí todavía.</p>}
                {fromIan.length > 0 && (
                  <p className="px-2 pt-1 text-[11.5px] text-fg-3 leading-snug">
                    Ian la cita en{" "}
                    {fromIan.map((c, i) => (
                      <React.Fragment key={c.path}>
                        {i > 0 && ", "}
                        <button type="button" onClick={() => c.path && onOpen(c.path)} className="text-ink-indigo hover:underline underline-offset-2">
                          {c.title}
                        </button>
                      </React.Fragment>
                    ))}
                    .
                  </p>
                )}
              </section>

              {relations.agent_links.length > 0 && (
                <section className="space-y-2">
                  <div className="px-2"><SectionLabel icon={Sparkles} right={relations.agent_links.length}>Ian cree que se relaciona con</SectionLabel></div>
                  <p className="px-2 text-[11.5px] text-fg-3 leading-snug">No toca tu nota. Si te sirve, enlázala; si no, descártala y no volverá.</p>
                  {relations.agent_links.map((c) => (
                    <div key={c.path} className="notes-suggest rounded-xl border border-dashed border-ian/40 bg-ian/[0.06] p-2.5 space-y-2 mx-1">
                      <Row card={c} onOpen={onOpen} right={typeof c.score === "number" ? <span className="font-mono-tabular text-[10.5px] text-fg-3 pr-1">{Math.round(c.score * 100)}%</span> : null} />
                      {c.reason && <p className="px-2 text-xs text-fg-2 leading-snug">{c.reason}</p>}
                      <div className="flex gap-1.5">
                        <button type="button" disabled={!!busy} onClick={() => c.path && review(c.path, "accept")}
                          className="pressable flex-1 min-h-[32px] rounded-lg text-xs font-medium bg-accent/15 border border-accent/35 text-fg hover:bg-accent/25 inline-flex items-center justify-center gap-1 disabled:opacity-50">
                          {busy === `${c.path}:accept` ? <Loader2 className="w-3.5 h-3.5 animate-spin" aria-hidden="true" /> : <Check className="w-3.5 h-3.5" aria-hidden="true" />}
                          Enlazar
                        </button>
                        <button type="button" disabled={!!busy} onClick={() => c.path && review(c.path, "reject")}
                          className="pressable flex-1 min-h-[32px] rounded-lg text-xs font-medium border border-line text-fg-2 hover:text-fg hover:bg-fg/[0.06] inline-flex items-center justify-center gap-1 disabled:opacity-50">
                          {busy === `${c.path}:reject` ? <Loader2 className="w-3.5 h-3.5 animate-spin" aria-hidden="true" /> : <X className="w-3.5 h-3.5" aria-hidden="true" />}
                          Descartar
                        </button>
                      </div>
                    </div>
                  ))}
                </section>
              )}

              {(relations.unlinked_mentions.length > 0 || relations.suggestions.length > 0) && (
                <section className="space-y-1">
                  <div className="px-2"><SectionLabel icon={Link2}>Podrías enlazar</SectionLabel></div>
                  {[...relations.unlinked_mentions.map((c) => ({ c, why: "te menciona" })), ...relations.suggestions.map((c) => ({ c, why: "parecida" }))].map(({ c, why }) => (
                    <Row key={`${why}-${c.path}`} card={c} onOpen={onOpen}
                      right={
                        <span className="flex items-center gap-1 pr-1">
                          <span className="text-[10.5px] text-fg-3">{why}</span>
                          <IconButton size="sm" label={`Enlazar con ${c.title}`} disabled={!!busy} onClick={() => c.path && review(c.path, "link")}>
                            {busy === `${c.path}:link` ? <Loader2 className="w-3.5 h-3.5 animate-spin" aria-hidden="true" /> : <Plus className="w-3.5 h-3.5" aria-hidden="true" />}
                          </IconButton>
                        </span>
                      }
                    />
                  ))}
                </section>
              )}

              {linked === 0 && relations.agent_links.length === 0 && (
                <p className="px-2 text-xs text-fg-3 leading-relaxed">Nota suelta: todavía no está conectada con ninguna otra.</p>
              )}

              {history && history.length > 0 && (
                <section className="notes-history space-y-2">
                  <div className="px-2"><SectionLabel icon={GitCommitHorizontal}>Historial</SectionLabel></div>
                  {restoreBlockedReason && (
                    <p className="notes-history__note px-2 text-[11.5px] text-fg-3 leading-snug flex items-start gap-1.5">
                      <Shield className="w-3.5 h-3.5 mt-0.5 shrink-0 text-ink-indigo" aria-hidden="true" />{restoreBlockedReason}
                    </p>
                  )}
                  <ol className="ml-3.5 border-l border-line space-y-2.5 pl-3.5">
                    {history.slice(0, 8).map((h, i) => {
                      const who = h.origin === "personal" ? "Tú" : agentName(h.agent) || "Ian";
                      const confirming = confirmSha === h.sha;
                      return (
                        <li key={h.sha} className="relative notes-history__item" data-current={i === 0 ? "true" : undefined}>
                          <span className={`absolute -left-[19px] top-1.5 w-2 h-2 rounded-full ${who === "Tú" ? "bg-accent" : "bg-ian"}`} aria-hidden="true" />
                          <p className="text-xs text-fg leading-snug">
                            <span className="font-medium">{who}</span> <span className="text-fg-3">· {fmtRelative(h.date)}</span>
                            {i === 0 && <span className="notes-history__now">Versión actual</span>}
                          </p>
                          <p className="text-[11.5px] text-fg-3 truncate" title={h.subject}>
                            {describeCommit(h.subject, path)}
                          </p>
                          {onRestore && !restoreBlockedReason && i > 0 && !confirming && (
                            <button
                              type="button"
                              className="notes-restore pressable"
                              disabled={restoring}
                              onClick={() => { setRestoreMsg(null); setConfirmSha(h.sha); }}
                              aria-label={`Restaurar la versión de ${who} de ${fmtRelative(h.date)}`}
                            >
                              <RotateCcw className="w-3 h-3" aria-hidden="true" /> Restaurar esta versión
                            </button>
                          )}
                          {confirming && (
                            <div role="group" aria-label="Confirmar restauración" className="notes-restore__confirm">
                              <p>
                                ¿Volver a esta versión? Tu texto actual no se pierde: queda en el historial.
                                {inIanZone ? " Es una nota de la zona de Ian: puede que la vuelva a cambiar." : ""}
                              </p>
                              <div className="flex gap-1.5">
                                <Button size="sm" variant="primary" disabled={restoring} onClick={() => void restore(h.sha)}>
                                  {restoring ? <Loader2 className="w-3.5 h-3.5 animate-spin" aria-hidden="true" /> : <RotateCcw className="w-3.5 h-3.5" aria-hidden="true" />}
                                  Restaurar
                                </Button>
                                <Button size="sm" variant="ghost" disabled={restoring} onClick={() => setConfirmSha(null)}>Cancelar</Button>
                              </div>
                            </div>
                          )}
                        </li>
                      );
                    })}
                  </ol>
                  <div aria-live="polite" className="px-2">
                    {restoreMsg && (
                      <p className="notes-restore__msg" data-ok={restoreMsg.ok ? "true" : "false"} role={restoreMsg.ok ? "status" : "alert"}>
                        {restoreMsg.ok ? <Check className="w-3.5 h-3.5 shrink-0 mt-0.5" aria-hidden="true" /> : <AlertTriangle className="w-3.5 h-3.5 shrink-0 mt-0.5" aria-hidden="true" />}
                        <span>{restoreMsg.message}</span>
                      </p>
                    )}
                  </div>
                </section>
              )}
            </>
          )}
        </div>
      )}
    </div>
  );
};

export default NoteSidePanel;
