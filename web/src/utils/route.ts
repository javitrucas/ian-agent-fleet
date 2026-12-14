import { useCallback, useEffect, useState } from "react";

/** Top-level pages. Hash-based so the FastAPI SPA catch-all keeps working with no server routes. */
export type AppPage = "chat" | "agents" | "life";

const HASH_TO_PAGE: Record<string, AppPage> = {
  "": "chat",
  chat: "chat",
  agentes: "agents",
  agents: "agents",
  vida: "life",
  life: "life",
};

const PAGE_TO_HASH: Record<AppPage, string> = {
  chat: "#/chat",
  agents: "#/agentes",
  life: "#/vida",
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
    if (window.location.hash !== PAGE_TO_HASH[next]) {
      window.location.hash = PAGE_TO_HASH[next];
    }
    setPageState(next);
  }, []);

  return [page, setPage];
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
