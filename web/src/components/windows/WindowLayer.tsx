import React, { Suspense, useCallback, useEffect, useLayoutEffect, useRef } from "react";
import { AppWindow, Loader2, Minus, X } from "lucide-react";
import { InWindowProvider, useWindows } from "./WindowProvider";
import { MIN_H, MIN_W, clamp, positionBounds, snapPosition, usableArea } from "./geometry";
import { Spring, prefersReducedMotion, project, rubber } from "./spring";
import type { WinRect, WinState, WindowsApi } from "./types";

type Dir = "n" | "s" | "e" | "w" | "ne" | "nw" | "se" | "sw";
const DIRS: Dir[] = ["n", "s", "e", "w", "ne", "nw", "se", "sw"];

interface Ctl {
  sx: Spring;
  sy: Spring;
  ss: Spring;
  so: Spring;
  w: number;
  h: number;
  interacting: boolean;
  drag: { x0: number; y0: number; ox: number; oy: number; hist: Array<[number, number, number]> } | null;
  rz: { dir: Dir; x: number; y: number; w: number; h: number; px: number; py: number } | null;
  hideTimer: number;
}

/** Un fallo dentro de un panel no tumba la app: se muestra el aviso dentro de su ventana. */
class PanelBoundary extends React.Component<{ children: React.ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  componentDidCatch(err: unknown) {
    console.error("Ventana: el panel falló", err);
  }
  render() {
    if (this.state.failed) {
      return (
        <div role="alert" className="ian-win__error">
          <p>Este panel ha fallado al dibujarse.</p>
          <button type="button" className="pressable" onClick={() => this.setState({ failed: false })}>
            Reintentar
          </button>
        </div>
      );
    }
    return this.props.children;
  }
}

const isTextEntry = (t: EventTarget | null) =>
  t instanceof HTMLElement && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName) || !!t.closest(".cm-editor"));

function snapEdge(v: number, cands: number[]): number {
  let best = v;
  let d = 16;
  for (const c of cands) {
    if (Math.abs(c - v) < d) {
      d = Math.abs(c - v);
      best = c;
    }
  }
  return best;
}

interface FrameProps {
  win: WinState;
  z: number;
  focused: boolean;
  api: WindowsApi;
}

