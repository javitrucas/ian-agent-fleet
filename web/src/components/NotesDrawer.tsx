import React, { useEffect, useMemo, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { ArrowLeft, BookOpen, FileText, GitFork, List, RefreshCw, Tag, X } from "lucide-react";
import type { NoteDetailResponse, NotesGraphResponse, NotesListResponse } from "../types";
import { NotesGraphView } from "./NotesGraphView";
import { DrawerShell } from "./uiMotion";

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

function stripDuplicateLeadingHeading(content: string, title: string): string {
  const lines = content.split(/\r?\n/);
  const norm = (s: string) => s.replace(/^#+\s*/, "").trim().toLowerCase();
  const target = norm(title);
  let i = 0;
  while (i < lines.length && lines[i].trim() === "") i++;
  if (i < lines.length && norm(lines[i]) === target) {
    i++;
    while (i < lines.length && lines[i].trim() === "") i++;
    if (i < lines.length && norm(lines[i]) === target) i++;
    return lines.slice(i).join("\n").trimStart();
  }
  return content;
}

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
  const [viewMode, setViewMode] = useState<"list" | "graph">("list");
  const [mobileReading, setMobileReading] = useState(false);

  useEffect(() => {
    if (!open) setMobileReading(false);
  }, [open]);

  const handleOpenNote = (path: string) => {
    onSelectNote(path);
    setMobileReading(true);
  };

  const folders = ["", ...(notesList?.folders || ["00_Inbox", "01_Proyectos", "02_Areas", "03_Diario"])];
  const filteredNotes = useMemo(() => {
    const q = search.trim().toLowerCase();
    const list = notesList?.notes || [];
    if (!q) return list;
    return list.filter(
      (n) =>
        n.path.toLowerCase().includes(q) ||
        n.summary.toLowerCase().includes(q) ||
        n.tags.some((t) => t.toLowerCase().includes(q)),
    );
  }, [notesList?.notes, search]);

  const selectedTitle = selectedNote?.path.split("/").pop()?.replace(/\.md$/, "").replace(/_/g, " ") || "";

  return (
    <DrawerShell
      open={open}
      onClose={onClose}
      labelledBy="notes-drawer-title"
      maxWidthClass={viewMode === "graph" ? "max-w-5xl" : "max-w-3xl"}
    >
      <div className="flex items-center justify-between gap-2 px-4 sm:px-6 py-4 sm:py-5 border-b border-white/10">
        <div className="flex items-center gap-2.5 sm:gap-3 min-w-0">
          {mobileReading && selectedNote ? (
            <button
              type="button"
              onClick={() => setMobileReading(false)}
              className="md:hidden pressable min-h-[40px] px-2.5 -ml-1 rounded-xl bg-white/5 border border-white/10 text-slate-200 flex items-center gap-1.5 text-xs shrink-0"
              aria-label="Volver al listado de notas"
            >
              <ArrowLeft className="w-4 h-4" aria-hidden="true" />
              <span>Notas</span>
            </button>
          ) : (
            <div className="w-8 h-8 rounded-xl bg-amber-500/15 border border-amber-400/25 flex items-center justify-center text-amber-300 shrink-0">
              <BookOpen className="w-4 h-4" aria-hidden="true" />
            </div>
          )}
          <div className="min-w-0">
            <h2 id="notes-drawer-title" className="font-display text-base sm:text-lg font-semibold tracking-tight text-white truncate">
              {mobileReading && selectedTitle ? selectedTitle : "Notas · Aitor"}
            </h2>
            <p className="text-[11px] sm:text-xs text-slate-400 truncate">
              {notesList?.count ?? 0} notas · respaldo automático Git
            </p>
          </div>
        </div>
        <div className="flex items-center gap-1.5 sm:gap-2 shrink-0">
          <div className="glass-pill rounded-xl p-0.5 flex text-xs" role="group" aria-label="Vista de notas">
            <button
              type="button"
              aria-pressed={viewMode === "list"}
              onClick={() => {
                setViewMode("list");
                setMobileReading(false);
              }}
              className={`pressable min-h-[36px] px-2.5 py-1 rounded-lg flex items-center gap-1.5 ${
                viewMode === "list" ? "bg-amber-500/25 text-white font-medium" : "text-slate-400 hover:text-white"
              }`}
            >
              <List className="w-3.5 h-3.5" aria-hidden="true" /> Lista
            </button>
            <button
              type="button"
              aria-pressed={viewMode === "graph"}
              onClick={() => {
                setViewMode("graph");
                setMobileReading(false);
              }}
              className={`pressable min-h-[36px] px-2.5 py-1 rounded-lg flex items-center gap-1.5 ${
                viewMode === "graph" ? "bg-amber-500/25 text-white font-medium" : "text-slate-400 hover:text-white"
              }`}
            >
              <GitFork className="w-3.5 h-3.5" aria-hidden="true" /> Grafo
            </button>
          </div>
          <button
            type="button"
            onClick={onRefresh}
            aria-label="Actualizar notas"
            className="pressable min-w-[40px] min-h-[40px] flex items-center justify-center rounded-lg text-slate-400 hover:text-white hover:bg-white/5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/70"
            title="Actualizar"
          >
            <RefreshCw className={`w-4 h-4 ${loading ? "animate-spin" : ""}`} aria-hidden="true" />
          </button>
          <button
            type="button"
            onClick={onClose}
            aria-label="Cerrar notas"
            className="pressable min-w-[40px] min-h-[40px] flex items-center justify-center rounded-lg text-slate-400 hover:text-white hover:bg-white/5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/70"
            title="Cerrar (Esc)"
          >
            <X className="w-4 h-4" aria-hidden="true" />
          </button>
        </div>
      </div>

      {/* Folder filter pills + search (hidden on mobile while reading a note) */}
      <div className={`${mobileReading && selectedNote ? "hidden md:flex" : "flex"} px-4 sm:px-6 py-2.5 border-b border-white/8 flex-col sm:flex-row sm:flex-wrap sm:items-center gap-2`}>
        <div className="flex items-center gap-1.5 overflow-x-auto no-scrollbar sm:flex-wrap touch-pan-x pb-0.5 sm:pb-0">
          {folders.map((folder) => (
            <button
              key={folder || "all"}
              type="button"
              aria-pressed={activeFolder === folder}
              onClick={() => {
                onSelectFolder(folder);
                setMobileReading(false);
              }}
              className={`pressable shrink-0 min-h-[34px] px-3 py-1 rounded-full text-xs border focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/70 ${
                activeFolder === folder
                  ? "bg-amber-500/20 border-amber-400/45 text-amber-200"
                  : "bg-white/[0.02] border-white/10 text-slate-400 hover:text-slate-200"
              }`}
            >
              {folder || "Todas"}
            </button>
          ))}
        </div>
        <input
          type="search"
          aria-label="Filtrar notas por título o etiqueta"
          autoComplete="off"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Filtrar título o etiqueta…"
          className="w-full sm:w-52 sm:ml-auto bg-white/[0.03] border border-white/10 rounded-full px-3.5 py-2 sm:py-1.5 text-xs text-slate-200 placeholder-slate-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/70"
        />
      </div>

      {/* Two-pane browser on desktop; clean master-detail toggle on mobile */}
      <div className="flex-1 min-h-0 grid grid-cols-1 md:grid-cols-12">
        {viewMode === "graph" ? (
          <div className={`${mobileReading && selectedNote ? "hidden md:flex" : "flex"} md:col-span-7 border-b md:border-b-0 md:border-r border-white/8 min-h-0 flex-col`}>
            <NotesGraphView
              graph={notesGraph}
              selectedNotePath={selectedNote?.path || null}
              searchQuery={search}
              onSelectNote={handleOpenNote}
            />
          </div>
        ) : (
          <div className={`${mobileReading && selectedNote ? "hidden md:block" : "block"} md:col-span-5 border-b md:border-b-0 md:border-r border-white/8 overflow-y-auto p-3 space-y-1.5`}>
            {filteredNotes.length === 0 ? (
              <p className="text-xs text-slate-400 p-4 text-center">No hay notas en esta carpeta.</p>
            ) : (
              filteredNotes.map((note) => {
                const isSelected = selectedNote?.path === note.path;
                const title = note.path.split("/").pop()?.replace(/\.md$/, "") || note.path;
                return (
                  <button
                    key={note.path}
                    type="button"
                    onClick={() => handleOpenNote(note.path)}
                    className={`pressable w-full text-left rounded-xl p-3 border focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/70 ${
                      isSelected
                        ? "bg-amber-500/15 border-amber-400/40"
                        : "bg-white/[0.015] border-white/5 hover:bg-white/[0.04]"
                    }`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <span className="text-xs font-medium text-slate-100 flex items-center gap-1.5 min-w-0">
                        <FileText className="w-3.5 h-3.5 text-amber-300 shrink-0" aria-hidden="true" />
                        <span className="truncate">{title}</span>
                      </span>
                      <span className="font-mono-tabular text-[10px] text-slate-400 shrink-0">{note.updated}</span>
                    </div>
                    <p className="text-[11px] text-slate-400 mt-1 line-clamp-2">{note.summary || note.path}</p>
                    {note.tags.length > 0 && (
                      <div className="flex flex-wrap gap-1 mt-2">
                        {note.tags.slice(0, 4).map((tag) => (
                          <span
                            key={tag}
                            className="text-[10px] px-1.5 py-0.5 rounded bg-white/5 text-slate-400 border border-white/5"
                          >
                            #{tag}
                          </span>
                        ))}
                      </div>
                    )}
                  </button>
                );
              })
            )}
          </div>
        )}

        <div className={`${mobileReading && selectedNote ? "block" : "hidden md:block"} ${viewMode === "graph" ? "md:col-span-5" : "md:col-span-7"} overflow-y-auto p-4 sm:p-6`}>
          {!selectedNote ? (
            <div className="h-full flex flex-col items-center justify-center gap-2 text-center">
              <FileText className="w-8 h-8 text-amber-300/45" aria-hidden="true" />
              <p className="text-sm text-slate-300 font-medium">Selecciona una nota del vault</p>
              <p className="text-xs text-slate-400 max-w-xs">
                Haz clic en cualquier tarjeta o nodo del grafo para leer el documento Markdown completo.
              </p>
            </div>
          ) : (
            (() => {
              const wordCount = selectedNote.content.trim()
                ? selectedNote.content.trim().split(/\s+/).length
                : 0;
              const readMins = Math.max(1, Math.round(wordCount / 180));
              return (
                <article className="space-y-4 max-w-[65ch]">
                  <header className="border-b border-white/10 pb-3.5 space-y-2">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <p className="font-mono-tabular text-[11px] text-amber-300">{selectedNote.path}</p>
                      <span className="font-mono-tabular text-[10.5px] px-2 py-0.5 rounded-full bg-white/[0.04] border border-white/10 text-slate-400">
                        {wordCount} palabras · ~{readMins} min lectura
                      </span>
                    </div>
                    <h3 className="font-display text-2xl font-semibold text-white tracking-tight leading-snug">
                      {selectedTitle}
                    </h3>
                    {Array.isArray(selectedNote.frontmatter?.tags) && selectedNote.frontmatter.tags.length > 0 && (
                      <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
                        <Tag className="w-3 h-3 text-slate-400" aria-hidden="true" />
                        {(selectedNote.frontmatter.tags as string[]).map((t) => (
                          <span
                            key={t}
                            className="text-[11px] px-2 py-0.5 rounded-full bg-amber-500/15 border border-amber-400/25 text-amber-200"
                          >
                            #{t}
                          </span>
                        ))}
                      </div>
                    )}
                  </header>
                  <div className="chat-markdown text-sm text-slate-200 leading-relaxed">
                    <ReactMarkdown remarkPlugins={[remarkGfm]}>
                      {stripDuplicateLeadingHeading(selectedNote.content, selectedTitle)}
                    </ReactMarkdown>
                  </div>
                </article>
              );
            })()
          )}
        </div>
      </div>
    </DrawerShell>
  );
};
