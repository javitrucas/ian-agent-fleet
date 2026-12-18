import React, { useEffect, useMemo, useRef, useState } from "react";
import { FilePlus2, Search, Sparkles } from "lucide-react";
import { ModalShell } from "../uiMotion";
import { scoreNote, type NoteListItem } from "./useNotesData";
import { folderLabel } from "../../utils/notes";
import { fmtRelative } from "../../utils/format";

interface QuickSwitcherProps {
  open: boolean;
  notes: NoteListItem[];
  onClose: () => void;
  onOpen: (path: string) => void;
  onCreate: (title: string) => void;
}

/** ⌘K / Ctrl+K: jump to any note by title, alias, tag or text; Enter on no match creates it. */
export const QuickSwitcher: React.FC<QuickSwitcherProps> = ({ open, notes, onClose, onOpen, onCreate }) => {
  const [q, setQ] = useState("");
  const [sel, setSel] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLUListElement>(null);

  useEffect(() => {
    if (open) {
      setQ("");
      setSel(0);
      requestAnimationFrame(() => inputRef.current?.focus());
    }
  }, [open]);

  const results = useMemo(() => {
    if (!q.trim()) {
      // Recent first, but your own notes before the ones Ian regenerates on his own.
      const recent = [...notes].sort((a, b) => (b.mtime || 0) - (a.mtime || 0));
      return [...recent.filter((n) => n.kind !== "ian"), ...recent.filter((n) => n.kind === "ian")].slice(0, 12);
    }
    return notes
      .map((n) => ({ n, s: scoreNote(n, q) }))
      .filter((x) => x.s > 0)
      .sort((a, b) => b.s - a.s || (b.n.mtime || 0) - (a.n.mtime || 0))
      .slice(0, 20)
      .map((x) => x.n);
  }, [q, notes]);

  const canCreate = q.trim().length > 0 && !results.some((n) => (n.title || n.stem).toLowerCase() === q.trim().toLowerCase());
  const total = results.length + (canCreate ? 1 : 0);

  useEffect(() => setSel(0), [q]);
  useEffect(() => {
    listRef.current?.querySelector<HTMLElement>(`[data-idx="${sel}"]`)?.scrollIntoView({ block: "nearest" });
  }, [sel]);

  const choose = (i: number) => {
    if (i < results.length) onOpen(results[i].path);
    else if (canCreate) onCreate(q.trim());
    onClose();
  };

  return (
    <ModalShell open={open} onClose={onClose} labelledBy="quick-switcher-label" panelClassName="notes-switcher w-full max-w-xl self-start mt-[12vh] rounded-2xl border border-line bg-popover shadow-2xl overflow-hidden">
      <h2 id="quick-switcher-label" className="sr-only">
        Ir a una nota
      </h2>
      <div className="flex items-center gap-2.5 px-4 border-b border-line">
        <Search className="w-4 h-4 text-fg-3 shrink-0" aria-hidden="true" />
        <input
          ref={inputRef}
          value={q}
          onChange={(e) => setQ(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "ArrowDown") { e.preventDefault(); setSel((s) => Math.min(total - 1, s + 1)); }
            else if (e.key === "ArrowUp") { e.preventDefault(); setSel((s) => Math.max(0, s - 1)); }
            else if (e.key === "Enter") { e.preventDefault(); if (total) choose(sel); }
          }}
          placeholder="Busca una nota o escribe un título nuevo…"
          aria-label="Buscar nota"
          aria-controls="quick-switcher-list"
          className="flex-1 bg-transparent py-3.5 text-[15px] text-fg placeholder:text-fg-3 focus:outline-none"
        />
        <kbd className="hidden sm:inline text-[10.5px] text-fg-3 border border-line rounded-md px-1.5 py-0.5">Esc</kbd>
      </div>
      <ul ref={listRef} id="quick-switcher-list" role="listbox" className="max-h-[55vh] overflow-y-auto p-1.5">
        {!q.trim() && results.length > 0 && <li className="px-3 pt-1.5 pb-1 text-[10.5px] uppercase tracking-[0.12em] text-fg-3">Recientes</li>}
        {results.map((n, i) => (
          <li key={n.path} data-idx={i} role="option" aria-selected={i === sel}>
            <button
              type="button"
              onMouseMove={() => setSel(i)}
              onClick={() => choose(i)}
              className={`w-full text-left rounded-xl px-3 py-2.5 flex items-start gap-3 ${i === sel ? "bg-accent/12" : ""}`}
            >
              {n.kind === "ian" ? (
                <Sparkles className="w-4 h-4 mt-0.5 text-ink-indigo shrink-0" aria-hidden="true" />
              ) : (
                <span className="w-4 h-4 mt-0.5 shrink-0 flex items-center justify-center" aria-hidden="true">
                  <span className="w-1.5 h-1.5 rounded-full bg-accent" />
                </span>
              )}
              <span className="min-w-0 flex-1">
                <span className="block text-sm text-fg font-medium truncate">{n.title || n.stem}</span>
                <span className="block text-xs text-fg-3 truncate">
                  {folderLabel(n.folder.split("/")[0] === "_ian" ? n.folder : n.folder.split("/")[0])}
                  {n.excerpt ? ` · ${n.excerpt}` : ""}
                </span>
              </span>
              {n.mtime ? <span className="text-[11px] text-fg-3 shrink-0 mt-0.5">{fmtRelative(n.mtime)}</span> : null}
            </button>
          </li>
        ))}
        {canCreate && (
          <li data-idx={results.length} role="option" aria-selected={sel === results.length}>
            <button
              type="button"
              onMouseMove={() => setSel(results.length)}
              onClick={() => choose(results.length)}
              className={`w-full text-left rounded-xl px-3 py-2.5 flex items-center gap-3 ${sel === results.length ? "bg-accent/12" : ""}`}
            >
              <FilePlus2 className="w-4 h-4 text-accent shrink-0" aria-hidden="true" />
              <span className="text-sm text-fg">
                Crear «<span className="font-medium">{q.trim()}</span>» en la bandeja de entrada
              </span>
            </button>
          </li>
        )}
        {!results.length && !canCreate && <li className="px-3 py-6 text-center text-sm text-fg-3">No hay notas todavía.</li>}
      </ul>
    </ModalShell>
  );
};

export default QuickSwitcher;
