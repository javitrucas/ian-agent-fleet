import React, { useEffect, useMemo, useRef, useState } from "react";
import { AppWindow, CornerDownLeft, History, MessageSquarePlus, NotebookPen, Palette, Phone, Search, Shapes, Sparkles } from "lucide-react";
import type { ChatConversationItem, DesignId, NoteMetaItem, ThemeId } from "../../types";
import { DESIGNS, themeForDesignSwitch, themesOf } from "../../utils/design";
import { noteKind, folderLabel } from "../../utils/notes";
import { ModalShell } from "../uiMotion";
import { folderOf, scoreNote, stemOf, type NoteListItem } from "../notes/useNotesData";
import { ROLE_PROFILES, type AvatarRole } from "../IanFace";
import { MORE_GROUPS, NAV, POPOUT_IDS, PRIMARY_IDS, navIcon, navLabel, type NavEntry } from "./navModel";
import type { PopOutId } from "../windows/popout";

const fold = (s: string) => s.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase().trim();

type Group = "Acciones" | "Vistas" | "Ventanas" | "Agentes" | "Conversaciones" | "Notas";

interface Cmd {
  id: string;
  group: Group;
  title: string;
  hint?: string;
  icon: React.ReactNode;
  /** Palabras extra que también encuentran el comando. */
  keywords?: string;
  run: () => void;
}

export interface CommandPaletteProps {
  open: boolean;
  onClose: () => void;
  design: DesignId;
  theme: ThemeId;
  conversations: ChatConversationItem[];
  activeSessionId: string;
  onNavigate: (entry: NavEntry) => void;
  onInspectAgent: (role: string) => void;
  onOpenNote: (path: string) => void;
  onSelectConversation: (sid: string) => void;
  onNewConversation: () => void;
  onCall: () => void;
  onOpenHistory: () => void;
  onSetAppearance: (design: DesignId, theme: ThemeId) => void;
  /** Escritorio: saca un panel a una ventana flotante. Sin esta prop no se ofrecen las entradas «Sacar a ventana». */
  onPopOut?: (id: PopOutId) => void;
}

const AGENT_ROLES: AvatarRole[] = ["orchestrator", "engineer", "graphics", "browser"];

function scoreText(title: string, keywords: string, q: string): number {
  const t = fold(title);
  if (t === q) return 100;
  if (t.startsWith(q)) return 80;
  if (t.split(/\s+/).some((w) => w.startsWith(q))) return 70;
  if (t.includes(q)) return 60;
  if (fold(keywords).includes(q)) return 40;
  let i = 0;
  for (const ch of t) if (ch === q[i]) i++;
  return i === q.length && q.length >= 3 ? 10 : 0;
}

/**
 * Paleta de comandos ⌘K / Ctrl+K: salta a vistas, agentes, notas y conversaciones, y lanza acciones
 * (tema, diseño, nueva conversación, llamar). Las notas salen de `GET /api/notes` (la misma lista que
 * usa el conmutador de notas), cargada solo cuando se abre la paleta.
 */
