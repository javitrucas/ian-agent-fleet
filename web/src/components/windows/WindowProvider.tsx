import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { MAX_WINDOWS, clampRect, isRect, readStored, usableArea, writeStored } from "./geometry";
import { prefersReducedMotion } from "./spring";
import type { WinRect, WinState, WindowSpec, WindowsApi } from "./types";

const DESKTOP = "(min-width: 1024px)";
export const CLOSE_MS = 240;

const NOOP_API: WindowsApi = {
  enabled: false,
  windows: [],
  focusedId: null,
  snap: true,
  setSnap: () => undefined,
  openWindow: () => false,
  closeWindow: () => undefined,
  focusWindow: () => undefined,
  minimize: () => undefined,
  restore: () => undefined,
  isOpen: () => false,
  cycle: () => undefined,
  blurAll: () => undefined,
  commitRect: () => undefined,
  removeWindow: () => undefined,
  pending: null,
  resolvePending: () => undefined,
  announcement: "",
};

const WindowsContext = createContext<WindowsApi>(NOOP_API);
/** Id de la ventana que contiene al componente (null fuera de una ventana). */
const InWindowContext = createContext<string | null>(null);

export const useWindows = (): WindowsApi => useContext(WindowsContext);
export const useInWindow = (): string | null => useContext(InWindowContext);
export const InWindowProvider = InWindowContext.Provider;

function useDesktop(): boolean {
  const [on, setOn] = useState(() => typeof window !== "undefined" && window.matchMedia(DESKTOP).matches);
  useEffect(() => {
    const mq = window.matchMedia(DESKTOP);
    const sync = () => setOn(mq.matches);
    sync();
    mq.addEventListener("change", sync);
    return () => mq.removeEventListener("change", sync);
  }, []);
  return on;
}

/** Posición inicial: la guardada para este id, o la de `defaultRect`, o en cascada. */
function initialRect(spec: WindowSpec, count: number, stored: Record<string, WinRect>): WinRect {
  const u = usableArea();
  const saved = stored[spec.id];
  if (isRect(saved)) return clampRect(saved, spec.minSize?.w, spec.minSize?.h);
  const d = spec.defaultRect || {};
  const w = d.w ?? 860;
  const h = d.h ?? 600;
  const fitted = clampRect({ w, h, x: 0, y: 0 }, spec.minSize?.w, spec.minSize?.h);
  // En cascada, pero siempre entera dentro de la pantalla.
  const x = d.x ?? Math.min(u.l + 28 + count * 36, Math.max(u.l, u.r - fitted.w));
  const y = d.y ?? Math.min(u.t + 12 + count * 32, Math.max(u.t, u.b - fitted.h));
  return clampRect({ w: fitted.w, h: fitted.h, x, y }, spec.minSize?.w, spec.minSize?.h);
}

/**
 * Gestor de ventanas flotantes (escritorio ≥ 1024 px). Envuelve la app; `<WindowLayer />` pinta las ventanas.
 * En móvil `enabled` es false y `openWindow` devuelve false: ahí siguen los cajones.
 */
