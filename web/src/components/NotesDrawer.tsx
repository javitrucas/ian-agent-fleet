import React, { useState } from "react";
import { BookOpen, FileText, RefreshCw, Tag, X } from "lucide-react";
import type { NoteDetailResponse, NotesListResponse } from "../types";

interface NotesDrawerProps {
  open: boolean;
  loading: boolean;
  notesList: NotesListResponse | null;
  selectedNote: NoteDetailResponse | null;
  activeFolder: string;
  onSelectFolder: (folder: string) => void;
  onSelectNote: (path: string) => void;
  onRefresh: () => void;
  onClose: () => void;
}

export const NotesDrawer: React.FC<NotesDrawerProps> = ({
  open,
  loading,
  notesList,
  selectedNote,
  activeFolder,
  onSelectFolder,
  onSelectNote,
  onRefresh,
  onClose,
}) => {
  const [search, setSearch] = useState("");
  if (!open) return null;

  const folders = ["", ...(notesList?.folders || ["00_Inbox", "01_Proyectos", "02_Areas", "03_Diario"])];
  const filteredNotes = (notesList?.notes || []).filter((n) => {
    const q = search.trim().toLowerCase();
    if (!q) return true;
    return (
      n.path.toLowerCase().includes(q) ||
      n.summary.toLowerCase().includes(q) ||
      n.tags.some((t) => t.toLowerCase().includes(q))
    );
  });

  return (
    <aside className="fixed inset-y-0 right-0 z-40 w-full max-w-3xl glass-drawer flex flex-col shadow-2xl">
      <div className="flex items-center justify-between px-6 py-5 border-b border-white/10">
        <div className="flex items-center gap-3">
          <div className="w-8 h-8 rounded-xl bg-indigo-500/15 border border-indigo-400/25 flex items-center justify-center text-indigo-300">
            <BookOpen className="w-4 h-4" />
          </div>
          <div>
            <h2 className="text-base font-semibold tracking-tight text-white">Notas · Obsidian Vault</h2>
            <p className="text-xs text-slate-400">
              {notesList?.count ?? 0} notas indexadas con respaldo automático en Git
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <button
            onClick={onRefresh}
            className="p-2 rounded-lg text-slate-400 hover:text-white hover:bg-white/5 transition"
            title="Actualizar"
          >
            <RefreshCw className={`w-4 h-4 ${loading ? "animate-spin" : ""}`} />
          </button>
          <button
            onClick={onClose}
            className="p-2 rounded-lg text-slate-400 hover:text-white hover:bg-white/5 transition"
            title="Cerrar (Esc)"
          >
            <X className="w-4 h-4" />
          </button>
        </div>
      </div>

      {/* Folder filter pills */}
      <div className="px-6 py-3 border-b border-white/8 flex flex-wrap items-center gap-2">
        {folders.map((folder) => (
          <button
            key={folder || "all"}
            onClick={() => onSelectFolder(folder)}
            className={`px-3 py-1 rounded-full text-xs transition border ${
              activeFolder === folder
                ? "bg-indigo-500/20 border-indigo-400/40 text-indigo-200"
                : "bg-white/[0.02] border-white/10 text-slate-400 hover:text-slate-200"
            }`}
          >
            {folder || "Todas"}
          </button>
        ))}
        <input
          type="text"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Filtrar por título o etiqueta..."
          className="ml-auto bg-white/[0.03] border border-white/10 rounded-full px-3 py-1 text-xs text-slate-200 placeholder-slate-500 focus:outline-none focus:border-indigo-400/40"
        />
      </div>

      {/* Two-pane browser + Markdown preview */}
      <div className="flex-1 min-h-0 grid grid-cols-1 md:grid-cols-12">
        <div className="md:col-span-5 border-b md:border-b-0 md:border-r border-white/8 overflow-y-auto p-3 space-y-1.5">
          {filteredNotes.length === 0 ? (
            <p className="text-xs text-slate-500 p-4 text-center">No hay notas en esta carpeta.</p>
          ) : (
            filteredNotes.map((note) => {
              const isSelected = selectedNote?.path === note.path;
              const title = note.path.split("/").pop()?.replace(/\.md$/, "") || note.path;
              return (
                <button
                  key={note.path}
                  onClick={() => onSelectNote(note.path)}
                  className={`w-full text-left rounded-xl p-3 border transition ${
                    isSelected
                      ? "bg-indigo-500/15 border-indigo-400/35"
                      : "bg-white/[0.015] border-white/5 hover:bg-white/[0.04]"
                  }`}
                >
                  <div className="flex items-start justify-between gap-2">
                    <span className="text-xs font-medium text-slate-100 flex items-center gap-1.5">
                      <FileText className="w-3.5 h-3.5 text-indigo-300 shrink-0" />
                      <span className="truncate">{title}</span>
                    </span>
                    <span className="font-mono-tabular text-[10px] text-slate-500 shrink-0">{note.updated}</span>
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

        <div className="md:col-span-7 overflow-y-auto p-6">
          {!selectedNote ? (
            <div className="h-full flex items-center justify-center text-sm text-slate-500">
              Selecciona una nota para leer su contenido.
            </div>
          ) : (
            <div className="space-y-4">
              <div className="border-b border-white/10 pb-3">
                <p className="font-mono-tabular text-[11px] text-indigo-300">{selectedNote.path}</p>
                {Array.isArray(selectedNote.frontmatter?.tags) && selectedNote.frontmatter.tags.length > 0 && (
                  <div className="flex flex-wrap items-center gap-1.5 mt-2">
                    <Tag className="w-3 h-3 text-slate-500" />
                    {(selectedNote.frontmatter.tags as string[]).map((t) => (
                      <span key={t} className="text-[11px] px-2 py-0.5 rounded-full bg-indigo-500/15 text-indigo-200">
                        #{t}
                      </span>
                    ))}
                  </div>
                )}
              </div>
              <div className="space-y-2 text-sm text-slate-200 leading-relaxed whitespace-pre-wrap">
                {selectedNote.content}
              </div>
            </div>
          )}
        </div>
      </div>
    </aside>
  );
};
