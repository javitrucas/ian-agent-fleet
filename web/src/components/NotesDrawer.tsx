import React, { useCallback, useEffect, useMemo, useState } from "react";
import { BookOpen, FileText, GitFork, Info, Network, RefreshCw, Search, Sparkles, X } from "lucide-react";
import { MarkdownContent, WikiLinkContext } from "./MarkdownContent";
import type {
  NoteDetailResponse,
  NoteHistoryEntry,
  NoteMetaItem,
  NoteOrigin,
  NoteRelationsResponse,
  NotesGraphResponse,
  NotesListResponse,
} from "../types";
import { NotesGraphView } from "./NotesGraphView";
import { NoteContextPanel, type LinkReviewAction } from "./NoteContextPanel";
import { DrawerShell } from "./uiMotion";
import {
  AGENT_ZONE,
  ORIGIN_META,
  agentName,
  folderColor,
  folderLabel,
  noteTitle,
  originOf,
  relativeDay,
  splitManagedBlocks,
  topFolder,
} from "../utils/notes";

interface NotesDrawerProps {
  open: boolean;
  loading: boolean;
  notesList: NotesListResponse | null;
  notesGraph: NotesGraphResponse | null;
  selectedNote: NoteDetailResponse | null;
  activeFolder: string;
  onSelectFolder: (folder: string) => void;
  onSelectNote: (path: string) => void;
  onRefresh: () => void;
  onClose: () => void;
}

type OriginFilter = "all" | NoteOrigin;
type MobilePane = "list" | "note" | "graph";

