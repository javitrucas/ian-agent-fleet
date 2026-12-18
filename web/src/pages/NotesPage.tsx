import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { EditorView } from "@codemirror/view";
import {
  AlertTriangle, ArrowLeft, BookOpen, Bold, Check, ChevronRight, CloudOff, ExternalLink, FilePlus2, FolderClosed, Hash, Heading2, Italic,
  FolderInput, Link2, List, ListChecks, Loader2, Map as MapIcon, MessageCircle, MoreHorizontal, PanelRightClose, PanelRightOpen, Pencil, PencilLine, PenLine,
  Redo2, Search, Shield, Sparkles, Trash2, Undo2, X,
} from "lucide-react";
import type { NoteDetailResponse, NoteHistoryEntry, NoteRelationsResponse } from "../types";
import { OPEN_NOTE_EVENT, useNoteRoute } from "../utils/route";
import { folderColorVar, folderLabel, isAgentPath, noteTone, NOTE_TONE_LABEL, type NoteTone } from "../utils/notes";
import { fmtRelative, plural } from "../utils/format";
import { Button, IconButton, Segmented, SectionLabel } from "../components/ui/kit";
import { PopoutButton } from "../components/windows/popout";
import { useNotesData, scoreNote, type NoteListItem } from "../components/notes/useNotesData";
import { NoteEditor } from "../components/notes/NoteEditor";
import { NotesGraph } from "../components/notes/NotesGraph";
import { NoteSidePanel, type LinkReviewAction, type RestoreOutcome } from "../components/notes/NoteSidePanel";
import { NoteOrganizeDialog, type OrganizeMode } from "../components/notes/NoteOrganizeDialog";
import { NOTE_MOVED_EVENT, SKILLS_BLOCK_MESSAGE, isSkillsPath, postNoteAction, type NoteMovedDetail } from "../components/notes/noteActions";
import { QuickSwitcher } from "../components/notes/QuickSwitcher";
import { runEditorAction, type EditorAction } from "../components/notes/editorCommands";

type Filter = "mias" | "pedidas" | "ian" | "todas";
const FILTERS: ReadonlyArray<Filter> = ["mias", "pedidas", "ian", "todas"];
type SaveState = "idle" | "dirty" | "saving" | "saved" | "error" | "conflict";

const FILTER_KEY = "ian.notes.filter";
const PANEL_KEY = "ian.notes.panel";

interface OpenDoc {
  path: string;
  text: string;
  hash: string;
  savedText: string;
}

function isMac() {
  return typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform);
}

/** Notes Ian regenerates on his own: editing them is pointless (except "Notas de Javi"). */
function regeneratedHint(path: string): string | null {
  if (/^_ian\/(MOCs|Sistema|Miembros)\//.test(path)) {
    return path.startsWith("_ian/Miembros/")
      ? "Ian reescribe esta nota cada noche. Lo que añadas en «Notas de Javi» se conserva; el resto se regenera."
      : "Ian regenera esta nota sola: lo que cambies aquí se perderá en la próxima actualización.";
  }
  if (path.startsWith("_ian/Pistas/")) return "Pista que Ian dedujo, sin confirmar. Si la corriges aquí, Ian usa tu versión; si la borras, la olvida.";
  if (path.startsWith("_ian/Reglas/")) return "Regla de los agentes. Edítala y Ian la aplicará así; bórrala para retirarla.";
  return null;
}

function groupKey(n: NoteListItem): string {
  const parts = n.path.split("/");
  if (parts.length === 1) return "";
  if (parts[0] === "_ian" && parts.length > 2) return `_ian/${parts[1]}`;
  return parts[0];
}

const TONE_ICON: Record<NoteTone, React.ComponentType<{ className?: string }>> = { mine: PenLine, asked: MessageCircle, ian: Sparkles };

/** «Tuya · Pedida · De Ian»: icono + texto (nunca solo color) con el tono del origen. */
const OriginBadge: React.FC<{ tone: NoteTone; className?: string }> = ({ tone, className = "" }) => {
  const Icon = TONE_ICON[tone];
  return (
    <span
      className={`note-origin ${className}`}
      data-tone={tone}
      title={tone === "ian" ? "Nota agéntica: vive en la zona de Ian" : tone === "asked" ? "Nota que le pediste a Ian" : "Nota tuya"}
    >
      <Icon className="w-3 h-3" aria-hidden="true" />
      {NOTE_TONE_LABEL[tone]}
    </span>
  );
};

/** «hace 12 s» / «hace 3 min»: tiempo desde el último guardado. */
function agoShort(ms: number): string {
  const s = Math.max(0, Math.round(ms / 1000));
  if (s < 5) return "ahora";
  if (s < 60) return `hace ${s} s`;
  const m = Math.round(s / 60);
  if (m < 60) return `hace ${m} min`;
  return `hace ${Math.round(m / 60)} h`;
}

function useNow(everyMs: number, enabled: boolean): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!enabled) return;
    setNow(Date.now());
    const id = window.setInterval(() => setNow(Date.now()), everyMs);
    return () => window.clearInterval(id);
  }, [everyMs, enabled]);
  return now;
}

