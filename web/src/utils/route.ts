import { useCallback, useEffect, useState } from "react";

/** Top-level pages. Hash-based so the FastAPI SPA catch-all keeps working with no server routes. */
export type AppPage = "chat" | "agents" | "notes" | "life" | "system";

const HASH_TO_PAGE: Record<string, AppPage> = {
  "": "chat",
  chat: "chat",
  agentes: "agents",
  agents: "agents",
  vida: "life",
  hoy: "life",
  life: "life",
  notas: "notes",
  notes: "notes",
  sistema: "system",
  system: "system",
};

const PAGE_TO_HASH: Record<AppPage, string> = {
  chat: "#/chat",
  agents: "#/agentes",
  notes: "#/notas",
  life: "#/vida",
  system: "#/sistema",
};

function readPage(): AppPage {
  const raw = window.location.hash.replace(/^#\/?/, "").split(/[/?]/)[0].toLowerCase();
  return HASH_TO_PAGE[raw] ?? "chat";
}

export function usePage(): [AppPage, (page: AppPage) => void] {
  const [page, setPageState] = useState<AppPage>(() => readPage());

  useEffect(() => {
    const onHash = () => setPageState(readPage());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  const setPage = useCallback((next: AppPage) => {
    const current = window.location.hash.replace(/^#\/?/, "").split(/[/?]/)[0].toLowerCase();
    // Staying on the same page keeps its sub-route (#/notas/<nota>, #/agentes/<id>).
    if (HASH_TO_PAGE[current] !== next) {
      window.location.hash = PAGE_TO_HASH[next];
    }
    setPageState(next);
  }, []);

  return [page, setPage];
}

function readAgentId(): string | null {
  const parts = window.location.hash.replace(/^#\/?/, "").split("?")[0].split("/");
  if (!["agentes", "agents"].includes((parts[0] || "").toLowerCase())) return null;
  const id = decodeURIComponent(parts[1] || "").trim().toLowerCase();
  return /^[a-z0-9_-]{1,40}$/.test(id) ? id : null;
}

/** `#/agentes/<id>` → the agent whose detail view is open (null = the fleet constellation). */
export function useAgentRoute(): [string | null, (id: string | null) => void] {
  const [agentId, setAgentId] = useState<string | null>(() => readAgentId());

  useEffect(() => {
    const onHash = () => setAgentId(readAgentId());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  const open = useCallback((id: string | null) => {
    const target = id ? `#/agentes/${encodeURIComponent(id)}` : PAGE_TO_HASH.agents;
    if (window.location.hash !== target) window.location.hash = target;
    setAgentId(id);
  }, []);

  return [agentId, open];
}

function readNotePath(): string | null {
  const raw = window.location.hash.replace(/^#\/?/, "");
  const m = /^(?:notas|notes)\/(.+)$/i.exec(raw);
  if (!m) return null;
  try {
    const path = decodeURIComponent(m[1]);
    return path.toLowerCase().endsWith(".md") ? path : null;
  } catch {
    return null;
  }
}

/** Evento para abrir una nota en la ventana de Notas (si está sacada): `detail` = ruta de la nota. */
export const OPEN_NOTE_EVENT = "ian:open-note";

/** Ruta de la nota abierta según el hash actual (null si no hay). */
export const currentNotePath = (): string | null => readNotePath();

/** `#/notas/<ruta>` → the open note (null = the notes home / map). */
export function useNoteRoute(): [string | null, (path: string | null) => void] {
  const [path, setPath] = useState<string | null>(() => readNotePath());

  useEffect(() => {
    const onHash = () => setPath(readNotePath());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  const open = useCallback((next: string | null) => {
    const target = next ? `#/notas/${encodeURIComponent(next)}` : PAGE_TO_HASH.notes;
    if (window.location.hash !== target) window.location.hash = target;
    setPath(next);
  }, []);

  return [path, open];
}

/** Link to a note from anywhere in the app. */
export function noteHref(path: string): string {
  return `#/notas/${encodeURIComponent(path)}`;
}

const SUBAGENTS_KEY = "ian.showSubagentsInChat";

/** Whether temporary subagents orbit their parent in the chat stage (off by default). */
export function useShowSubagents(): [boolean, (v: boolean) => void] {
  const [value, setValue] = useState<boolean>(() => {
    try {
      return window.localStorage.getItem(SUBAGENTS_KEY) === "1";
    } catch {
      return false;
    }
  });
  const update = useCallback((v: boolean) => {
    setValue(v);
    try {
      window.localStorage.setItem(SUBAGENTS_KEY, v ? "1" : "0");
    } catch {
      // private mode: keep in memory only
    }
  }, []);
  useEffect(() => {
    const onStorage = (e: StorageEvent) => {
      if (e.key === SUBAGENTS_KEY) setValue(e.newValue === "1");
    };
    window.addEventListener("storage", onStorage);
    return () => window.removeEventListener("storage", onStorage);
  }, []);
  return [value, update];
}
