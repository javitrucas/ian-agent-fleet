import React, { useEffect, useMemo, useRef, useState } from "react";
import { Check, Loader2, MessageSquarePlus, Pencil, Search, Trash2, X } from "lucide-react";
import type { ChatConversationItem, MessageSearchResult } from "../../types";
import { profileFor } from "./agentMeta";

const DEFAULT_SESSION = "web:local";

function dayKey(d: Date): number {
  return new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
}

/** "Hoy", "Ayer", "Esta semana", "Este mes", "Anteriores" (relative to `now`). */
export function groupLabel(iso: string, now = new Date()): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "Anteriores";
  const diffDays = Math.round((dayKey(now) - dayKey(d)) / 86_400_000);
  if (diffDays <= 0) return "Hoy";
  if (diffDays === 1) return "Ayer";
  if (diffDays < 7) return "Esta semana";
  if (d.getFullYear() === now.getFullYear() && d.getMonth() === now.getMonth()) return "Este mes";
  return "Anteriores";
}

function shortWhen(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const today = dayKey(new Date()) === dayKey(d);
  return today
    ? d.toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" })
    : d.toLocaleDateString("es-ES", { day: "numeric", month: "short" });
}

function Highlight({ text, query }: { text: string; query: string }) {
  const q = query.trim();
  if (!q) return <>{text}</>;
  const idx = text.toLowerCase().indexOf(q.toLowerCase());
  if (idx < 0) return <>{text}</>;
  return (
    <>
      {text.slice(0, idx)}
      <mark className="bg-amber-400/30 text-amber-50 rounded px-0.5">{text.slice(idx, idx + q.length)}</mark>
      {text.slice(idx + q.length)}
    </>
  );
}

interface ConversationSidebarProps {
  open: boolean;
  onClose: () => void;
  conversations: ChatConversationItem[];
  activeSessionId: string;
  onSelect: (sid: string) => void;
  onCreate: () => void;
  onRename: (sid: string, title: string) => Promise<void> | void;
  onDelete: (sid: string) => Promise<void> | void;
  onOpenResult: (sid: string, messageId: number) => void;
  /** Bump to focus the search box (e.g. from the /buscar command). */
  searchFocusToken?: number;
  /** Always slide over the page (never docked inline), e.g. in the aquarium layout. */
  overlay?: boolean;
}