const NoteRow: React.FC<{ n: NoteListItem; active: boolean; onOpen: (p: string) => void; showExcerpt?: boolean; compact?: boolean }> = ({ n, active, onOpen, showExcerpt, compact }) => {
  const tone = noteTone(n.origin, n.path);
  const Icon = TONE_ICON[tone];
  return (
    <button
      type="button"
      onClick={() => onOpen(n.path)}
      aria-current={active ? "page" : undefined}
      data-tone={tone}
      style={{ "--folder": folderColorVar(n.folder.split("/").slice(0, n.folder.startsWith("_ian/") ? 2 : 1).join("/") || "(raíz)") } as React.CSSProperties}
      className={`note-row w-full text-left rounded-xl px-2.5 py-2 flex items-start gap-2.5 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70 ${
        active ? "bg-accent/14 text-fg" : "text-fg-2 hover:text-fg hover:bg-fg/[0.05]"
      }`}
    >
      <span className="note-row__ico" aria-hidden="true"><Icon className="w-3.5 h-3.5" /></span>
      <span className="flex flex-col gap-0.5 min-w-0 flex-1">
        <span className="flex items-center gap-2 min-w-0">
          {n.kind === "ian" ? <Sparkles className="note-row__spark w-3 h-3 text-ink-indigo shrink-0" aria-hidden="true" /> : null}
          <span className={`note-row__title truncate text-[13.5px] ${active ? "font-semibold" : "font-medium"}`}>{n.title || n.stem}</span>
          {n.mtime ? <span className="note-row__time ml-auto text-[10.5px] text-fg-3 shrink-0">{fmtRelative(n.mtime)}</span> : null}
        </span>
        {showExcerpt && n.excerpt && <span className="text-xs text-fg-3 line-clamp-2 leading-snug">{n.excerpt}</span>}
        {compact ? (
          <span className="sr-only">{NOTE_TONE_LABEL[tone]}</span>
        ) : (
          <span className="note-row__meta">
            <OriginBadge tone={tone} />
            <span className="note-row__folder">{n.kind === "ian" ? "_ian" : n.folder ? folderLabel(n.folder.split("/")[0]) : "Sin carpeta"}</span>
          </span>
        )}
      </span>
    </button>
  );
};

interface NotesPageProps {
  /** Dentro de una ventana flotante: la nota abierta vive en estado local (no en el hash) y los atajos solo valen con el foco dentro. */
  windowed?: boolean;
  initialPath?: string | null;
}