const Frame: React.FC<FrameProps> = ({ win, z, focused, api }) => {
  const elRef = useRef<HTMLElement | null>(null);
  const ctlRef = useRef<Ctl | null>(null);
  if (!ctlRef.current) {
    ctlRef.current = {
      sx: new Spring(win.rect.x, 0.36),
      sy: new Spring(win.rect.y, 0.36),
      ss: new Spring(0.95, 0.34),
      so: new Spring(0, 0.3),
      w: win.rect.w,
      h: win.rect.h,
      interacting: false,
      drag: null,
      rz: null,
      hideTimer: 0,
    };
  }
  const c = ctlRef.current;
  const live = useRef({ win, api });
  live.current = { win, api };
  const opener = useRef<HTMLElement | null>(null);
  const minW = win.minSize?.w ?? MIN_W;
  const minH = win.minSize?.h ?? MIN_H;

  const paint = useCallback(() => {
    const el = elRef.current;
    if (!el) return;
    const { sx, sy, ss, so } = c;
    const settled = !c.interacting && !sx.moving && !sy.moving && !ss.moving && !so.moving && Math.abs(ss.x - 1) < 0.002 && so.x > 0.998;
    if (settled) {
      // En reposo no hay transform: así los modales `fixed` de dentro se posicionan respecto a la pantalla.
      el.style.transform = "";
      el.style.willChange = "";
      el.style.opacity = "";
      el.style.left = `${Math.round(sx.x)}px`;
      el.style.top = `${Math.round(sy.x)}px`;
    } else {
      el.style.left = "0px";
      el.style.top = "0px";
      el.style.willChange = "transform, opacity";
      el.style.transform = `translate3d(${sx.x.toFixed(1)}px, ${sy.x.toFixed(1)}px, 0) scale(${ss.x.toFixed(4)})`;
      el.style.opacity = clamp(so.x, 0, 1).toFixed(3);
    }
  }, [c]);

  const commit = useCallback(
    (rect: WinRect) => live.current.api.commitRect(live.current.win.id, rect),
    [],
  );

  // Montaje: aparece con un muelle suave desde un 95 %.
  useLayoutEffect(() => {
    opener.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    c.sx.onFrame = c.sy.onFrame = c.ss.onFrame = c.so.onFrame = paint;
    c.sx.set(win.rect.x);
    c.sy.set(win.rect.y);
    c.ss.set(0.95);
    c.so.set(0);
    paint();
    return () => {
      for (const s of [c.sx, c.sy, c.ss, c.so]) {
        s.stop();
        s.onFrame = null;
      }
      window.clearTimeout(c.hideTimer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Si la posición cambia desde fuera (cambio de tamaño de pantalla), la ventana se recoloca con un muelle.
  useEffect(() => {
    if (c.interacting) return;
    if (c.sx.t !== win.rect.x) c.sx.to(win.rect.x);
    if (c.sy.t !== win.rect.y) c.sy.to(win.rect.y);
    c.w = win.rect.w;
    c.h = win.rect.h;
  }, [c, win.rect.x, win.rect.y, win.rect.w, win.rect.h]);

  // Minimizar / restaurar / cerrar: muelles interrumpibles sobre transform y opacity.
  useEffect(() => {
    const el = elRef.current;
    if (!el) return;
    window.clearTimeout(c.hideTimer);
    if (win.closing) {
      c.ss.to(0.94, { response: 0.26 });
      c.so.to(0, { response: 0.2 });
      el.style.pointerEvents = "none";
      if (el.contains(document.activeElement) && opener.current?.isConnected) opener.current.focus({ preventScroll: true });
    } else if (win.minimized) {
      c.ss.to(0.9, { response: 0.3 });
      c.so.to(0, { response: 0.24 });
      c.hideTimer = window.setTimeout(
        () => {
          el.style.visibility = "hidden";
          el.toggleAttribute("inert", true);
          el.setAttribute("aria-hidden", "true");
        },
        prefersReducedMotion() ? 0 : 300,
      );
    } else {
      el.style.visibility = "";
      el.style.pointerEvents = "";
      el.toggleAttribute("inert", false);
      el.removeAttribute("aria-hidden");
      c.ss.to(1, { response: 0.42, damping: 0.9 });
      c.so.to(1, { response: 0.28 });
    }
  }, [c, win.closing, win.minimized]);

  // Foco gestionado: al abrir, enfocar o restaurar, el foco entra en la ventana.
  useEffect(() => {
    const el = elRef.current;
    if (focused && !win.minimized && !win.closing && el && !el.contains(document.activeElement)) el.focus({ preventScroll: true });
  }, [focused, win.minimized, win.closing]);

  // ── Arrastre por la barra de título ──────────────────────────────────────────────────────────
  const onBarDown = (e: React.PointerEvent<HTMLElement>) => {
    if (e.button !== 0 || (e.target as HTMLElement).closest("button, a, input, select, textarea, [data-no-drag]")) return;
    c.sx.stop();
    c.sy.stop();
    c.drag = { x0: e.clientX, y0: e.clientY, ox: c.sx.x, oy: c.sy.x, hist: [[performance.now(), e.clientX, e.clientY]] };
    c.interacting = true;
    elRef.current?.setAttribute("data-moving", "true");
    paint();
    e.currentTarget.setPointerCapture(e.pointerId);
  };

  const others = () =>
    live.current.api.windows.filter((w) => w.id !== live.current.win.id && !w.minimized && !w.closing).map((w) => w.rect);

  const onBarMove = (e: React.PointerEvent<HTMLElement>) => {
    const d = c.drag;
    if (!d) return;
    d.hist.push([performance.now(), e.clientX, e.clientY]);
    if (d.hist.length > 6) d.hist.shift();
    const b = positionBounds(c.w);
    const soft = (v: number, lo: number, hi: number) => (v < lo ? lo - rubber(lo - v, 200) : v > hi ? hi + rubber(v - hi, 200) : v);
    let nx = soft(d.ox + e.clientX - d.x0, b.minX, b.maxX);
    let ny = soft(d.oy + e.clientY - d.y0, b.minY, b.maxY);
    if (live.current.api.snap) [nx, ny] = snapPosition(nx, ny, c.w, c.h, others());
    c.sx.set(nx);
    c.sy.set(ny);
  };

  const endDrag = () => {
    const d = c.drag;
    if (!d) return;
    c.drag = null;
    c.interacting = false;
    elRef.current?.removeAttribute("data-moving");
    const a = d.hist[0];
    const z0 = d.hist[d.hist.length - 1];
    const dt = (z0[0] - a[0]) / 1000;
    const fresh = performance.now() - z0[0] < 110;
    const vx = dt > 0 && fresh ? (z0[1] - a[1]) / dt : 0;
    const vy = dt > 0 && fresh ? (z0[2] - a[2]) / dt : 0;
    const b = positionBounds(c.w);
    let tx = clamp(c.sx.x + project(vx) * 0.5, b.minX, b.maxX);
    let ty = clamp(c.sy.x + project(vy) * 0.5, b.minY, b.maxY);
    if (live.current.api.snap) [tx, ty] = snapPosition(tx, ty, c.w, c.h, others());
    tx = Math.round(clamp(tx, b.minX, b.maxX));
    ty = Math.round(clamp(ty, b.minY, b.maxY));
    c.sx.to(tx, { velocity: vx, response: 0.4, damping: Math.abs(vx) > 500 ? 0.82 : 1 });
    c.sy.to(ty, { velocity: vy, response: 0.4, damping: Math.abs(vy) > 500 ? 0.82 : 1 });
    paint();
    commit({ x: tx, y: ty, w: Math.round(c.w), h: Math.round(c.h) });
  };

  // Teclado en la barra: flechas mueven (Mayús = 64 px), Alt + flechas redimensionan.
  const onBarKey = (e: React.KeyboardEvent<HTMLElement>) => {
    const dirs: Record<string, [number, number]> = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
    const dir = dirs[e.key];
    if (!dir || e.target !== e.currentTarget) return;
    e.preventDefault();
    const step = e.shiftKey ? 64 : 16;
    if (e.altKey) {
      const u = usableArea();
      const W = Math.round(clamp(c.w + dir[0] * step, minW, Math.max(minW, u.r - c.sx.t)));
      const H = Math.round(clamp(c.h + dir[1] * step, minH, Math.max(minH, u.b - c.sy.t)));
      c.w = W;
      c.h = H;
      if (elRef.current) {
        elRef.current.style.width = `${W}px`;
        elRef.current.style.height = `${H}px`;
      }
      commit({ x: Math.round(c.sx.t), y: Math.round(c.sy.t), w: W, h: H });
      return;
    }
    const b = positionBounds(c.w);
    const tx = Math.round(clamp(c.sx.t + dir[0] * step, b.minX, b.maxX));
    const ty = Math.round(clamp(c.sy.t + dir[1] * step, b.minY, b.maxY));
    c.sx.to(tx);
    c.sy.to(ty);
    commit({ x: tx, y: ty, w: Math.round(c.w), h: Math.round(c.h) });
  };

  // ── Redimensionar por los 8 puntos ───────────────────────────────────────────────────────────
  const onRzDown = (dir: Dir) => (e: React.PointerEvent<HTMLElement>) => {
    if (e.button !== 0) return;
    e.preventDefault();
    e.stopPropagation();
    live.current.api.focusWindow(live.current.win.id);
    c.sx.stop();
    c.sy.stop();
    c.rz = { dir, x: e.clientX, y: e.clientY, w: c.w, h: c.h, px: c.sx.x, py: c.sy.x };
    c.interacting = true;
    elRef.current?.setAttribute("data-resizing", "true");
    paint();
    e.currentTarget.setPointerCapture(e.pointerId);
  };

  const onRzMove = (e: React.PointerEvent<HTMLElement>) => {
    const r = c.rz;
    const el = elRef.current;
    if (!r || !el) return;
    const u = usableArea();
    const snap = live.current.api.snap;
    const os = others();
    const xs = [u.l, u.r, ...os.flatMap((o) => [o.x, o.x + o.w])];
    const ys = [u.t, u.b, ...os.flatMap((o) => [o.y, o.y + o.h])];
    const dx = e.clientX - r.x;
    const dy = e.clientY - r.y;
    const right = r.px + r.w;
    const bottom = r.py + r.h;
    let W = r.w;
    let H = r.h;
    if (r.dir.includes("e")) {
      let edge = r.px + r.w + dx;
      if (snap) edge = snapEdge(edge, xs);
      W = Math.min(edge - r.px, window.innerWidth - 8 - r.px);
    }
    if (r.dir.includes("w")) {
      let edge = r.px + dx;
      if (snap) edge = snapEdge(edge, xs);
      W = Math.min(right - Math.max(edge, 8), right - 8);
    }
    if (r.dir.includes("s")) {
      let edge = r.py + r.h + dy;
      if (snap) edge = snapEdge(edge, ys);
      H = Math.min(edge - r.py, window.innerHeight - 8 - r.py);
    }
    if (r.dir.includes("n")) {
      let edge = r.py + dy;
      if (snap) edge = snapEdge(edge, ys);
      H = Math.min(bottom - Math.max(edge, u.t - 6), bottom - (u.t - 6));
    }
    W = Math.round(Math.max(W, minW));
    H = Math.round(Math.max(H, minH));
    c.w = W;
    c.h = H;
    el.style.width = `${W}px`;
    el.style.height = `${H}px`;
    if (r.dir.includes("w")) c.sx.set(right - W);
    if (r.dir.includes("n")) c.sy.set(bottom - H);
    paint();
  };

  const endResize = () => {
    if (!c.rz) return;
    c.rz = null;
    c.interacting = false;
    elRef.current?.removeAttribute("data-resizing");
    paint();
    commit({ x: Math.round(c.sx.x), y: Math.round(c.sy.x), w: Math.round(c.w), h: Math.round(c.h) });
  };

  const onKeyDown = (e: React.KeyboardEvent<HTMLElement>) => {
    if (e.key !== "Escape" || e.defaultPrevented || e.altKey || e.ctrlKey || e.metaKey) return;
    e.preventDefault();
    // Escribiendo en un campo, el primer Esc solo lo suelta; el segundo cierra la ventana.
    if (isTextEntry(e.target)) {
      elRef.current?.focus({ preventScroll: true });
      return;
    }
    api.closeWindow(win.id);
  };

  const Icon = win.icon || AppWindow;
  const titleId = `win-title-${win.id}`;
  return (
    <section
      ref={elRef}
      role="dialog"
      aria-label={win.title}
      aria-modal="false"
      tabIndex={-1}
      className="ian-win"
      data-win={win.id}
      data-focused={focused && !win.minimized ? "true" : "false"}
      data-minimized={win.minimized ? "true" : undefined}
      style={{ width: win.rect.w, height: win.rect.h, zIndex: z }}
      onPointerDownCapture={() => {
        if (!focused || api.windows[api.windows.length - 1]?.id !== win.id) api.focusWindow(win.id);
      }}
      onKeyDown={onKeyDown}
    >
      <div className="ian-win__glass" aria-hidden="true" />
      <div className="ian-win__clip">
        <header
          className="ian-win__bar"
          tabIndex={0}
          aria-label={`Barra de «${win.title}». Flechas para mover la ventana, Alt y flechas para cambiar su tamaño.`}
          onPointerDown={onBarDown}
          onPointerMove={onBarMove}
          onPointerUp={endDrag}
          onPointerCancel={endDrag}
          onKeyDown={onBarKey}
          onDoubleClick={(e) => {
            if (!(e.target as HTMLElement).closest("button")) api.minimize(win.id);
          }}
        >
          <Icon className="ian-win__icon w-[18px] h-[18px] shrink-0" aria-hidden="true" />
          <h2 id={titleId} className="ian-win__title">
            {win.title}
          </h2>
          <div className="ian-win__actions">
            {win.actions?.()}
            <button type="button" className="ian-win__btn pressable" aria-label={`Minimizar «${win.title}»`} title="Minimizar" onClick={() => api.minimize(win.id)}>
              <Minus className="w-4 h-4" aria-hidden="true" />
            </button>
            <button type="button" className="ian-win__btn ian-win__btn--close pressable" aria-label={`Cerrar «${win.title}» (Esc)`} title="Cerrar (Esc)" onClick={() => api.closeWindow(win.id)}>
              <X className="w-4 h-4" aria-hidden="true" />
            </button>
          </div>
        </header>
        <div className="ian-win__body">
          <InWindowProvider value={win.id}>
            <PanelBoundary>
              <Suspense
                fallback={
                  <div className="ian-win__loading">
                    <Loader2 className="w-5 h-5 animate-spin" aria-hidden="true" />
                  </div>
                }
              >
                {win.render()}
              </Suspense>
            </PanelBoundary>
          </InWindowProvider>
        </div>
      </div>
      {DIRS.map((d) => (
        <i
          key={d}
          className="ian-win__rz"
          data-d={d}
          aria-hidden="true"
          onPointerDown={onRzDown(d)}
          onPointerMove={onRzMove}
          onPointerUp={endResize}
          onPointerCancel={endResize}
        />
      ))}
    </section>
  );
};

const Tray: React.FC<{ api: WindowsApi }> = ({ api }) => {
  const list = [...api.windows].filter((w) => !w.closing).sort((a, b) => a.openedAt - b.openedAt);
  if (!list.length) return null;
  return (
    <div className="ian-wtray" role="toolbar" aria-label="Ventanas abiertas">
      {list.map((w) => {
        const Icon = w.icon || AppWindow;
        const on = !w.minimized && api.focusedId === w.id;
        return (
          <button
            key={w.id}
            type="button"
            className="ian-wchip pressable"
            aria-pressed={on}
            data-min={w.minimized ? "true" : undefined}
            aria-label={w.minimized ? `Restaurar «${w.title}»` : on ? `Minimizar «${w.title}»` : `Enfocar «${w.title}»`}
            title={`${w.title}${w.minimized ? " (minimizada)" : ""}`}
            onClick={() => {
              if (!w.minimized && api.focusedId === w.id) api.minimize(w.id);
              else api.focusWindow(w.id);
            }}
          >
            <Icon className="w-4 h-4" aria-hidden="true" />
            <span className="ian-wchip__label">{w.title}</span>
          </button>
        );
      })}
      <span className="ian-wtray__sep" aria-hidden="true" />
      <button
        type="button"
        role="switch"
        aria-checked={api.snap}
        className="ian-wsnap pressable"
        title="Imantar las ventanas a los bordes y entre sí"
        onClick={() => api.setSnap(!api.snap)}
      >
        <span className="ian-wsnap__track" aria-hidden="true" />
        <span className="ian-wsnap__label">Imán</span>
      </button>
    </div>
  );
};

/** Pregunta qué ventana cerrar cuando ya hay 5 abiertas y ninguna está minimizada. */
const Ask: React.FC<{ api: WindowsApi }> = ({ api }) => {
  const ref = useRef<HTMLDivElement | null>(null);
  const spec = api.pending;
  useEffect(() => {
    if (spec) ref.current?.querySelector<HTMLElement>("button")?.focus();
  }, [spec]);
  if (!spec) return null;
  const list = [...api.windows].filter((w) => !w.closing).sort((a, b) => a.openedAt - b.openedAt);
  return (
    <div
      ref={ref}
      role="alertdialog"
      aria-modal="false"
      aria-labelledby="win-ask-title"
      className="ian-wask"
      onKeyDown={(e) => {
        if (e.key === "Escape") {
          e.preventDefault();
          e.stopPropagation();
          api.resolvePending(null);
        }
      }}
    >
      <h2 id="win-ask-title" className="ian-wask__title">
        Hay 5 ventanas abiertas
      </h2>
      <p className="ian-wask__text">Cierra una para abrir «{spec.title}».</p>
      <ul className="ian-wask__list">
        {list.map((w) => (
          <li key={w.id}>
            <button type="button" className="ian-wask__item pressable" onClick={() => api.resolvePending(w.id)}>
              Cerrar «{w.title}»
            </button>
          </li>
        ))}
      </ul>
      <button type="button" className="ian-wask__cancel pressable" onClick={() => api.resolvePending(null)}>
        Cancelar
      </button>
    </div>
  );
};

/**
 * Capa de ventanas. Colócala dentro de `App` (no hace falta que esté en el provider): así se vuelve a pintar con cada render de la app
 * y los paneles reciben siempre datos y closures al día. Los marcos se pintan en orden estable (sin reordenar el DOM) y el apilado va por z-index.
 */
export const WindowLayer: React.FC = () => {
  const api = useWindows();
  const { blurAll, focusedId } = api;

  useEffect(() => {
    if (!focusedId) return;
    const onDown = (e: PointerEvent) => {
      if (!(e.target as Element | null)?.closest?.(".ian-win, .ian-wtray, .ian-wask")) blurAll();
    };
    document.addEventListener("pointerdown", onDown, true);
    return () => document.removeEventListener("pointerdown", onDown, true);
  }, [focusedId, blurAll]);

  if (!api.enabled) return null;
  const stackIndex = new Map(api.windows.map((w, i) => [w.id, i]));
  const stable = [...api.windows].sort((a, b) => a.openedAt - b.openedAt || a.id.localeCompare(b.id));
  return (
    <>
      {stable.map((w) => (
        <Frame key={w.id} win={w} z={34 + (stackIndex.get(w.id) ?? 0)} focused={api.focusedId === w.id} api={api} />
      ))}
      <Tray api={api} />
      <Ask api={api} />
      <div className="sr-only" role="status" aria-live="polite">
        {api.announcement}
      </div>
    </>
  );
};