export const ConversationSidebar: React.FC<ConversationSidebarProps> = ({
  open,
  onClose,
  conversations,
  activeSessionId,
  onSelect,
  onCreate,
  onRename,
  onDelete,
  onOpenResult,
  searchFocusToken = 0,
  overlay = false,
}) => {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<MessageSearchResult[] | null>(null);
  const [searching, setSearching] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editingTitle, setEditingTitle] = useState("");
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const searchRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (searchFocusToken > 0) window.setTimeout(() => searchRef.current?.focus(), 60);
  }, [searchFocusToken]);

  useEffect(() => {
    const q = query.trim();
    if (q.length < 2) {
      setResults(null);
      setSearching(false);
      return;
    }
    const ctrl = new AbortController();
    setSearching(true);
    const timer = window.setTimeout(() => {
      fetch(`/api/messages/search?q=${encodeURIComponent(q)}&limit=40`, { signal: ctrl.signal })
        .then((r) => (r.ok ? r.json() : { results: [] }))
        .then((data) => setResults(Array.isArray(data.results) ? data.results : []))
        .catch(() => undefined)
        .finally(() => setSearching(false));
    }, 250);
    return () => {
      window.clearTimeout(timer);
      ctrl.abort();
    };
  }, [query]);

  const groups = useMemo(() => {
    const order = ["Hoy", "Ayer", "Esta semana", "Este mes", "Anteriores"];
    const map = new Map<string, ChatConversationItem[]>();
    const now = new Date();
    for (const c of conversations) {
      const label = groupLabel(c.updated_at || c.created_at, now);
      if (!map.has(label)) map.set(label, []);
      map.get(label)!.push(c);
    }
    return order.filter((l) => map.has(l)).map((l) => ({ label: l, items: map.get(l)! }));
  }, [conversations]);

  return (
    <>
      {/* Mobile / tablet backdrop */}
      <div
        aria-hidden="true"
        onClick={onClose}
        className={`${overlay ? "" : "lg:hidden "}fixed inset-0 z-40 bg-black/50 backdrop-blur-[2px] transition-opacity ${
          open ? "opacity-100" : "opacity-0 pointer-events-none"
        }`}
      />
      <aside
        aria-label="Historial de conversaciones"
        className={
          overlay
            ? `fixed inset-y-0 left-0 z-50 w-[86vw] max-w-[320px] shrink-0 flex flex-col glass-dropdown border-r border-white/8 shadow-2xl transition-transform duration-200 pt-[env(safe-area-inset-top)] pb-[env(safe-area-inset-bottom)] ${
                open ? "translate-x-0" : "-translate-x-full"
              }`
            : `fixed lg:static inset-y-0 left-0 z-50 lg:z-auto w-[86vw] max-w-[320px] lg:w-64 shrink-0 flex flex-col glass-dropdown lg:bg-transparent lg:backdrop-blur-none border-r border-white/8 transition-transform duration-200 ${
                open ? "translate-x-0" : "-translate-x-full lg:hidden"
              }`
        }
      >
        <div className="px-3 pt-3 pb-2 space-y-2 shrink-0">
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={onCreate}
              className="pressable flex-1 inline-flex items-center justify-center gap-1.5 px-3 py-1.5 rounded-xl bg-amber-500/15 hover:bg-amber-500/25 border border-amber-400/30 text-amber-200 text-xs font-medium"
            >
              <MessageSquarePlus className="w-3.5 h-3.5" aria-hidden="true" />
              Nueva conversación
            </button>
            <button
              type="button"
              onClick={onClose}
              aria-label="Cerrar historial"
              className="pressable p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-white/10"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
          <label className="flex items-center gap-2 px-2.5 py-1.5 rounded-xl bg-black/20 border border-white/10 focus-within:border-amber-400/40">
            <Search className="w-3.5 h-3.5 text-slate-500 shrink-0" aria-hidden="true" />
            <input
              ref={searchRef}
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Escape") setQuery("");
              }}
              placeholder="Buscar en todos los mensajes…"
              aria-label="Buscar en el historial"
              className="flex-1 min-w-0 bg-transparent text-xs text-slate-100 placeholder-slate-500 focus:outline-none"
            />
            {searching && <Loader2 className="w-3 h-3 animate-spin text-slate-400" />}
          </label>
        </div>

        <div className="flex-1 min-h-0 overflow-y-auto px-2 pb-3">
          {results !== null ? (
            <div className="space-y-1">
              <p className="px-2 py-1 text-[10px] uppercase tracking-wider text-slate-500">
                {results.length ? `${results.length} resultado${results.length === 1 ? "" : "s"}` : "Sin resultados"}
              </p>
              {results.map((r) => (
                <button
                  key={r.id}
                  type="button"
                  onClick={() => onOpenResult(r.session_id, r.id)}
                  className="w-full text-left rounded-xl px-2.5 py-2 hover:bg-white/[0.05] border border-transparent hover:border-white/10"
                >
                  <div className="flex items-center justify-between gap-2 text-[10.5px]">
                    <span className="truncate text-slate-300 font-medium">{r.conversation_title || r.session_id}</span>
                    <span className="shrink-0 text-slate-500 font-mono">{shortWhen(r.created_at)}</span>
                  </div>
                  <p className="text-[11px] text-slate-400 mt-0.5 line-clamp-3 break-words">
                    <span className="text-slate-500">
                      {r.role === "user" ? "Tú: " : `${profileFor(r.agent_id).name}: `}
                    </span>
                    <Highlight text={r.snippet} query={query} />
                  </p>
                </button>
              ))}
            </div>
          ) : (
            groups.map((g) => (
              <div key={g.label} className="mt-2 first:mt-0">
                <p className="px-2 py-1 text-[10px] uppercase tracking-wider text-slate-500">{g.label}</p>
                <div className="space-y-0.5">
                  {g.items.map((conv) => {
                    const isActive = conv.session_id === activeSessionId;
                    const isEditing = editingId === conv.session_id;
                    const confirming = confirmDeleteId === conv.session_id;
                    return (
                      <div
                        key={conv.session_id}
                        className={`group rounded-xl px-2 py-1.5 flex items-center gap-1 transition-colors ${
                          isActive ? "bg-amber-500/15 border border-amber-400/30" : "border border-transparent hover:bg-white/[0.05]"
                        }`}
                      >
                        {isEditing ? (
                          <form
                            onSubmit={async (e) => {
                              e.preventDefault();
                              await onRename(conv.session_id, editingTitle);
                              setEditingId(null);
                            }}
                            className="flex items-center gap-1 flex-1 min-w-0"
                          >
                            <input
                              autoFocus
                              value={editingTitle}
                              onChange={(e) => setEditingTitle(e.target.value)}
                              onKeyDown={(e) => e.key === "Escape" && setEditingId(null)}
                              aria-label="Nuevo nombre"
                              className="flex-1 min-w-0 bg-black/30 border border-white/15 rounded-lg px-2 py-1 text-xs text-slate-100 focus:outline-none"
                            />
                            <button type="submit" aria-label="Guardar nombre" className="p-1 text-emerald-300 hover:text-emerald-200">
                              <Check className="w-3.5 h-3.5" />
                            </button>
                          </form>
                        ) : (
                          <>
                            <button
                              type="button"
                              onClick={() => onSelect(conv.session_id)}
                              aria-current={isActive ? "true" : undefined}
                              className="flex-1 min-w-0 text-left"
                            >
                              <span className={`block text-xs truncate ${isActive ? "text-amber-100 font-medium" : "text-slate-200"}`}>
                                {conv.title}
                              </span>
                              {conv.last_message && (
                                <span className="block text-[10.5px] text-slate-500 truncate">{conv.last_message}</span>
                              )}
                            </button>
                            {confirming ? (
                              <span className="flex items-center gap-0.5 shrink-0">
                                <button
                                  type="button"
                                  onClick={async () => {
                                    setConfirmDeleteId(null);
                                    await onDelete(conv.session_id);
                                  }}
                                  className="px-1.5 py-0.5 rounded-md text-[10px] bg-rose-500/20 border border-rose-400/40 text-rose-200"
                                >
                                  Borrar
                                </button>
                                <button
                                  type="button"
                                  onClick={() => setConfirmDeleteId(null)}
                                  aria-label="No borrar"
                                  className="p-1 rounded-md text-slate-400 hover:text-white"
                                >
                                  <X className="w-3 h-3" />
                                </button>
                              </span>
                            ) : (
                              <span className="flex items-center gap-0.5 shrink-0 opacity-100 lg:opacity-0 lg:group-hover:opacity-100 lg:group-focus-within:opacity-100 transition-opacity">
                                <button
                                  type="button"
                                  onClick={() => {
                                    setEditingId(conv.session_id);
                                    setEditingTitle(conv.title);
                                  }}
                                  aria-label={`Renombrar ${conv.title}`}
                                  className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-white/10"
                                >
                                  <Pencil className="w-3 h-3" />
                                </button>
                                {conv.session_id !== DEFAULT_SESSION && (
                                  <button
                                    type="button"
                                    onClick={() => setConfirmDeleteId(conv.session_id)}
                                    aria-label={`Eliminar ${conv.title}`}
                                    className="p-1.5 rounded-lg text-slate-400 hover:text-rose-300 hover:bg-rose-500/15"
                                  >
                                    <Trash2 className="w-3 h-3" />
                                  </button>
                                )}
                              </span>
                            )}
                          </>
                        )}
                      </div>
                    );
                  })}
                </div>
              </div>
            ))
          )}
        </div>
      </aside>
    </>
  );
};