export const NotesPage: React.FC<NotesPageProps> = ({ windowed = false, initialPath = null }) => {
  const data = useNotesData();
  const [routePath, setRoutePath] = useNoteRoute();
  const [localPath, setLocalPath] = useState<string | null>(initialPath);
  const path = windowed ? localPath : routePath;
  const setPath = useCallback(
    (next: string | null) => (windowed ? setLocalPath(next) : setRoutePath(next)),
    [windowed, setRoutePath],
  );
  const rootRef = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    if (!windowed) return;
    const onOpen = (e: Event) => {
      const p = (e as CustomEvent<string>).detail;
      if (typeof p === "string") setLocalPath(p);
    };
    window.addEventListener(OPEN_NOTE_EVENT, onOpen);
    return () => window.removeEventListener(OPEN_NOTE_EVENT, onOpen);
  }, [windowed]);
  const [filter, setFilterState] = useState<Filter>(() => {
    const v = localStorage.getItem(FILTER_KEY) as Filter | null;
    return v && FILTERS.includes(v) ? v : "mias";
  });
  const [query, setQuery] = useState("");
  const [switcher, setSwitcher] = useState(false);
  const [panelOpen, setPanelOpen] = useState(() => localStorage.getItem(PANEL_KEY) !== "0");
  const [sheetOpen, setSheetOpen] = useState(false);
  const [mobileMap, setMobileMap] = useState(false);
  const [collapsed, setCollapsed] = useState<Record<string, boolean>>({});
  const [doc, setDoc] = useState<OpenDoc | null>(null);
  const [docError, setDocError] = useState<string | null>(null);
  const [saveState, setSaveState] = useState<SaveState>("idle");
  const [conflict, setConflict] = useState<{ raw: string; hash: string } | null>(null);
  const [relations, setRelations] = useState<NoteRelationsResponse | null>(null);
  const [history, setHistory] = useState<NoteHistoryEntry[] | null>(null);
  const [relLoading, setRelLoading] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [organize, setOrganize] = useState<OrganizeMode | null>(null);
  const [showSuggested, setShowSuggested] = useState(true);
  const [folderFilter, setFolderFilter] = useState<string | null>(null);
  const [readMode, setReadMode] = useState(false);
  const [savedAt, setSavedAt] = useState<number | null>(null);
  const [hist, setHist] = useState({ undo: false, redo: false });
  const justCreated = useRef<string | null>(null);
  const viewRef = useRef<EditorView | null>(null);
  const docRef = useRef<OpenDoc | null>(null);
  const saveTimer = useRef<number | null>(null);
  const refreshTimer = useRef<number | null>(null);
  docRef.current = doc;

  const setFilter = (f: Filter) => {
    setFilterState(f);
    localStorage.setItem(FILTER_KEY, f);
  };
  const togglePanel = () => {
    setPanelOpen((v) => {
      localStorage.setItem(PANEL_KEY, v ? "0" : "1");
      return !v;
    });
  };

  // ------------------------------------------------------------------ saving
  const save = useCallback(async (force = false): Promise<boolean> => {
    const d = docRef.current;
    if (!d || (d.text === d.savedText && !force)) return true;
    if (saveTimer.current) { window.clearTimeout(saveTimer.current); saveTimer.current = null; }
    setSaveState("saving");
    try {
      const res = await fetch("/api/notes/content", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: d.path, text: d.text, base_hash: force ? "" : d.hash }),
      });
      if (!res.ok) throw new Error(String(res.status));
      const out = await res.json();
      if (out.status === "conflict") {
        setConflict({ raw: out.raw, hash: out.hash });
        setSaveState("conflict");
        return false;
      }
      setDoc((cur) => (cur && cur.path === d.path ? { ...cur, hash: out.hash || cur.hash, savedText: d.text } : cur));
      setConflict(null);
      setSaveState("saved");
      setSavedAt(Date.now());
      if (refreshTimer.current) window.clearTimeout(refreshTimer.current);
      refreshTimer.current = window.setTimeout(() => void data.refresh(), 2500);
      return true;
    } catch {
      setSaveState("error");
      return false;
    }
  }, [data]);

  const onChange = useCallback((text: string) => {
    setDoc((cur) => (cur ? { ...cur, text } : cur));
    setSaveState((s) => (s === "conflict" ? s : "dirty"));
  }, []);

  useEffect(() => {
    if (!doc || doc.text === doc.savedText || saveState === "conflict") return;
    if (saveTimer.current) window.clearTimeout(saveTimer.current);
    saveTimer.current = window.setTimeout(() => void save(), 900);
    return () => { if (saveTimer.current) window.clearTimeout(saveTimer.current); };
  }, [doc, save, saveState]);

  // Never lose typing: save before leaving the page or the tab.
  useEffect(() => {
    const onHide = () => {
      const d = docRef.current;
      if (d && d.text !== d.savedText) {
        const body = JSON.stringify({ path: d.path, text: d.text, base_hash: d.hash });
        void fetch("/api/notes/content", { method: "PUT", headers: { "Content-Type": "application/json" }, body, keepalive: true });
      }
    };
    const onVis = () => { if (document.visibilityState === "hidden") onHide(); };
    window.addEventListener("pagehide", onHide);
    document.addEventListener("visibilitychange", onVis);
    return () => { window.removeEventListener("pagehide", onHide); document.removeEventListener("visibilitychange", onVis); onHide(); };
  }, []);

  // ------------------------------------------------------------------ loading a note
  const loadRelations = useCallback(async (p: string) => {
    setRelLoading(true);
    try {
      const [r, h] = await Promise.all([
        fetch(`/api/notes/relations?path=${encodeURIComponent(p)}`).then((x) => (x.ok ? x.json() : null)),
        fetch(`/api/notes/history?path=${encodeURIComponent(p)}`).then((x) => (x.ok ? x.json() : null)),
      ]);
      if (docRef.current?.path === p) {
        setRelations(r);
        setHistory(h?.history || null);
      }
    } finally {
      setRelLoading(false);
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      const prev = docRef.current;
      if (prev && prev.path !== path && prev.text !== prev.savedText) await save();
      if (!path) { setDoc(null); setRelations(null); setHistory(null); return; }
      if (prev?.path === path) return;
      setDocError(null);
      setConflict(null);
      setSaveState("idle");
      setSavedAt(null);
      setMenuOpen(false);
      setConfirmDelete(false);
      try {
        const res = await fetch(`/api/notes/content?path=${encodeURIComponent(path)}`);
        if (!res.ok) throw new Error(res.status === 404 ? "Esta nota ya no existe." : "No se ha podido abrir la nota.");
        const note: NoteDetailResponse = await res.json();
        if (cancelled) return;
        const raw = note.raw ?? note.content;
        setDoc({ path: note.path, text: raw, hash: note.hash || "", savedText: raw });
        setRelations(null);
        setHistory(null);
        void loadRelations(note.path);
      } catch (e) {
        if (!cancelled) { setDoc(null); setDocError((e as Error).message); }
      }
    })();
    return () => { cancelled = true; };
  }, [path, save, loadRelations]);

  // ------------------------------------------------------------------ actions
  const createNote = useCallback(async (title: string, folder = "00_Inbox") => {
    const res = await fetch("/api/notes", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ title, folder }) });
    if (!res.ok) return;
    const out = await res.json();
    await data.refresh();
    justCreated.current = out.path;
    setReadMode(false);
    setPath(out.path);
  }, [data, setPath]);

  const openLink = useCallback((target: string) => {
    const hit = data.resolve(target);
    if (hit) setPath(hit);
    else void createNote(target.split("#")[0].trim(), doc?.path.split("/")[0] && !doc.path.startsWith("_ian/") ? doc.path.split("/")[0] : "00_Inbox");
  }, [data, setPath, createNote, doc]);

  const review = useCallback(async (target: string, action: LinkReviewAction) => {
    if (!doc) return;
    await save();
    await fetch("/api/notes/links/review", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ source: doc.path, target, action }) });
    // The note itself may have gained a link: reload its text.
    const res = await fetch(`/api/notes/content?path=${encodeURIComponent(doc.path)}`);
    if (res.ok) {
      const note: NoteDetailResponse = await res.json();
      const raw = note.raw ?? note.content;
      setDoc((cur) => (cur && cur.path === note.path ? { ...cur, text: raw, savedText: raw, hash: note.hash || cur.hash } : cur));
    }
    void loadRelations(doc.path);
    void data.refresh();
  }, [doc, save, loadRelations, data]);

  const deleteNote = useCallback(async () => {
    if (!doc) return;
    const res = await fetch(`/api/notes/content?path=${encodeURIComponent(doc.path)}`, { method: "DELETE" });
    if (res.ok) {
      setDoc(null);
      setPath(null);
      void data.refresh();
    }
  }, [doc, setPath, data]);

  /** La nota abierta cambió de ruta (renombrada/movida aquí o en otra ventana): sigue abierta con su nueva ruta. */
  const followMove = useCallback((from: string, to: string) => {
    const d = docRef.current;
    if (d && d.path === from) {
      docRef.current = { ...d, path: to };
      setDoc((cur) => (cur && cur.path === from ? { ...cur, path: to } : cur));
      setPath(to);
      void loadRelations(to);
    }
    void data.refresh();
  }, [setPath, loadRelations, data]);

  useEffect(() => {
    const onMoved = (e: Event) => {
      const { from, to } = (e as CustomEvent<NoteMovedDetail>).detail || ({} as NoteMovedDetail);
      if (from && to) followMove(from, to);
    };
    window.addEventListener(NOTE_MOVED_EVENT, onMoved);
    return () => window.removeEventListener(NOTE_MOVED_EVENT, onMoved);
  }, [followMove]);

  const organizeNote = useCallback(async (mode: OrganizeMode, value: string): Promise<string | null> => {
    const d = docRef.current;
    if (!d) return "La nota ya no está abierta.";
    if (d.text !== d.savedText && !(await save())) return "No se pudo guardar tu texto actual antes de continuar. Inténtalo de nuevo.";
    const res = await postNoteAction<{ status?: string; new_path?: string }>(
      mode === "rename" ? "/api/notes/rename" : "/api/notes/move",
      mode === "rename" ? { path: d.path, new_title: value } : { path: d.path, folder: value },
    );
    if (!res.ok) {
      if (res.status === 409) {
        return mode === "rename"
          ? "Ya hay una nota con ese nombre en esta carpeta. Elige otro nombre."
          : "Ya hay una nota con el mismo nombre en la carpeta de destino. Renómbrala antes de moverla o elige otra carpeta.";
      }
      return res.message;
    }
    const to = res.data.new_path;
    if (!to) return "El servidor no devolvió la nueva ruta de la nota.";
    followMove(d.path, to);
    window.dispatchEvent(new CustomEvent<NoteMovedDetail>(NOTE_MOVED_EVENT, { detail: { from: d.path, to } }));
    setOrganize(null);
    return null;
  }, [save, followMove]);

  const restoreVersion = useCallback(async (sha: string): Promise<RestoreOutcome> => {
    const d = docRef.current;
    if (!d) return { ok: false, message: "La nota ya no está abierta." };
    if (d.text !== d.savedText && !(await save())) {
      return { ok: false, message: "No se pudo guardar tu texto actual; no se restaura para no perderlo." };
    }
    const res = await postNoteAction<{ status?: string; raw?: string; hash?: string }>("/api/notes/restore", { path: d.path, commit: sha });
    if (!res.ok) return { ok: false, message: res.message };
    if (res.data.status === "noop") return { ok: true, message: "Esa versión es idéntica a la actual: no hay nada que restaurar." };
    let raw = res.data.raw;
    let hash = res.data.hash || "";
    if (typeof raw !== "string") {
      const again = await fetch(`/api/notes/content?path=${encodeURIComponent(d.path)}`);
      if (again.ok) {
        const note: NoteDetailResponse = await again.json();
        raw = note.raw ?? note.content;
        hash = note.hash || hash;
      }
    }
    if (typeof raw === "string") {
      const text = raw;
      setDoc((cur) => (cur && cur.path === d.path ? { ...cur, text, savedText: text, hash: hash || cur.hash } : cur));
    }
    setConflict(null);
    setSaveState("idle");
    void loadRelations(d.path);
    void data.refresh();
    return { ok: true, message: "Versión restaurada. Tu texto anterior sigue en el historial." };
  }, [save, loadRelations, data]);

  const jumpToLine = useCallback((line: number) => {
    const v = viewRef.current;
    if (!v) return;
    const l = v.state.doc.line(Math.min(line, v.state.doc.lines));
    v.dispatch({ selection: { anchor: l.from }, scrollIntoView: true });
    v.focus();
    setSheetOpen(false);
  }, []);

  // ⌘K / Ctrl+K quick switcher, ⌘S save now.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (windowed && !rootRef.current?.contains(document.activeElement)) return;
      const mod = e.metaKey || e.ctrlKey;
      if (mod && e.key.toLowerCase() === "k") { e.preventDefault(); setSwitcher(true); }
      else if (mod && e.key.toLowerCase() === "s") { e.preventDefault(); void save(); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [save, windowed]);

  // ------------------------------------------------------------------ derived
  const counts = useMemo(() => ({
    mias: data.notes.filter((n) => n.kind === "personal").length,
    pedidas: data.notes.filter((n) => n.kind === "personal" && n.origin === "pedido").length,
    ian: data.notes.filter((n) => n.kind === "ian").length,
    todas: data.notes.length,
  }), [data.notes]);

  const visible = useMemo(
    () => data.notes.filter((n) => {
      if (filter === "todas") return true;
      if (filter === "ian") return n.kind === "ian";
      if (filter === "pedidas") return n.kind === "personal" && n.origin === "pedido";
      return n.kind === "personal";
    }),
    [data.notes, filter],
  );
  // Carpetas del filtro de origen actual (chips de carpeta); la que ya no exista se ignora.
  const folderChips = useMemo(() => {
    const m = new Map<string, number>();
    for (const n of visible) m.set(groupKey(n), (m.get(groupKey(n)) || 0) + 1);
    return [...m.entries()].sort(([a], [b]) => (a.startsWith("_ian") ? 1 : 0) - (b.startsWith("_ian") ? 1 : 0) || a.localeCompare(b, "es"));
  }, [visible]);
  const activeFolder = folderFilter !== null && folderChips.some(([k]) => k === folderFilter) ? folderFilter : null;
  const listed = useMemo(() => (activeFolder === null ? visible : visible.filter((n) => groupKey(n) === activeFolder)), [visible, activeFolder]);

  const mapData = useMemo(() => {
    const visiblePaths = new Set(visible.map((note) => note.path));
    return {
      nodes: data.nodes.filter((node) => visiblePaths.has(node.id)),
      edges: data.edges.filter((edge) =>
        visiblePaths.has(edge.source) && visiblePaths.has(edge.target)
        && (showSuggested || edge.kind !== "agente"),
      ),
    };
  }, [data.nodes, data.edges, visible, showSuggested]);

  const searchResults = useMemo(() => {
    const q = query.trim();
    if (!q) return null;
    if (q.startsWith("#")) {
      const t = q.slice(1).toLowerCase();
      return listed.filter((n) => n.tags.some((x) => x.toLowerCase().startsWith(t)));
    }
    return listed.map((n) => ({ n, s: scoreNote(n, q) })).filter((x) => x.s > 0).sort((a, b) => b.s - a.s).map((x) => x.n);
  }, [query, listed]);

  const groups = useMemo(() => {
    const m = new Map<string, NoteListItem[]>();
    for (const n of listed) {
      const k = groupKey(n);
      m.set(k, [...(m.get(k) || []), n]);
    }
    return [...m.entries()]
      .map(([k, list]) => [k, list.sort((a, b) => (a.title || a.stem).localeCompare(b.title || b.stem, "es"))] as const)
      .sort(([a], [b]) => (a.startsWith("_ian") ? 1 : 0) - (b.startsWith("_ian") ? 1 : 0) || a.localeCompare(b, "es"));
  }, [listed]);

  const recent = useMemo(() => [...listed].sort((a, b) => (b.mtime || 0) - (a.mtime || 0)).slice(0, 5), [listed]);
  const topTags = useMemo(() => {
    const c = new Map<string, number>();
    for (const n of listed) for (const t of n.tags) c.set(t, (c.get(t) || 0) + 1);
    return [...c.entries()].sort((a, b) => b[1] - a[1]).slice(0, 14);
  }, [listed]);

  const highlight = useMemo(() => (searchResults ? new Set(searchResults.map((n) => n.path)) : null), [searchResults]);
  const titles = useMemo(() => data.notes.map((n) => n.stem), [data.notes]);
  const tagList = useMemo(() => data.tags.map((t) => t.tag), [data.tags]);
  const current = doc ? data.byPath.get(doc.path) : undefined;
  const hint = doc ? regeneratedHint(doc.path) : null;
  const skillsLocked = !!doc && isSkillsPath(doc.path);
  const tone: NoteTone = doc ? noteTone(current?.origin, doc.path) : "mine";
  const inIanZone = !!doc && (tone === "ian" || isAgentPath(doc.path));
  const obsidianUrl = doc && data.obsidianVault
    ? `obsidian://open?vault=${encodeURIComponent(data.obsidianVault)}&file=${encodeURIComponent(doc.path.replace(/\.md$/i, ""))}`
    : null;

  // ------------------------------------------------------------------ pieces
  const sidebar = (
    <div className="notes-side h-full flex flex-col min-h-0">
      <div className="notes-side__head px-4 pt-4 pb-3 space-y-3 shrink-0">
        <div className="flex items-center justify-between gap-2">
          <h1 className="font-display text-2xl text-fg leading-none max-md:sr-only">Notas</h1>
          <div className="flex items-center gap-1">
            <PopoutButton id="notes" />
            <IconButton label={`Ir a una nota (${isMac() ? "⌘" : "Ctrl"}+K)`} onClick={() => setSwitcher(true)}>
              <Search className="w-4 h-4" aria-hidden="true" />
            </IconButton>
            <IconButton label="Nueva nota" onClick={() => void createNote("Nota nueva")}>
              <FilePlus2 className="w-4 h-4" aria-hidden="true" />
            </IconButton>
          </div>
        </div>
        <label className="relative block">
          <Search className="w-3.5 h-3.5 text-fg-3 absolute left-3 top-1/2 -translate-y-1/2" aria-hidden="true" />
          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Buscar o #etiqueta"
            aria-label="Buscar en las notas"
            className="w-full rounded-xl border border-line bg-surface pl-8 pr-3 py-2 text-sm text-fg placeholder:text-fg-3 focus:outline-none focus:border-accent/50 focus:ring-2 focus:ring-accent/20"
          />
        </label>
        <div role="tablist" aria-label="Qué notas ver" className="notes-chips">
          {([
            { id: "mias", label: "Personales", count: counts.mias },
            { id: "pedidas", label: "Pedidas", count: counts.pedidas },
            { id: "ian", label: "Agénticas", count: counts.ian },
            { id: "todas", label: "Todas" },
          ] as Array<{ id: Filter; label: string; count?: number }>).map((o) => (
            <button
              key={o.id}
              type="button"
              role="tab"
              aria-selected={filter === o.id}
              onClick={() => setFilter(o.id)}
              className="notes-chip pressable"
            >
              {o.label}
              {typeof o.count === "number" && <span className="font-mono-tabular notes-chip__n">{o.count}</span>}
            </button>
          ))}
        </div>
        {folderChips.length > 1 && (
          <div role="group" aria-label="Filtrar por carpeta" className="notes-chips notes-folder-chips">
            <button type="button" aria-pressed={activeFolder === null} onClick={() => setFolderFilter(null)} className="notes-chip notes-chip--folder pressable">
              Todas las carpetas
            </button>
            {folderChips.map(([k, n]) => (
              <button
                key={k || "raiz"}
                type="button"
                aria-pressed={activeFolder === k}
                onClick={() => setFolderFilter(activeFolder === k ? null : k)}
                style={{ "--folder": folderColorVar(k || "(raíz)") } as React.CSSProperties}
                className="notes-chip notes-chip--folder pressable"
              >
                <span className="notes-chip__dot" aria-hidden="true" />
                {k ? folderLabel(k) : "Sin carpeta"}
                <span className="font-mono-tabular notes-chip__n">{n}</span>
              </button>
            ))}
          </div>
        )}
      </div>

      <div className="notes-side__list flex-1 min-h-0 overflow-y-auto px-2 pb-6 space-y-4">
        {data.error && (
          <p className="mx-2 rounded-xl border border-rose-400/30 bg-rose-500/10 px-3 py-2 text-xs text-ink-rose flex items-center gap-2">
            <CloudOff className="w-3.5 h-3.5" aria-hidden="true" /> {data.error}
          </p>
        )}
        {data.loading && !data.notes.length && (
          <p className="px-3 py-6 text-xs text-fg-3 flex items-center gap-2"><Loader2 className="w-3.5 h-3.5 animate-spin" aria-hidden="true" /> Cargando notas…</p>
        )}

        {searchResults ? (
          <section className="space-y-0.5">
            <div className="px-2.5 pb-1"><SectionLabel right={plural(searchResults.length, "nota", "notas")}>Resultados</SectionLabel></div>
            {searchResults.map((n) => <NoteRow key={n.path} n={n} active={n.path === path} onOpen={setPath} showExcerpt />)}
            {!searchResults.length && (
              <div className="px-3 py-4 text-xs text-fg-3 space-y-2">
                <p>Nada con «{query}».</p>
                {!query.startsWith("#") && <Button size="sm" icon={FilePlus2} onClick={() => void createNote(query.trim())}>Crear «{query.trim()}»</Button>}
              </div>
            )}
          </section>
        ) : (
          <>
            {recent.length > 0 && (
              <section className="space-y-0.5">
                <div className="px-2.5 pb-1"><SectionLabel>Recientes</SectionLabel></div>
                {recent.map((n) => <NoteRow key={n.path} n={n} active={n.path === path} onOpen={setPath} />)}
              </section>
            )}
            <section className="space-y-0.5">
              <div className="px-2.5 pb-1"><SectionLabel>Carpetas</SectionLabel></div>
              {groups.map(([key, list]) => {
                const open = collapsed[key] === undefined ? list.some((n) => n.path === path) || groups.length <= 4 : !collapsed[key];
                return (
                  <div key={key || "raiz"}>
                    <button
                      type="button"
                      onClick={() => setCollapsed((c) => ({ ...c, [key]: open }))}
                      aria-expanded={open}
                      style={{ "--folder": folderColorVar(key || "(raíz)") } as React.CSSProperties}
                      className="notes-folder w-full flex items-center gap-2 rounded-xl px-2.5 py-1.5 text-[13px] text-fg-2 hover:text-fg hover:bg-fg/[0.05]"
                    >
                      <ChevronRight className={`w-3.5 h-3.5 text-fg-3 transition-transform ${open ? "rotate-90" : ""}`} aria-hidden="true" />
                      {key.startsWith("_ian") ? <Sparkles className="w-3.5 h-3.5 text-ink-indigo" aria-hidden="true" /> : <FolderClosed className="w-3.5 h-3.5 text-fg-3" aria-hidden="true" />}
                      <span className="notes-folder__dot" aria-hidden="true" />
                      <span className="truncate">{key ? folderLabel(key) : "Sin carpeta"}</span>
                      <span className="ml-auto font-mono-tabular text-[10.5px] text-fg-3">{list.length}</span>
                    </button>
                    {open && <div className="notes-folder__list ml-4 pl-2 border-l border-line space-y-0.5">{list.map((n) => <NoteRow key={n.path} n={n} active={n.path === path} onOpen={setPath} compact />)}</div>}
                  </div>
                );
              })}
            </section>
            {topTags.length > 0 && (
              <section className="px-2.5 space-y-2">
                <SectionLabel>Etiquetas</SectionLabel>
                <div className="flex flex-wrap gap-1.5">
                  {topTags.map(([t, c]) => (
                    <button key={t} type="button" onClick={() => setQuery(`#${t}`)}
                      className="notes-tag pressable rounded-full border border-line px-2.5 py-1 text-xs text-fg-2 hover:text-fg hover:border-line-strong">
                      #{t} <span className="text-fg-3">{c}</span>
                    </button>
                  ))}
                </div>
              </section>
            )}
          </>
        )}
      </div>
    </div>
  );

  const now = useNow(10_000, saveState === "saved");
  const saveBadge = (() => {
    const base = "inline-flex items-center gap-1.5 text-xs";
    switch (saveState) {
      case "saving": return <span className={`${base} text-fg-3`}><Loader2 className="w-3 h-3 animate-spin" aria-hidden="true" />Guardando…</span>;
      case "dirty": return <span className={`${base} text-fg-3`}>Sin guardar</span>;
      case "saved": return <span className={`${base} text-fg-3`}><Check className="w-3 h-3" aria-hidden="true" />Guardado{savedAt ? ` · ${agoShort(now - savedAt)}` : ""}</span>;
      case "error": return <button type="button" onClick={() => void save()} className={`${base} text-ink-rose hover:underline`}><CloudOff className="w-3 h-3" aria-hidden="true" />No se pudo guardar · reintentar</button>;
      default: return null;
    }
  })();

  const map = (
    <div className="notes-map relative h-full w-full">
      <NotesGraph
        nodes={mapData.nodes}
        edges={mapData.edges}
        highlight={highlight}
        onOpen={setPath}
        className="absolute inset-0"
      />
      <div className="absolute left-4 max-md:left-16 top-4 right-4 flex flex-wrap items-start justify-between gap-3 pointer-events-none">
        <div className="notes-map-head pointer-events-auto rounded-2xl border border-line bg-popover/90 backdrop-blur px-4 py-3 shadow-lg max-w-sm">
          <p className="font-display text-lg text-fg leading-tight">Mapa de tus notas</p>
          <p className="text-xs text-fg-2 mt-0.5">
            {plural(mapData.nodes.length, "nota", "notas")} · {plural(mapData.edges.length, "enlace", "enlaces")}.
            Pasa por encima para ver sus vecinas; pulsa para abrirla.
          </p>
        </div>
        <div className="pointer-events-auto flex flex-wrap gap-1.5">
          <button type="button" aria-pressed={showSuggested} onClick={() => setShowSuggested((v) => !v)}
            className={`notes-map-toggle pressable rounded-full border px-3 py-1.5 text-xs inline-flex items-center gap-1.5 bg-popover/90 backdrop-blur ${showSuggested ? "border-ian/50 text-fg" : "border-line text-fg-3"}`}>
            <svg width="16" height="6" aria-hidden="true"><line x1="1" y1="3" x2="15" y2="3" stroke="var(--ink-indigo)" strokeWidth="2" strokeDasharray="3 3" /></svg>
            Sugeridas por Ian
          </button>
        </div>
      </div>
    </div>
  );

  const header = doc && (
    <div className="notes-head shrink-0 border-b border-line px-3 sm:px-5 py-2.5 flex items-center gap-2">
      <IconButton label="Volver a la lista" className="md:hidden" onClick={() => setPath(null)}>
        <ArrowLeft className="w-4 h-4" aria-hidden="true" />
      </IconButton>
      <div className="min-w-0 flex-1">
        <p className="text-xs text-fg-3 truncate flex items-center gap-1.5">
          {current?.kind === "ian" && <span className="notes-head__agentic inline-flex items-center gap-1 rounded-full bg-ian/12 text-ink-indigo px-2 py-0.5 text-[10.5px] font-medium"><Sparkles className="w-3 h-3" aria-hidden="true" />Agéntica</span>}
          <OriginBadge tone={tone} className="notes-head__origin" />
          <span className="truncate">{doc.path.split("/").slice(0, -1).map((p) => folderLabel(p)).join(" › ") || "Sin carpeta"}</span>
        </p>
      </div>
      <div className="hidden sm:block">{saveBadge}</div>
      {obsidianUrl && (
        <a href={obsidianUrl} className="hidden sm:inline-flex pressable min-h-[36px] items-center gap-1.5 rounded-xl px-2.5 text-xs text-fg-2 hover:text-fg hover:bg-fg/[0.06]" title="Abrir esta nota en la app de Obsidian">
          <ExternalLink className="w-3.5 h-3.5" aria-hidden="true" /> Obsidian
        </a>
      )}
      <div className="relative">
        <IconButton label="Más acciones" aria-expanded={menuOpen} onClick={() => { setMenuOpen((v) => !v); setConfirmDelete(false); }}>
          <MoreHorizontal className="w-4 h-4" aria-hidden="true" />
        </IconButton>
        {menuOpen && (
          <div role="menu" className="absolute right-0 top-11 z-30 w-56 rounded-2xl border border-line bg-popover p-1.5 shadow-2xl">
            {obsidianUrl && (
              <a role="menuitem" href={obsidianUrl} className="sm:hidden flex items-center gap-2 rounded-xl px-3 py-2 text-sm text-fg hover:bg-fg/[0.06]">
                <ExternalLink className="w-4 h-4" aria-hidden="true" /> Abrir en Obsidian
              </a>
            )}
            <button role="menuitem" type="button" onClick={() => { setMenuOpen(false); setPath(null); }} className="w-full flex items-center gap-2 rounded-xl px-3 py-2 text-sm text-fg hover:bg-fg/[0.06]">
              <MapIcon className="w-4 h-4" aria-hidden="true" /> Ver el mapa
            </button>
            <button role="menuitem" type="button" disabled={skillsLocked} onClick={() => { setMenuOpen(false); setOrganize("rename"); }} className="note-menu-item w-full flex items-center gap-2 rounded-xl px-3 py-2 text-sm text-fg hover:bg-fg/[0.06] disabled:opacity-45 disabled:pointer-events-none">
              <PencilLine className="w-4 h-4" aria-hidden="true" /> Renombrar…
            </button>
            <button role="menuitem" type="button" disabled={skillsLocked} onClick={() => { setMenuOpen(false); setOrganize("move"); }} className="note-menu-item w-full flex items-center gap-2 rounded-xl px-3 py-2 text-sm text-fg hover:bg-fg/[0.06] disabled:opacity-45 disabled:pointer-events-none">
              <FolderInput className="w-4 h-4" aria-hidden="true" /> Mover a carpeta…
            </button>
            {skillsLocked && <p className="note-menu-note px-3 pb-1.5 text-[11.5px] leading-snug text-fg-3">{SKILLS_BLOCK_MESSAGE}</p>}
            {!confirmDelete ? (
              <button role="menuitem" type="button" onClick={() => setConfirmDelete(true)} className="w-full flex items-center gap-2 rounded-xl px-3 py-2 text-sm text-ink-rose hover:bg-rose-500/10">
                <Trash2 className="w-4 h-4" aria-hidden="true" /> Borrar nota
              </button>
            ) : (
              <div className="rounded-xl bg-rose-500/10 p-2.5 space-y-2">
                <p className="text-xs text-fg-2">Se mueve a la papelera del vault (<code>.trash</code>); se puede recuperar.</p>
                <div className="flex gap-1.5">
                  <Button size="sm" variant="danger" onClick={() => void deleteNote()}>Borrar</Button>
                  <Button size="sm" variant="ghost" onClick={() => setConfirmDelete(false)}>Cancelar</Button>
                </div>
              </div>
            )}
          </div>
        )}
      </div>
      <span className="hidden lg:contents">
        <IconButton label={panelOpen ? "Ocultar conexiones" : "Mostrar conexiones"} onClick={togglePanel}>
          {panelOpen ? <PanelRightClose className="w-4 h-4" aria-hidden="true" /> : <PanelRightOpen className="w-4 h-4" aria-hidden="true" />}
        </IconButton>
      </span>
      <Button size="sm" className="lg:hidden" onClick={() => setSheetOpen(true)}>Conexiones</Button>
    </div>
  );

  const editor = doc && (
    <div className="flex-1 min-h-0 flex flex-col">
      {conflict && (
        <div role="alert" className="mx-3 sm:mx-5 mt-3 rounded-2xl border border-amber-400/40 bg-amber-500/10 px-4 py-3 text-sm text-fg space-y-2">
          <p className="flex items-center gap-2 font-medium"><AlertTriangle className="w-4 h-4 text-ink-amber" aria-hidden="true" />Esta nota ha cambiado fuera (Obsidian) mientras la editabas.</p>
          <p className="text-xs text-fg-2">Elige con qué versión te quedas. La otra sigue en el historial del vault.</p>
          <div className="flex flex-wrap gap-2">
            <Button size="sm" onClick={() => { setDoc((d) => (d ? { ...d, text: conflict.raw, savedText: conflict.raw, hash: conflict.hash } : d)); setConflict(null); setSaveState("idle"); }}>
              Usar la de Obsidian
            </Button>
            <Button size="sm" variant="primary" onClick={() => void save(true)}>Quedarme con la mía</Button>
          </div>
        </div>
      )}
      {inIanZone && (
        <div role="note" className="note-zone mx-3 sm:mx-5 mt-3 rounded-xl bg-ian/[0.08] border border-ian/25 px-3 py-2 text-xs text-fg-2 flex items-start gap-2">
          <Shield className="w-3.5 h-3.5 text-ink-indigo mt-0.5 shrink-0" aria-hidden="true" />
          <p>
            <strong className="font-semibold text-fg">Zona automática de Ian.</strong>{" "}
            {hint ?? "Esta nota vive en «_ian» y Ian la mantiene solo. Puedes leerla; si la editas, es posible que cambie después."}
          </p>
        </div>
      )}
      <div role="toolbar" aria-label="Edición de la nota" className="note-toolbar mx-3 sm:mx-5 mt-2 flex items-center gap-1 overflow-x-auto">
        {!readMode && (
          <>
            {([
              ["undo", "Deshacer (⌘/Ctrl+Z)", Undo2, !hist.undo],
              ["redo", "Rehacer (⇧⌘/Ctrl+Z)", Redo2, !hist.redo],
            ] as Array<[EditorAction, string, React.ComponentType<{ className?: string }>, boolean]>).map(([a, label, Icon, off]) => (
              <button key={a} type="button" aria-label={label} title={label} disabled={off} onClick={() => runEditorAction(viewRef.current, a)} className="note-tb pressable">
                <Icon className="w-4 h-4" aria-hidden="true" />
              </button>
            ))}
            <span className="note-tb__sep" aria-hidden="true" />
            {([
              ["bold", "Negrita", Bold],
              ["italic", "Cursiva", Italic],
              ["heading", "Título", Heading2],
              ["list", "Lista", List],
              ["task", "Tarea", ListChecks],
              ["link", "Enlazar otra nota [[…]]", Link2],
              ["tag", "Etiqueta #", Hash],
            ] as Array<[EditorAction, string, React.ComponentType<{ className?: string }>]>).map(([a, label, Icon]) => (
              <button key={a} type="button" aria-label={label} title={label} onClick={() => runEditorAction(viewRef.current, a)} className="note-tb pressable">
                <Icon className="w-4 h-4" aria-hidden="true" />
              </button>
            ))}
          </>
        )}
        <span className="note-toolbar__mode ml-auto shrink-0">
          <Segmented<"editar" | "leer">
            label="Modo de la nota"
            size="sm"
            value={readMode ? "leer" : "editar"}
            onChange={(v) => setReadMode(v === "leer")}
            options={[{ id: "editar", label: "Editar", icon: Pencil }, { id: "leer", label: "Leer", icon: BookOpen }]}
          />
        </span>
      </div>
      <div className="note-canvas flex-1 min-h-0">
        <NoteEditor
          docKey={doc.path}
          value={doc.text}
          onChange={onChange}
          onOpenLink={openLink}
          noteTitles={titles}
          tags={tagList}
          viewRef={viewRef}
          readOnly={readMode}
          autoFocus={justCreated.current === doc.path}
          onHistoryState={(h) => setHist((cur) => (cur.undo === h.undo && cur.redo === h.redo ? cur : h))}
        />
      </div>
      <div className="sm:hidden px-4 py-1.5 border-t border-line">{saveBadge}</div>
    </div>
  );

  const side = doc && (
    <NoteSidePanel
      path={doc.path}
      text={doc.text}
      relations={relations}
      history={history}
      loading={relLoading}
      nodes={data.nodes}
      edges={data.edges}
      showIan={filter !== "mias"}
      onOpen={(p) => { setSheetOpen(false); setPath(p); }}
      onReview={review}
      onJumpToLine={jumpToLine}
      onRestore={restoreVersion}
      restoreBlockedReason={skillsLocked ? SKILLS_BLOCK_MESSAGE : null}
      inIanZone={inIanZone}
    />
  );

  return (
    <div ref={rootRef} className="notes-root relative z-10 flex-1 min-h-0 flex overflow-hidden" data-windowed={windowed ? "true" : undefined}>
      {/* Left: navigation (full width on phones when no note is open) */}
      <aside aria-label="Lista de notas" className={`notes-col notes-col--list ${doc || docError || mobileMap ? "hidden md:flex" : "flex"} w-full md:w-72 lg:w-80 shrink-0 border-r border-line flex-col min-h-0`}>
        <div className="md:hidden px-4 pt-2"><Segmented label="Vista" size="sm" value={mobileMap ? "mapa" : "lista"} onChange={(v) => setMobileMap(v === "mapa")} options={[{ id: "lista", label: "Lista" }, { id: "mapa", label: "Mapa" }]} /></div>
        {sidebar}
      </aside>

      {/* Centre: the note, or the map */}
      <section aria-label={doc ? "Nota" : "Mapa de notas"} className={`notes-col notes-col--note ${doc || docError || mobileMap ? "flex" : "hidden md:flex"} flex-1 min-w-0 flex-col min-h-0`} data-tone={doc ? tone : undefined}>
        {doc ? (
          <>
            {header}
            {editor}
          </>
        ) : docError ? (
          <div className="flex-1 flex flex-col items-center justify-center gap-3 text-center px-6">
            <p className="text-sm text-fg-2">{docError}</p>
            <Button onClick={() => setPath(null)}>Volver a las notas</Button>
          </div>
        ) : (
          <div className="flex-1 min-h-0 relative">
            {mobileMap && <div className="md:hidden absolute left-3 top-3 z-10"><IconButton label="Volver a la lista" onClick={() => setMobileMap(false)}><X className="w-4 h-4" aria-hidden="true" /></IconButton></div>}
            {map}
          </div>
        )}
      </section>

      {/* Right: connections, local graph, outline (desktop) */}
      {doc && panelOpen && <aside aria-label="Conexiones de la nota" className="notes-col notes-col--side hidden lg:flex w-80 shrink-0 border-l border-line flex-col min-h-0">{side}</aside>}

      {/* Phones and tablets: the same panel as a bottom sheet */}
      {doc && sheetOpen && (
        <div className="lg:hidden fixed inset-0 z-[49]" role="dialog" aria-modal="true" aria-label="Conexiones de la nota">
          <button type="button" aria-label="Cerrar" onClick={() => setSheetOpen(false)} className="absolute inset-0 bg-black/45" />
          <div className="notes-sheet absolute inset-x-0 bottom-0 h-[78vh] rounded-t-3xl border-t border-line bg-canvas shadow-2xl flex flex-col pb-[var(--sab)]">
            <div className="mx-auto mt-2 mb-1 h-1 w-10 rounded-full bg-fg/20" aria-hidden="true" />
            <div className="flex-1 min-h-0">{side}</div>
          </div>
        </div>
      )}

      <NoteOrganizeDialog mode={organize} path={doc?.path ?? ""} folders={data.folders} onClose={() => setOrganize(null)} onSubmit={organizeNote} />
      <QuickSwitcher open={switcher} notes={data.notes} onClose={() => setSwitcher(false)} onOpen={setPath} onCreate={(t) => void createNote(t)} />
    </div>
  );
};

export default NotesPage;
