import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { NoteGraphEdge, NoteGraphNode, NoteMetaItem } from "../../types";
import { noteKind, type NoteKind } from "../../utils/notes";

export interface NoteListItem extends NoteMetaItem {
  kind: NoteKind;
  stem: string;
  folder: string;
}

export interface NotesData {
  notes: NoteListItem[];
  nodes: NoteGraphNode[];
  edges: NoteGraphEdge[];
  tags: Array<{ tag: string; count: number }>;
  obsidianVault: string;
  /** Carpetas existentes del vault (para «Mover a carpeta»). */
  folders: string[];
  loading: boolean;
  error: string | null;
  refresh: () => Promise<void>;
  byPath: Map<string, NoteListItem>;
  /** Resolve an Obsidian `[[target]]` (stem, title, alias or path) to a note path. */
  resolve: (target: string) => string | null;
}

export function stemOf(path: string): string {
  return (path.split("/").pop() || path).replace(/\.md$/i, "");
}

export function folderOf(path: string): string {
  const i = path.lastIndexOf("/");
  return i < 0 ? "" : path.slice(0, i);
}

const norm = (s: string) => s.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase().trim();

export function useNotesData(): NotesData {
  const [notes, setNotes] = useState<NoteListItem[]>([]);
  const [nodes, setNodes] = useState<NoteGraphNode[]>([]);
  const [edges, setEdges] = useState<NoteGraphEdge[]>([]);
  const [tags, setTags] = useState<Array<{ tag: string; count: number }>>([]);
  const [obsidianVault, setObsidianVault] = useState("");
  const [folders, setFolders] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  const refresh = useCallback(async () => {
    abortRef.current?.abort();
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    setLoading(true);
    try {
      const [listRes, graphRes] = await Promise.all([
        fetch("/api/notes", { signal: ctrl.signal }),
        fetch("/api/notes/graph", { signal: ctrl.signal }),
      ]);
      if (!listRes.ok) throw new Error(`HTTP ${listRes.status}`);
      const list = await listRes.json();
      const graph = graphRes.ok ? await graphRes.json() : { nodes: [], edges: [], tags: [] };
      setNotes(
        (list.notes as NoteMetaItem[]).map((n) => ({
          ...n,
          tags: Array.isArray(n.tags) ? n.tags.map(String) : [],
          kind: noteKind(n.origin, n.path),
          stem: stemOf(n.path),
          folder: folderOf(n.path),
        })),
      );
      setObsidianVault(String(list.obsidian_vault || ""));
      setFolders(Array.isArray(list.folders) ? list.folders.map(String) : []);
      setNodes(graph.nodes || []);
      setEdges(graph.edges || []);
      setTags(graph.tags || []);
      setError(null);
    } catch (e) {
      if ((e as Error).name !== "AbortError") setError("No se han podido cargar las notas.");
    } finally {
      if (abortRef.current === ctrl) setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
    return () => abortRef.current?.abort();
  }, [refresh]);

  const byPath = useMemo(() => new Map(notes.map((n) => [n.path, n])), [notes]);

  const index = useMemo(() => {
    const m = new Map<string, string>();
    for (const n of notes) {
      for (const key of [n.stem, n.title || "", n.path.replace(/\.md$/i, ""), ...(n.aliases || [])]) {
        const k = norm(key);
        if (k && !m.has(k)) m.set(k, n.path);
      }
    }
    return m;
  }, [notes]);

  const resolve = useCallback(
    (target: string) => {
      const clean = target.split("#")[0].split("|")[0].trim();
      return index.get(norm(clean)) || index.get(norm(clean.split("/").pop() || clean)) || null;
    },
    [index],
  );

  return { notes, nodes, edges, tags, obsidianVault, folders, loading, error, refresh, byPath, resolve };
}

/** Fuzzy-ish score for the quick switcher and search: title first, then aliases, path, tags, text. */
export function scoreNote(n: NoteListItem, q: string): number {
  const query = norm(q);
  if (!query) return 0;
  const title = norm(n.title || n.stem);
  if (title === query) return 100;
  if (title.startsWith(query)) return 80;
  if (title.includes(query)) return 60;
  if ((n.aliases || []).some((a) => norm(a).includes(query))) return 55;
  const words = query.split(/\s+/).filter(Boolean);
  const hay = `${title} ${norm(n.path)} ${n.tags.map(norm).join(" ")} ${norm(n.summary || "")} ${norm(n.excerpt || "")}`;
  if (words.every((w) => hay.includes(w))) return 30 + (words.every((w) => title.includes(w)) ? 15 : 0);
  // Subsequence on the title (typing "rcrmn" finds "Receta de Ramen").
  let i = 0;
  for (const ch of title) if (ch === query[i]) i++;
  return i === query.length ? 12 : 0;
}