export const WindowProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const enabled = useDesktop();
  const enabledRef = useRef(enabled);
  enabledRef.current = enabled;
  const [windows, setWindows] = useState<WinState[]>([]);
  const winsRef = useRef<WinState[]>([]);
  const [focusedId, setFocusedId] = useState<string | null>(null);
  const [pending, setPending] = useState<WindowSpec | null>(null);
  const [announcement, setAnnouncement] = useState("");
  const [snap, setSnapState] = useState<boolean>(() => (typeof window === "undefined" ? true : readStored().snap));
  const storedRects = useRef<Record<string, WinRect>>(typeof window === "undefined" ? {} : readStored().rects);
  const timers = useRef<Map<string, number>>(new Map());

  const commit = useCallback((next: WinState[]) => {
    winsRef.current = next;
    setWindows(next);
  }, []);

  const say = useCallback((text: string) => setAnnouncement(text), []);

  /** La ventana visible de más arriba (la que hereda el foco). */
  const topVisible = (list: WinState[], except?: string) =>
    [...list].reverse().find((w) => !w.closing && !w.minimized && w.id !== except)?.id ?? null;

  const removeWindow = useCallback(
    (id: string) => {
      const t = timers.current.get(id);
      if (t) window.clearTimeout(t);
      timers.current.delete(id);
      if (winsRef.current.some((w) => w.id === id && w.closing)) commit(winsRef.current.filter((w) => w.id !== id));
    },
    [commit],
  );

  const closeWindow = useCallback(
    (id: string) => {
      const cur = winsRef.current;
      const w = cur.find((x) => x.id === id);
      if (!w || w.closing) return;
      const next = cur.map((x) => (x.id === id ? { ...x, closing: true } : x));
      commit(next);
      setFocusedId((f) => (f === id ? topVisible(next, id) : f));
      say(`Ventana «${w.title}» cerrada`);
      const t = window.setTimeout(() => removeWindow(id), prefersReducedMotion() ? 0 : CLOSE_MS);
      timers.current.set(id, t);
    },
    [commit, removeWindow, say],
  );

  const focusWindow = useCallback(
    (id: string) => {
      const cur = winsRef.current;
      const w = cur.find((x) => x.id === id);
      if (!w || w.closing) return;
      setFocusedId(id);
      const needsMove = cur[cur.length - 1]?.id !== id || w.minimized;
      if (!needsMove) return;
      commit([...cur.filter((x) => x.id !== id), { ...w, minimized: false }]);
    },
    [commit],
  );

  const minimize = useCallback(
    (id: string) => {
      const cur = winsRef.current;
      const w = cur.find((x) => x.id === id);
      if (!w || w.closing || w.minimized) return;
      const next = cur.map((x) => (x.id === id ? { ...x, minimized: true, minimizedAt: Date.now() } : x));
      commit(next);
      setFocusedId((f) => (f === id ? topVisible(next, id) : f));
      say(`Ventana «${w.title}» minimizada`);
    },
    [commit, say],
  );

  const restore = useCallback((id: string) => focusWindow(id), [focusWindow]);

  const doOpen = useCallback(
    (spec: WindowSpec) => {
      const cur = winsRef.current;
      const rect = initialRect(spec, cur.filter((w) => !w.closing).length, storedRects.current);
      const now = Date.now();
      commit([...cur, { ...spec, rect, minimized: false, closing: false, openedAt: now, minimizedAt: 0 }]);
      setFocusedId(spec.id);
      say(`Ventana «${spec.title}» abierta`);
    },
    [commit, say],
  );

  const openWindow = useCallback(
    (spec: WindowSpec): boolean => {
      if (!enabledRef.current) return false;
      const cur = winsRef.current;
      const existing = cur.find((w) => w.id === spec.id);
      if (existing) {
        const t = timers.current.get(spec.id);
        if (t) window.clearTimeout(t);
        timers.current.delete(spec.id);
        const updated: WinState = {
          ...existing,
          title: spec.title,
          icon: spec.icon ?? existing.icon,
          render: spec.render,
          actions: spec.actions,
          closing: false,
          minimized: false,
        };
        commit([...cur.filter((w) => w.id !== spec.id), updated]);
        setFocusedId(spec.id);
        return true;
      }
      const live = cur.filter((w) => !w.closing);
      if (live.length >= MAX_WINDOWS) {
        const oldestMin = live.filter((w) => w.minimized).sort((a, b) => a.minimizedAt - b.minimizedAt)[0];
        if (!oldestMin) {
          setPending(spec);
          return false;
        }
        // La más antigua de las minimizadas se cierra sola para hacer sitio.
        const without = cur.filter((w) => w.id !== oldestMin.id);
        winsRef.current = without;
        say(`Se cerró «${oldestMin.title}» (minimizada) para abrir «${spec.title}»`);
        const rect = initialRect(spec, without.length, storedRects.current);
        commit([...without, { ...spec, rect, minimized: false, closing: false, openedAt: Date.now(), minimizedAt: 0 }]);
        setFocusedId(spec.id);
        return true;
      }
      doOpen(spec);
      return true;
    },
    [commit, doOpen, say],
  );

  const resolvePending = useCallback(
    (closeId: string | null) => {
      const spec = pending;
      setPending(null);
      if (!spec || !closeId) return;
      const cur = winsRef.current;
      const w = cur.find((x) => x.id === closeId);
      if (!w) return;
      const without = cur.filter((x) => x.id !== closeId);
      const rect = initialRect(spec, without.length, storedRects.current);
      commit([...without, { ...spec, rect, minimized: false, closing: false, openedAt: Date.now(), minimizedAt: 0 }]);
      setFocusedId(spec.id);
      say(`Se cerró «${w.title}» y se abrió «${spec.title}»`);
    },
    [commit, pending, say],
  );

  const commitRect = useCallback(
    (id: string, rect: WinRect) => {
      storedRects.current = { ...storedRects.current, [id]: rect };
      writeStored({ rects: storedRects.current });
      const cur = winsRef.current;
      if (!cur.some((w) => w.id === id)) return;
      commit(cur.map((w) => (w.id === id ? { ...w, rect } : w)));
    },
    [commit],
  );

  const setSnap = useCallback((v: boolean) => {
    setSnapState(v);
    writeStored({ snap: v });
  }, []);

  const isOpen = useCallback((id: string) => winsRef.current.some((w) => w.id === id && !w.closing), []);

  const blurAll = useCallback(() => setFocusedId(null), []);

  const cycle = useCallback(
    (dir: 1 | -1) => {
      const list = [...winsRef.current].filter((w) => !w.closing).sort((a, b) => a.openedAt - b.openedAt);
      if (!list.length) return;
      const top = [...winsRef.current].reverse().find((w) => !w.closing && !w.minimized);
      const i = list.findIndex((w) => w.id === top?.id);
      const next = list[(i + dir + list.length) % list.length];
      focusWindow(next.id);
    },
    [focusWindow],
  );

  // Atajo para ciclar entre ventanas: Alt + ` (con Mayús, al revés).
  useEffect(() => {
    if (!enabled) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.code === "Backquote" && e.altKey && !e.ctrlKey && !e.metaKey) {
        e.preventDefault();
        cycle(e.shiftKey ? -1 : 1);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [enabled, cycle]);

  // Al pasar a móvil no hay ventanas: se cierran (sus posiciones quedan guardadas).
  useEffect(() => {
    if (enabled || !winsRef.current.length) return;
    commit([]);
    setFocusedId(null);
    setPending(null);
  }, [enabled, commit]);

  // Si la pantalla cambia de tamaño, las ventanas se recolocan dentro de la zona visible.
  useEffect(() => {
    if (!enabled) return;
    let raf = 0;
    const onResize = () => {
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(() => {
        const cur = winsRef.current;
        let changed = false;
        const next = cur.map((w) => {
          const r = clampRect(w.rect, w.minSize?.w, w.minSize?.h);
          if (r.x === w.rect.x && r.y === w.rect.y && r.w === w.rect.w && r.h === w.rect.h) return w;
          changed = true;
          return { ...w, rect: r };
        });
        if (changed) commit(next);
      });
    };
    window.addEventListener("resize", onResize);
    return () => {
      cancelAnimationFrame(raf);
      window.removeEventListener("resize", onResize);
    };
  }, [enabled, commit]);

  const api = useMemo<WindowsApi>(
    () => ({
      enabled,
      windows,
      focusedId,
      snap,
      setSnap,
      openWindow,
      closeWindow,
      focusWindow,
      minimize,
      restore,
      isOpen,
      cycle,
      blurAll,
      commitRect,
      removeWindow,
      pending,
      resolvePending,
      announcement,
    }),
    [enabled, windows, focusedId, snap, setSnap, openWindow, closeWindow, focusWindow, minimize, restore, isOpen, cycle, blurAll, commitRect, removeWindow, pending, resolvePending, announcement],
  );

  return <WindowsContext.Provider value={api}>{children}</WindowsContext.Provider>;
};
