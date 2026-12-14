import React, { useEffect, useRef, useState } from "react";
import { ChevronDown, Eraser, History, MessageSquare, PencilLine, Plus } from "lucide-react";

interface ConversationMenuProps {
  title: string;
  /** e.g. "18 msgs · ctx 12" — shown inside the menu next to "Limpiar contexto". */
  contextInfo?: string;
  canClear: boolean;
  onNew: () => void;
  onRename: (title: string) => void;
  onClear: () => void;
  onOpenHistory: () => void;
}

/** "Principal ▾": everything about the current conversation in one small menu. */
export const ConversationMenu: React.FC<ConversationMenuProps> = ({
  title,
  contextInfo,
  canClear,
  onNew,
  onRename,
  onClear,
  onOpenHistory,
}) => {
  const [open, setOpen] = useState(false);
  const [renaming, setRenaming] = useState(false);
  const [draft, setDraft] = useState(title);
  const [confirmClear, setConfirmClear] = useState(false);
  const rootRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open) {
      setRenaming(false);
      setConfirmClear(false);
      return;
    }
    const onDoc = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", onDoc);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDoc);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  const item =
    "pressable w-full text-left px-3 py-2 rounded-xl text-xs flex items-center gap-2.5 text-slate-200 hover:bg-white/[0.06] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/70";

  return (
    <div ref={rootRef} className="relative min-w-0">
      <button
        type="button"
        onClick={() => {
          setDraft(title);
          setOpen((v) => !v);
        }}
        aria-haspopup="menu"
        aria-expanded={open}
        className="pressable flex items-center gap-1.5 min-w-0 px-2 py-1 rounded-lg text-slate-200 hover:bg-white/[0.06] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/70"
      >
        <MessageSquare className="w-3 h-3 text-amber-300 shrink-0" aria-hidden="true" />
        <span className="truncate font-medium max-w-[150px] sm:max-w-[280px]">{title}</span>
        <ChevronDown className={`w-3 h-3 text-slate-500 shrink-0 transition-transform ${open ? "rotate-180" : ""}`} aria-hidden="true" />
      </button>

      {open && (
        <div
          role="menu"
          className="dropdown-panel absolute left-0 mt-1.5 w-64 glass-dropdown rounded-2xl p-1.5 shadow-2xl z-40 flex flex-col gap-0.5"
        >
          <button
            role="menuitem"
            type="button"
            className={item}
            onClick={() => {
              setOpen(false);
              onNew();
            }}
          >
            <Plus className="w-3.5 h-3.5 text-amber-300" aria-hidden="true" /> Nueva conversación
          </button>

          {renaming ? (
            <form
              className="px-2 py-1.5 flex items-center gap-1.5"
              onSubmit={(e) => {
                e.preventDefault();
                if (draft.trim()) onRename(draft.trim());
                setOpen(false);
              }}
            >
              <input
                autoFocus
                value={draft}
                onChange={(e) => setDraft(e.target.value)}
                aria-label="Nuevo nombre de la conversación"
                className="flex-1 min-w-0 bg-black/30 border border-white/10 rounded-lg px-2 py-1 text-xs text-slate-100 focus:outline-none focus:border-amber-400/50"
              />
              <button type="submit" className="pressable text-[11px] px-2 py-1 rounded-lg bg-amber-500/20 text-amber-100 border border-amber-400/30">
                OK
              </button>
            </form>
          ) : (
            <button role="menuitem" type="button" className={item} onClick={() => setRenaming(true)}>
              <PencilLine className="w-3.5 h-3.5 text-slate-400" aria-hidden="true" /> Renombrar
            </button>
          )}

          <div className="my-1 border-t border-white/8" />

          {canClear &&
            (confirmClear ? (
              <div className="px-3 py-2 text-xs text-slate-300 space-y-2">
                <p>¿Vaciar esta conversación? Se borran sus mensajes y Ian empieza de cero. No se puede deshacer.</p>
                <div className="flex gap-1.5">
                  <button
                    type="button"
                    className="pressable flex-1 px-2 py-1 rounded-lg bg-rose-500/20 border border-rose-400/30 text-rose-100"
                    onClick={() => {
                      setOpen(false);
                      onClear();
                    }}
                  >
                    Vaciar
                  </button>
                  <button
                    type="button"
                    className="pressable flex-1 px-2 py-1 rounded-lg border border-white/10 text-slate-300"
                    onClick={() => setConfirmClear(false)}
                  >
                    Cancelar
                  </button>
                </div>
              </div>
            ) : (
              <button role="menuitem" type="button" className={item} onClick={() => setConfirmClear(true)}>
                <Eraser className="w-3.5 h-3.5 text-slate-400" aria-hidden="true" /> Vaciar conversación
                {contextInfo && <span className="ml-auto text-[10.5px] text-slate-500">{contextInfo}</span>}
              </button>
            ))}

          <button
            role="menuitem"
            type="button"
            className={item}
            onClick={() => {
              setOpen(false);
              onOpenHistory();
            }}
          >
            <History className="w-3.5 h-3.5 text-slate-400" aria-hidden="true" /> Ver todo el historial
          </button>
        </div>
      )}
    </div>
  );
};

export default ConversationMenu;