export const CommandPalette: React.FC<CommandPaletteProps> = ({
  open,
  onClose,
  design,
  theme,
  conversations,
  activeSessionId,
  onNavigate,
  onInspectAgent,
  onOpenNote,
  onSelectConversation,
  onNewConversation,
  onCall,
  onOpenHistory,
  onSetAppearance,
  onPopOut,
}) => {
  const [q, setQ] = useState("");
  const [sel, setSel] = useState(0);
  const [notes, setNotes] = useState<NoteListItem[]>([]);
  const inputRef = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLUListElement>(null);

  useEffect(() => {
    if (!open) return;
    setQ("");
    setSel(0);
    requestAnimationFrame(() => inputRef.current?.focus());
    const ctrl = new AbortController();
    fetch("/api/notes", { signal: ctrl.signal })
      .then((r) => (r.ok ? r.json() : null))
      .then((data) => {
        if (!data || !Array.isArray(data.notes)) return;
        setNotes(
          (data.notes as NoteMetaItem[]).map((n) => ({
            ...n,
            tags: Array.isArray(n.tags) ? n.tags.map(String) : [],
            kind: noteKind(n.origin, n.path),
            stem: stemOf(n.path),
            folder: folderOf(n.path),
          })),
        );
      })
      .catch(() => undefined);
    return () => ctrl.abort();
  }, [open]);

  const all = useMemo<Cmd[]>(() => {
    const out: Cmd[] = [];
    const go = (fn: () => void) => () => {
      onClose();
      fn();
    };

    // Acciones
    out.push({
      id: "act:new",
      group: "Acciones",
      title: "Nueva conversación",
      icon: <MessageSquarePlus className="w-4 h-4" aria-hidden="true" />,
      keywords: "nueva chat empezar",
      run: go(onNewConversation),
    });
    out.push({
      id: "act:call",
      group: "Acciones",
      title: "Llamar a Ian",
      hint: "Llamada de voz",
      icon: <Phone className="w-4 h-4" aria-hidden="true" />,
      keywords: "llamada voz hablar telefono",
      run: go(onCall),
    });
    out.push({
      id: "act:history",
      group: "Acciones",
      title: "Buscar en el historial de conversaciones",
      icon: <History className="w-4 h-4" aria-hidden="true" />,
      keywords: "historial mensajes buscar",
      run: go(onOpenHistory),
    });
    for (const t of themesOf(design)) {
      if (t.id === theme) continue;
      out.push({
        id: `act:theme:${t.id}`,
        group: "Acciones",
        title: `Cambiar el tema a ${t.name}`,
        hint: t.description,
        icon: <Palette className="w-4 h-4" aria-hidden="true" />,
        keywords: `tema color apariencia ${t.id}`,
        run: go(() => onSetAppearance(design, t.id)),
      });
    }
    for (const d of DESIGNS) {
      if (d.id === design) continue;
      out.push({
        id: `act:design:${d.id}`,
        group: "Acciones",
        title: `Cambiar el diseño a ${d.name}`,
        hint: d.description,
        icon: <Shapes className="w-4 h-4" aria-hidden="true" />,
        keywords: `diseño apariencia aspecto ${d.id}`,
        run: go(() => onSetAppearance(d.id, themeForDesignSwitch(d.id, theme, design))),
      });
    }

    // Vistas: las de a un toque y todo lo de «Más»
    const ids = [...PRIMARY_IDS, ...MORE_GROUPS.flatMap((g) => g.ids)] as string[];
    for (const id of ids) {
      const entry = NAV[id];
      if (!entry) continue;
      const Icon = navIcon(entry, design);
      out.push({
        id: `view:${id}`,
        group: "Vistas",
        title: navLabel(entry, design),
        hint: entry.target.kind === "drawer" ? "Panel" : "Página",
        icon: <Icon className="w-4 h-4" aria-hidden="true" />,
        keywords: `${entry.label} ${entry.labels?.vision || ""} ${entry.labels?.juguete || ""} ir abrir`,
        run: go(() => onNavigate(entry)),
      });
    }

    if (onPopOut) {
      for (const id of POPOUT_IDS) {
        const entry = NAV[id];
        if (!entry) continue;
        const label = navLabel(entry, design);
        out.push({
          id: `win:${id}`,
          group: "Ventanas",
          title: `Sacar ${label} a ventana`,
          hint: "Ventana flotante",
          icon: <AppWindow className="w-4 h-4" aria-hidden="true" />,
          keywords: `${entry.label} ventana flotante sacar abrir mover panel`,
          run: go(() => onPopOut(id as PopOutId)),
        });
      }
    }

    for (const role of AGENT_ROLES) {
      const p = ROLE_PROFILES[role];
      out.push({
        id: `agent:${role}`,
        group: "Agentes",
        title: p.name,
        hint: p.profession,
        icon: <Sparkles className="w-4 h-4" aria-hidden="true" />,
        keywords: `${p.profession} agente ficha`,
        run: go(() => onInspectAgent(role)),
      });
    }

    for (const c of conversations) {
      out.push({
        id: `conv:${c.session_id}`,
        group: "Conversaciones",
        title: c.title || (c.session_id === "web:local" ? "Principal" : "Conversación"),
        hint: c.session_id === activeSessionId ? "Abierta" : (c.last_message || "").slice(0, 60),
        icon: <History className="w-4 h-4" aria-hidden="true" />,
        keywords: c.last_message || "",
        run: go(() => onSelectConversation(c.session_id)),
      });
    }
    return out;
  }, [
    design, theme, conversations, activeSessionId, onClose, onNavigate, onInspectAgent,
    onSelectConversation, onNewConversation, onCall, onOpenHistory, onSetAppearance, onPopOut,
  ]);

  const results = useMemo<Cmd[]>(() => {
    const query = fold(q);
    const noteCmd = (n: NoteListItem): Cmd => ({
      id: `note:${n.path}`,
      group: "Notas",
      title: n.title || n.stem,
      hint: folderLabel(n.folder.split("/")[0] === "_ian" ? n.folder : n.folder.split("/")[0]),
      icon: <NotebookPen className="w-4 h-4" aria-hidden="true" />,
      run: () => {
        onClose();
        onOpenNote(n.path);
      },
    });
    if (!query) {
      const recentNotes = [...notes]
        .filter((n) => n.kind !== "ian")
        .sort((a, b) => (b.mtime || 0) - (a.mtime || 0))
        .slice(0, 4)
        .map(noteCmd);
      const byGroup = (g: Group, n: number) => all.filter((c) => c.group === g).slice(0, n);
      return [...byGroup("Acciones", 4), ...byGroup("Vistas", 12), ...byGroup("Agentes", 4), ...byGroup("Conversaciones", 4), ...recentNotes];
    }
    const scored = all
      .map((c) => ({ c, s: scoreText(c.title, `${c.keywords || ""} ${c.hint || ""}`, query) }))
      .filter((x) => x.s > 0);
    const noteScored = notes
      .map((n) => ({ c: noteCmd(n), s: scoreNote(n, q) * 0.9 }))
      .filter((x) => x.s > 0);
    const order: Group[] = ["Vistas", "Ventanas", "Agentes", "Acciones", "Conversaciones", "Notas"];
    return [...scored, ...noteScored]
      .sort((a, b) => order.indexOf(a.c.group) - order.indexOf(b.c.group) || b.s - a.s)
      .slice(0, 40)
      .map((x) => x.c);
  }, [q, all, notes, onClose, onOpenNote]);

  useEffect(() => setSel(0), [q]);
  useEffect(() => {
    listRef.current?.querySelector<HTMLElement>(`[data-idx="${sel}"]`)?.scrollIntoView({ block: "nearest" });
  }, [sel]);

  const total = results.length;
  const choose = (i: number) => results[i]?.run();

  // Cabeceras de grupo entre resultados (se pintan, no se seleccionan).
  const rows: Array<{ header?: Group; cmd?: Cmd; idx?: number }> = [];
  let lastGroup: Group | null = null;
  results.forEach((c, idx) => {
    if (c.group !== lastGroup) {
      rows.push({ header: c.group });
      lastGroup = c.group;
    }
    rows.push({ cmd: c, idx });
  });

  return (
    <ModalShell
      open={open}
      onClose={onClose}
      labelledBy="command-palette-label"
      panelClassName="cmdk w-full max-w-xl self-start mt-[10vh] rounded-2xl border border-line bg-popover shadow-2xl overflow-hidden"
    >
      <h2 id="command-palette-label" className="sr-only">
        Paleta de comandos
      </h2>
      <div className="cmdk__input flex items-center gap-2.5 px-4 border-b border-line">
        <Search className="w-4 h-4 text-fg-3 shrink-0" aria-hidden="true" />
        <input
          ref={inputRef}
          value={q}
          onChange={(e) => setQ(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "ArrowDown") {
              e.preventDefault();
              setSel((s) => Math.min(total - 1, s + 1));
            } else if (e.key === "ArrowUp") {
              e.preventDefault();
              setSel((s) => Math.max(0, s - 1));
            } else if (e.key === "Home") {
              e.preventDefault();
              setSel(0);
            } else if (e.key === "End") {
              e.preventDefault();
              setSel(Math.max(0, total - 1));
            } else if (e.key === "Enter") {
              e.preventDefault();
              if (total) choose(sel);
            }
          }}
          role="combobox"
          aria-expanded="true"
          aria-controls="command-palette-list"
          aria-activedescendant={total ? `cmdk-opt-${sel}` : undefined}
          aria-autocomplete="list"
          autoComplete="off"
          spellCheck={false}
          placeholder="Busca una vista, agente, nota o acción…"
          aria-label="Buscar o pedir algo"
          className="flex-1 bg-transparent py-3.5 text-[15px] text-fg placeholder:text-fg-3 focus:outline-none"
        />
        <kbd className="hidden sm:inline text-[10.5px] text-fg-3 border border-line rounded-md px-1.5 py-0.5">Esc</kbd>
      </div>
      <ul ref={listRef} id="command-palette-list" role="listbox" aria-label="Resultados" className="cmdk__list max-h-[58vh] overflow-y-auto p-1.5">
        {rows.map((r, i) =>
          r.header ? (
            <li key={`h-${r.header}-${i}`} role="presentation" className="px-3 pt-2 pb-1 text-[10.5px] uppercase tracking-[0.12em] text-fg-3">
              {r.header}
            </li>
          ) : (
            <li key={r.cmd!.id} id={`cmdk-opt-${r.idx}`} data-idx={r.idx} role="option" aria-selected={r.idx === sel}>
              <button
                type="button"
                tabIndex={-1}
                onMouseMove={() => setSel(r.idx!)}
                onClick={() => choose(r.idx!)}
                className={`cmdk__item w-full text-left rounded-xl px-3 py-2.5 flex items-center gap-3 ${r.idx === sel ? "is-sel bg-accent/12" : ""}`}
              >
                <span className="text-fg-3 shrink-0">{r.cmd!.icon}</span>
                <span className="min-w-0 flex-1">
                  <span className="block text-sm text-fg font-medium truncate">{r.cmd!.title}</span>
                  {r.cmd!.hint && <span className="block text-xs text-fg-3 truncate">{r.cmd!.hint}</span>}
                </span>
                {r.idx === sel && <CornerDownLeft className="w-3.5 h-3.5 text-fg-3 shrink-0" aria-hidden="true" />}
              </button>
            </li>
          ),
        )}
        {total === 0 && <li className="px-3 py-6 text-center text-sm text-fg-3">Nada coincide con «{q}».</li>}
      </ul>
      <div aria-live="polite" className="sr-only">
        {total} resultados
      </div>
    </ModalShell>
  );
};

export default CommandPalette;