function stripDuplicateLeadingHeading(content: string, title: string): string {
  const lines = content.split(/\r?\n/);
  const norm = (s: string) => s.replace(/^#+\s*/, "").replace(/[_-]+/g, " ").replace(/\s+/g, " ").trim().toLowerCase();
  const target = norm(title);
  let i = 0;
  while (i < lines.length && lines[i].trim() === "") i++;
  if (i < lines.length && norm(lines[i]) === target) {
    i++;
    while (i < lines.length && lines[i].trim() === "") i++;
    return lines.slice(i).join("\n").trimStart();
  }
  return content;
}

const ORIGIN_TABS: Array<{ id: OriginFilter; label: string }> = [
  { id: "all", label: "Todas" },
  { id: "personal", label: "Tuyas" },
  { id: "pedido", label: "Pedidas" },
  { id: "agente", label: "De Ian" },
];

export const NotesDrawer: React.FC<NotesDrawerProps> = ({
  open,
  loading,
  notesList,
  notesGraph,
  selectedNote,
  activeFolder,
  onSelectFolder,
  onSelectNote,
  onRefresh,
  onClose,
}) => {
  const [search, setSearch] = useState("");
  const [originFilter, setOriginFilter] = useState<OriginFilter>("all");
  const [folderFilter, setFolderFilter] = useState("");
  const [centerView, setCenterView] = useState<"read" | "graph">("read");
  const [mobilePane, setMobilePane] = useState<MobilePane>("list");
  const [relations, setRelations] = useState<NoteRelationsResponse | null>(null);
  const [history, setHistory] = useState<NoteHistoryEntry[] | null>(null);
  const [panelLoading, setPanelLoading] = useState(false);
  const [toast, setToast] = useState<string | null>(null);

  // The redesigned browser filters folders client-side over the whole vault.
  useEffect(() => {
    if (open && activeFolder) onSelectFolder("");
  }, [open, activeFolder, onSelectFolder]);

  const selectedPath = selectedNote?.path || null;

  const loadPanel = useCallback(async (path: string, signal?: AbortSignal) => {
    setPanelLoading(true);
    try {
      const [rRes, hRes] = await Promise.all([
        fetch(`/api/notes/relations?path=${encodeURIComponent(path)}`, { signal }),
        fetch(`/api/notes/history?path=${encodeURIComponent(path)}`, { signal }),
      ]);
      setRelations(rRes.ok ? await rRes.json() : null);
      setHistory(hRes.ok ? ((await hRes.json()).history as NoteHistoryEntry[]) : null);
    } catch (err) {
      if ((err as Error).name !== "AbortError") setRelations(null);
    } finally {
      setPanelLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!open || !selectedPath) {
      setRelations(null);
      setHistory(null);
      return undefined;
    }
    const ctrl = new AbortController();
    loadPanel(selectedPath, ctrl.signal);
    return () => ctrl.abort();
  }, [open, selectedPath, loadPanel]);

  useEffect(() => {
    if (!toast) return undefined;
    const t = window.setTimeout(() => setToast(null), 3200);
    return () => window.clearTimeout(t);
  }, [toast]);

  const allNotes: NoteMetaItem[] = notesList?.notes || [];
  const counts = useMemo(() => {
    const c: Record<NoteOrigin, number> = { personal: 0, pedido: 0, agente: 0 };
    allNotes.forEach((n) => {
      c[originOf(n.origin, n.path)] += 1;
    });
    return c;
  }, [allNotes]);

  const folderCounts = useMemo(() => {
    const m = new Map<string, number>();
    allNotes
      .filter((n) => originFilter === "all" || originOf(n.origin, n.path) === originFilter)
      .forEach((n) => {
        const f = topFolder(n.path);
        m.set(f, (m.get(f) || 0) + 1);
      });
    return Array.from(m.entries()).sort((a, b) => {
      const za = a[0].startsWith(AGENT_ZONE) ? 1 : 0;
      const zb = b[0].startsWith(AGENT_ZONE) ? 1 : 0;
      return za - zb || a[0].localeCompare(b[0]);
    });
  }, [allNotes, originFilter]);

  const filteredNotes = useMemo(() => {
    const q = search.trim().toLowerCase();
    return allNotes
      .filter((n) => originFilter === "all" || originOf(n.origin, n.path) === originFilter)
      .filter((n) => !folderFilter || topFolder(n.path) === folderFilter)
      .filter(
        (n) =>
          !q ||
          noteTitle(n.path, n.title).toLowerCase().includes(q) ||
          n.summary.toLowerCase().includes(q) ||
          n.tags.some((t) => t.toLowerCase().includes(q)),
      )
      .sort((a, b) => (b.updated || "").localeCompare(a.updated || ""));
  }, [allNotes, originFilter, folderFilter, search]);

  // Wikilink resolution like Obsidian: by file stem or title, case/space-insensitive.
  const linkIndex = useMemo(() => {
    const m = new Map<string, string>();
    const key = (s: string) => s.toLowerCase().replace(/[_-]+/g, " ").replace(/\s+/g, " ").trim();
    (notesGraph?.nodes || []).forEach((n) => {
      const stem = (n.id.split("/").pop() || "").replace(/\.md$/, "");
      [stem, n.title, n.id.replace(/\.md$/, "")].forEach((k) => {
        if (k && !m.has(key(k))) m.set(key(k), n.id);
      });
    });
    return (target: string) => m.get(key(target.replace(/\.md$/, "")));
  }, [notesGraph]);

  const openNote = useCallback(
    (path: string) => {
      onSelectNote(path);
      setMobilePane("note");
    },
    [onSelectNote],
  );

  const openWikiLink = useCallback(
    (target: string) => {
      const path = linkIndex(target);
      if (path) openNote(path);
      else setToast(`«${target}» todavía no existe como nota.`);
    },
    [linkIndex, openNote],
  );

  const handleReview = useCallback(
    async (target: string, action: LinkReviewAction) => {
      if (!selectedPath) return;
      const res = await fetch("/api/notes/links/review", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ source: selectedPath, target, action }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        setToast(String(err.detail || "No se pudo actualizar la relación."));
        return;
      }
      setToast(
        action === "reject"
          ? "Relación quitada. Ian no volverá a sugerirla."
          : action === "accept"
            ? "Relación guardada como enlace normal en las dos notas."
            : "Notas enlazadas.",
      );
      onSelectNote(selectedPath);
      onRefresh();
      await loadPanel(selectedPath);
    },
    [selectedPath, onSelectNote, onRefresh, loadPanel],
  );

  const showGraph = () => {
    setCenterView("graph");
    setMobilePane("graph");
  };

  const fm = selectedNote?.frontmatter || {};
  const selectedOrigin = selectedNote ? originOf(selectedNote.origin, selectedNote.path) : "personal";
  const selectedTitle = selectedNote ? noteTitle(selectedNote.path, String(fm.title || "")) : "";
  const { human, blocks } = useMemo(() => splitManagedBlocks(selectedNote?.content || ""), [selectedNote?.content]);
  const wordCount = human.trim() ? human.trim().split(/\s+/).length : 0;
  const author = String(selectedNote?.author || fm.autor || "");
  const editedBy = String(fm.editado_por || "");
  const confidence = typeof fm.confianza === "number" ? (fm.confianza as number) : null;
  const sources = Array.isArray(fm.fuentes) ? (fm.fuentes as string[]) : [];
  const tags = Array.isArray(fm.tags) ? (fm.tags as string[]) : [];

  const originLine = (() => {
    if (!selectedNote) return "";
    if (selectedOrigin === "personal") return editedBy ? `Escrita por ti · ${agentName(editedBy)} añadió contenido a petición tuya` : "Escrita por ti";
    if (selectedOrigin === "pedido") return `Escrita por ${agentName(author) || "un agente"} porque se lo pediste`;
    return `Generada automáticamente por ${agentName(author) || "Ian"}${confidence !== null ? ` · confianza ${Math.round(confidence * 100)}%` : ""}`;
  })();

  const listPane = (
    <div className="flex flex-col min-h-0 h-full">
      <div className="p-3 space-y-2.5 border-b border-white/8">
        <div className="relative">
          <Search className="w-3.5 h-3.5 text-slate-500 absolute left-3 top-1/2 -translate-y-1/2" aria-hidden="true" />
          <input
            type="search"
            aria-label="Buscar notas"
            autoComplete="off"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Buscar título, tema o #etiqueta…"
            className="w-full bg-white/[0.03] border border-white/10 rounded-xl pl-8 pr-3 py-2 text-xs text-slate-200 placeholder-slate-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/70"
          />
        </div>
        <div className="grid grid-cols-4 gap-0.5 glass-pill rounded-xl p-0.5 text-[11px]" role="group" aria-label="Filtrar por autoría">
          {ORIGIN_TABS.map((t) => {
            const n = t.id === "all" ? allNotes.length : counts[t.id];
            return (
              <button
                key={t.id}
                type="button"
                aria-pressed={originFilter === t.id}
                onClick={() => {
                  setOriginFilter(t.id);
                  setFolderFilter("");
                }}
                className={`pressable min-h-[32px] rounded-lg flex flex-col items-center justify-center leading-tight ${
                  originFilter === t.id ? "bg-amber-500/20 text-white font-medium" : "text-slate-400 hover:text-white"
                }`}
                title={t.id === "all" ? "Todas las notas" : ORIGIN_META[t.id].description}
              >
                <span>{t.label}</span>
                <span className="font-mono-tabular text-[9.5px] text-slate-500">{n}</span>
              </button>
            );
          })}
        </div>
        <div className="flex flex-wrap gap-1" role="group" aria-label="Carpetas">
          <button
            type="button"
            aria-pressed={!folderFilter}
            onClick={() => setFolderFilter("")}
            className={`pressable min-h-[28px] px-2.5 rounded-full text-[11px] border ${
              !folderFilter ? "bg-white/10 border-white/20 text-white" : "border-white/10 text-slate-400 hover:text-slate-200"
            }`}
          >
            Todas las carpetas
          </button>
          {folderCounts.map(([f, n]) => (
            <button
              key={f}
              type="button"
              aria-pressed={folderFilter === f}
              onClick={() => setFolderFilter(folderFilter === f ? "" : f)}
              className={`pressable min-h-[28px] px-2.5 rounded-full text-[11px] border inline-flex items-center gap-1.5 ${
                folderFilter === f ? "bg-white/10 border-white/20 text-white" : "border-white/10 text-slate-400 hover:text-slate-200"
              }`}
            >
              <span className="w-1.5 h-1.5 rounded-full" style={{ background: folderColor(f) }} aria-hidden="true" />
              {folderLabel(f)}
              <span className="font-mono-tabular text-[9.5px] text-slate-500">{n}</span>
            </button>
          ))}
        </div>
      </div>
      <div className="flex-1 min-h-0 overflow-y-auto p-2 space-y-0.5">
        {filteredNotes.length === 0 ? (
          <p className="text-xs text-slate-400 p-4 text-center">{loading ? "Cargando…" : "No hay notas con estos filtros."}</p>
        ) : (
          filteredNotes.map((note) => {
            const isSelected = selectedPath === note.path;
            const origin = originOf(note.origin, note.path);
            return (
              <button
                key={note.path}
                type="button"
                onClick={() => openNote(note.path)}
                aria-current={isSelected ? "true" : undefined}
                className={`pressable w-full text-left rounded-xl px-3 py-2.5 border focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/70 ${
                  isSelected ? "bg-amber-500/[0.12] border-amber-400/35" : "border-transparent hover:bg-white/[0.04]"
                }`}
              >
                <div className="flex items-center gap-2 min-w-0">
                  <span className={`w-1.5 h-1.5 rounded-full shrink-0 ${ORIGIN_META[origin].dot}`} title={ORIGIN_META[origin].label} aria-hidden="true" />
                  <span className={`text-[13px] truncate ${isSelected ? "text-white font-medium" : "text-slate-200"}`}>
                    {noteTitle(note.path, note.title)}
                  </span>
                  <span className="ml-auto text-[10px] text-slate-500 shrink-0">{relativeDay(note.updated)}</span>
                </div>
                <div className="flex items-center gap-1.5 mt-1 pl-3.5 min-w-0">
                  <span className="text-[10.5px] text-slate-500 shrink-0">{folderLabel(topFolder(note.path))}</span>
                  {note.summary && <span className="text-[10.5px] text-slate-500 truncate">· {note.summary}</span>}
                </div>
              </button>
            );
          })
        )}
      </div>
    </div>
  );

  const readerPane = !selectedNote ? (
    <div className="h-full flex flex-col items-center justify-center gap-2 text-center p-8">
      <FileText className="w-8 h-8 text-amber-300/45" aria-hidden="true" />
      <p className="text-sm text-slate-300 font-medium">Elige una nota</p>
      <p className="text-xs text-slate-400 max-w-xs">Ábrela desde la lista o desde el grafo para leerla y ver con qué está conectada.</p>
    </div>
  ) : (
    <article className="px-5 sm:px-8 py-6 mx-auto max-w-[70ch] space-y-5">
      <header className="space-y-2.5">
        <p className="text-[11px] text-slate-500 flex items-center gap-1.5">
          <span className="w-2 h-2 rounded-full" style={{ background: folderColor(topFolder(selectedNote.path)) }} aria-hidden="true" />
          {folderLabel(topFolder(selectedNote.path))}
          <span className="text-slate-600">/</span>
          <span className="font-mono-tabular truncate">{selectedNote.path.split("/").pop()}</span>
        </p>
        <h3 className="font-display text-[26px] font-semibold text-white tracking-tight leading-tight">{selectedTitle}</h3>
        <div className="flex flex-wrap items-center gap-2">
          <span
            className={`inline-flex items-center gap-1.5 text-[11px] px-2 py-0.5 rounded-full border ${ORIGIN_META[selectedOrigin].chip}`}
            title={ORIGIN_META[selectedOrigin].description}
          >
            {selectedOrigin === "agente" ? <Sparkles className="w-3 h-3" aria-hidden="true" /> : <span className={`w-1.5 h-1.5 rounded-full ${ORIGIN_META[selectedOrigin].dot}`} aria-hidden="true" />}
            {originLine}
          </span>
          <span className="text-[11px] text-slate-500">
            {[
              fm.created ? `Creada ${relativeDay(String(fm.created))}` : "",
              fm.updated || history?.[0]?.date ? `editada ${relativeDay(String(fm.updated || history?.[0]?.date || ""))}` : "",
              `${wordCount} palabras`,
            ]
              .filter(Boolean)
              .join(" · ")}
          </span>
        </div>
        {tags.length > 0 && (
          <div className="flex flex-wrap gap-1.5">
            {tags.map((t) => (
              <button
                key={t}
                type="button"
                onClick={() => {
                  setSearch(t);
                  setMobilePane("list");
                }}
                className="text-[11px] px-2 py-0.5 rounded-full bg-white/[0.04] border border-white/10 text-slate-300 hover:text-amber-200 hover:border-amber-400/30"
                title={`Ver notas con #${t}`}
              >
                #{t}
              </button>
            ))}
          </div>
        )}
      </header>

      <WikiLinkContext.Provider value={openWikiLink}>
        <MarkdownContent content={stripDuplicateLeadingHeading(human, selectedTitle)} className="text-[14.5px] leading-7 text-slate-200" />
        {blocks.registro && (
          <aside className="rounded-xl border border-dashed border-violet-400/35 bg-violet-500/[0.05] px-4 py-3" aria-label="Notas automáticas de Ian">
            <p className="text-[11px] font-semibold text-violet-200 flex items-center gap-1.5 mb-1.5">
              <Sparkles className="w-3 h-3" aria-hidden="true" /> Añadido automáticamente por Ian
            </p>
            <MarkdownContent content={blocks.registro} className="text-xs text-slate-300" />
          </aside>
        )}
      </WikiLinkContext.Provider>

      {selectedOrigin === "agente" && (sources.length > 0 || selectedNote.path.startsWith(`${AGENT_ZONE}/`)) && (
        <p className="text-[11px] text-slate-500 flex items-start gap-1.5 border-t border-white/8 pt-3">
          <Info className="w-3.5 h-3.5 mt-px shrink-0" aria-hidden="true" />
          <span>
            Nota de la zona de Ian: se regenera sola y no es texto tuyo.
            {sources.length > 0 && <> Fuentes: {sources.join(", ")}.</>}
          </span>
        </p>
      )}
    </article>
  );

  const contextPane = (
    <NoteContextPanel
      relations={relations}
      history={history}
      loading={panelLoading}
      onOpen={openNote}
      onReview={handleReview}
      onShowGraph={showGraph}
    />
  );

  const graphPane = <NotesGraphView graph={notesGraph} selectedNotePath={selectedPath} onSelectNote={openNote} />;

  return (
    <DrawerShell open={open} onClose={onClose} labelledBy="notes-drawer-title" maxWidthClass="max-w-[1480px] bg-[var(--surface-select)]!">
      <div className="flex items-center justify-between gap-2 px-4 sm:px-5 py-3.5 border-b border-white/10">
        <div className="flex items-center gap-3 min-w-0">
          <div className="w-8 h-8 rounded-xl bg-amber-500/15 border border-amber-400/25 flex items-center justify-center text-amber-300 shrink-0">
            <BookOpen className="w-4 h-4" aria-hidden="true" />
          </div>
          <div className="min-w-0">
            <h2 id="notes-drawer-title" className="font-display text-base sm:text-lg font-semibold tracking-tight text-white truncate">
              Notas
            </h2>
            <p className="text-[11px] text-slate-400 truncate flex items-center gap-2">
              {(["personal", "pedido", "agente"] as const).map((o) => (
                <span key={o} className="inline-flex items-center gap-1" title={ORIGIN_META[o].description}>
                  <span className={`w-1.5 h-1.5 rounded-full ${ORIGIN_META[o].dot}`} aria-hidden="true" />
                  {counts[o]} {o === "personal" ? "tuyas" : o === "pedido" ? "pedidas" : "de Ian"}
                </span>
              ))}
            </p>
          </div>
        </div>
        <div className="flex items-center gap-1.5 shrink-0">
          <div className="hidden lg:flex glass-pill rounded-xl p-0.5 text-xs" role="group" aria-label="Vista central">
            {(
              [
                { id: "read", label: "Leer", icon: FileText },
                { id: "graph", label: "Grafo", icon: GitFork },
              ] as const
            ).map(({ id, label, icon: Icon }) => (
              <button
                key={id}
                type="button"
                aria-pressed={centerView === id}
                onClick={() => setCenterView(id)}
                className={`pressable min-h-[34px] px-3 rounded-lg flex items-center gap-1.5 ${
                  centerView === id ? "bg-amber-500/25 text-white font-medium" : "text-slate-400 hover:text-white"
                }`}
              >
                <Icon className="w-3.5 h-3.5" aria-hidden="true" /> {label}
              </button>
            ))}
          </div>
          <button
            type="button"
            onClick={onRefresh}
            aria-label="Actualizar notas"
            title="Actualizar"
            className="pressable min-w-[38px] min-h-[38px] flex items-center justify-center rounded-lg text-slate-400 hover:text-white hover:bg-white/5"
          >
            <RefreshCw className={`w-4 h-4 ${loading ? "animate-spin" : ""}`} aria-hidden="true" />
          </button>
          <button
            type="button"
            onClick={onClose}
            aria-label="Cerrar notas"
            title="Cerrar (Esc)"
            className="pressable min-w-[38px] min-h-[38px] flex items-center justify-center rounded-lg text-slate-400 hover:text-white hover:bg-white/5"
          >
            <X className="w-4 h-4" aria-hidden="true" />
          </button>
        </div>
      </div>

      {/* Mobile / tablet tabs */}
      <div className="lg:hidden grid grid-cols-3 gap-0.5 m-2 glass-pill rounded-xl p-0.5 text-xs" role="tablist" aria-label="Secciones de notas">
        {(
          [
            { id: "list", label: "Lista", icon: BookOpen },
            { id: "note", label: "Nota", icon: FileText },
            { id: "graph", label: "Grafo", icon: Network },
          ] as const
        ).map(({ id, label, icon: Icon }) => (
          <button
            key={id}
            type="button"
            role="tab"
            aria-selected={mobilePane === id}
            onClick={() => setMobilePane(id)}
            className={`pressable min-h-[36px] rounded-lg flex items-center justify-center gap-1.5 ${
              mobilePane === id ? "bg-amber-500/25 text-white font-medium" : "text-slate-400"
            }`}
          >
            <Icon className="w-3.5 h-3.5" aria-hidden="true" /> {label}
          </button>
        ))}
      </div>

      <div className="flex-1 min-h-0 lg:grid lg:grid-cols-[300px_minmax(0,1fr)_310px]">
        <aside className={`${mobilePane === "list" ? "flex" : "hidden"} lg:flex flex-col min-h-0 h-full lg:border-r border-white/8`} aria-label="Lista de notas">
          {listPane}
        </aside>

        <main className={`${mobilePane === "list" ? "hidden" : "flex"} lg:flex flex-col min-h-0 h-full`}>
          <div className={`${centerView === "graph" ? "lg:flex" : "lg:hidden"} ${mobilePane === "graph" ? "flex" : "hidden"} flex-1 min-h-0 flex-col`}>
            {graphPane}
          </div>
          <div className={`${centerView === "read" ? "lg:block" : "lg:hidden"} ${mobilePane === "note" ? "block" : "hidden"} flex-1 min-h-0 overflow-y-auto`}>
            {readerPane}
            <div className="lg:hidden border-t border-white/8">{contextPane}</div>
          </div>
        </main>

        <aside className="hidden lg:block min-h-0 h-full overflow-y-auto border-l border-white/8 bg-white/[0.01]" aria-label="Conexiones de la nota">
          {selectedNote && centerView === "graph" && (
            <div className="px-4 pt-4">
              <button
                type="button"
                onClick={() => setCenterView("read")}
                className="w-full text-left rounded-xl border border-white/10 bg-white/[0.03] hover:bg-white/[0.06] p-3"
              >
                <p className="text-[10.5px] text-slate-500">{folderLabel(topFolder(selectedNote.path))}</p>
                <p className="text-sm font-semibold text-white leading-snug">{selectedTitle}</p>
                {fm.summary ? <p className="text-[11px] text-slate-400 mt-1 line-clamp-3">{String(fm.summary)}</p> : null}
                <p className="text-[10.5px] text-amber-300/80 mt-1.5">Leer la nota →</p>
              </button>
            </div>
          )}
          {contextPane}
        </aside>
      </div>

      {toast && (
        <div role="status" className="absolute bottom-4 left-1/2 -translate-x-1/2 z-50 rounded-full border border-white/10 bg-slate-950/95 px-4 py-2 text-xs text-slate-100 shadow-xl">
          {toast}
        </div>
      )}
    </DrawerShell>
  );
};
