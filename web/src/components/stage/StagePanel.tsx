import { memo, useEffect, useLayoutEffect, useRef, type Dispatch, type ReactNode } from "react";
import { Maximize2, Minimize2, X } from "lucide-react";
import { useReducedMotion } from "../uiMotion";
import { clampView, type StageAction, type StagePanelData } from "./stageModel";

const EXIT_MS = 170;
/** Ampliado, algo por encima del centro: abajo están silenciar y colgar. */
const FOCUS_Y = -46;
const at = (x: number, y: number, scale: number) => `translate(-50%, -50%) translate(${x}px, ${y}px) scale(${scale})`;

/**
 * Ventana flotante: se arrastra, se pellizca, y un toque la amplía. Ampliada, una foto se mueve y
 * se acerca por dentro. Durante el gesto se escribe directo en el DOM y el estado se fija al soltar.
 */
export const StagePanel = memo(function StagePanel({ panel, focused, dispatch, onClose, tools, children }: {
  panel: StagePanelData;
  focused: boolean;
  dispatch: Dispatch<StageAction>;
  onClose: (panel: StagePanelData) => void;
  tools?: ReactNode;
  children: ReactNode;
}) {
  const root = useRef<HTMLElement | null>(null);
  const body = useRef<HTMLDivElement | null>(null);
  const latest = useRef({ panel, focused });
  latest.current = { panel, focused };
  const drawn = useRef<{ focused: boolean; x: number; y: number; width: number } | null>(null);
  const reducedMotion = useReducedMotion();
  const { n, closing } = panel;

  const { x, y, scale } = focused ? { x: 0, y: FOCUS_Y, scale: 1 } : panel;

  // Al ampliar o reducir, el marco viaja desde donde estaba (se calcula: medirlo daría la transición a medias).
  useLayoutEffect(() => {
    const el = root.current;
    if (!el) return;
    const before = drawn.current;
    const now = { focused, x, y, width: el.offsetWidth * scale };
    drawn.current = now;
    if (!before || before.focused === focused || reducedMotion || !now.width) return;
    const target = at(x, y, scale);
    el.animate(
      [{ transform: `translate(${before.x - x}px, ${before.y - y}px) ${target} scale(${before.width / now.width})` }, { transform: target }],
      { duration: 380, easing: "cubic-bezier(0.23, 1, 0.32, 1)" },
    );
  });

  useEffect(() => {
    if (!closing) return;
    const timer = setTimeout(() => dispatch({ type: "remove", n }), EXIT_MS);
    return () => clearTimeout(timer);
  }, [closing, dispatch, n]);

  useEffect(() => {
    const el = root.current;
    if (!el) return;
    const pointers = new Map<number, { x: number; y: number }>();
    let start = { x: 0, y: 0, spread: 0, panel: latest.current.panel, rect: new DOMRect() };
    let moved = false;
    let live = { x: 0, y: 0, scale: 1 };

    const fitScale = (scale: number) => Math.max(0.6, Math.min(2.4, (window.innerWidth - 16) / el.offsetWidth, scale));
    const middle = () => {
      const all = [...pointers.values()];
      const x = all.reduce((sum, p) => sum + p.x, 0) / all.length;
      const y = all.reduce((sum, p) => sum + p.y, 0) / all.length;
      return { x, y, spread: all.length > 1 ? Math.hypot(all[0].x - all[1].x, all[0].y - all[1].y) : 0 };
    };
    // Con un dedo que entra o sale a mitad de gesto, se sigue desde lo que se ve y no desde el último render.
    const begin = (seen?: typeof live) => {
      const now = { ...latest.current.panel, ...(latest.current.focused ? {} : seen) };
      start = { ...middle(), panel: now, rect: body.current?.getBoundingClientRect() ?? new DOMRect() };
      live = { x: now.x, y: now.y, scale: now.scale };
    };
    const commit = () => {
      if (moved && !latest.current.focused) dispatch({ type: "patch", n, patch: live });
    };

    const down = (event: PointerEvent) => {
      const target = event.target as Element;
      if (event.button !== 0 || target.closest("button, a")) return;
      dispatch({ type: "raise", n });
      const { panel: now, focused: big } = latest.current;
      // Ampliado, el contenido interactivo (gráficas, mapas) se queda con los gestos.
      if (big && now.kind !== "photo") return;
      const joining = pointers.size > 0;
      if (!joining) moved = false;
      // Los gestos con la mano llegan como punteros simulados, que no se pueden capturar.
      if (event.isTrusted) el.setPointerCapture(event.pointerId);
      pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
      begin(joining ? live : undefined);
      el.dataset.held = "";
    };
    const move = (event: PointerEvent) => {
      if (!pointers.has(event.pointerId)) return;
      pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
      const now = middle();
      const [dx, dy] = [now.x - start.x, now.y - start.y];
      if (!moved && Math.hypot(dx, dy) < 6 && Math.abs(now.spread - start.spread) < 6) return;
      moved = true;
      const pinch = start.spread ? now.spread / start.spread : 1;
      if (latest.current.focused) {
        const { view } = start.panel;
        const zoom = view.zoom * pinch;
        dispatch({ type: "patch", n, patch: { view: clampView({
          zoom, cx: view.cx - dx / (start.rect.width * zoom), cy: view.cy - dy / (start.rect.height * zoom),
        }) } });
        return;
      }
      const limitX = window.innerWidth / 2 - 40;
      const limitY = window.innerHeight / 2 - 40;
      live = {
        x: Math.max(-limitX, Math.min(limitX, start.panel.x + dx)),
        y: Math.max(-limitY, Math.min(limitY, start.panel.y + dy)),
        scale: fitScale(start.panel.scale * pinch),
      };
      el.style.transform = at(live.x, live.y, live.scale);
    };
    const up = (event: PointerEvent) => {
      if (!pointers.delete(event.pointerId)) return;
      if (pointers.size) {
        begin(live);
        return;
      }
      delete el.dataset.held;
      if (moved) commit();
      else if (event.type === "pointerup" && !latest.current.focused) dispatch({ type: "focus", n });
    };
    const wheel = (event: WheelEvent) => {
      const { panel: now, focused: big } = latest.current;
      if (big && now.kind !== "photo") return;
      event.preventDefault();
      const factor = Math.exp(-event.deltaY * (event.ctrlKey ? 0.012 : 0.0022));
      if (big) dispatch({ type: "patch", n, patch: { view: clampView({ ...now.view, zoom: now.view.zoom * factor }) } });
      else dispatch({ type: "patch", n, patch: { scale: fitScale(now.scale * factor) } });
    };
    el.addEventListener("pointerdown", down);
    el.addEventListener("pointermove", move);
    el.addEventListener("pointerup", up);
    el.addEventListener("pointercancel", up);
    el.addEventListener("wheel", wheel, { passive: false });
    return () => {
      el.removeEventListener("pointerdown", down);
      el.removeEventListener("pointermove", move);
      el.removeEventListener("pointerup", up);
      el.removeEventListener("pointercancel", up);
      el.removeEventListener("wheel", wheel);
    };
  }, [dispatch, n]);

  return (
    <article ref={root} className="hud-panel" aria-label={`Panel ${n}: ${panel.title}`}
      data-kind={panel.kind} data-focused={focused || undefined} data-closing={closing || undefined} data-looking={panel.looking || undefined}
      style={{ zIndex: focused ? 9000 : panel.z, transform: at(x, y, scale) }}>
      <div className="hud-frame">
        <header className="hud-head">
          <b>{n}</b>
          <span title={panel.title}>{panel.title}</span>
          <button type="button" aria-label={focused ? `Reducir panel ${n}` : `Ampliar panel ${n}`}
            onClick={() => dispatch({ type: "focus", n: focused ? null : n })}>
            {focused ? <Minimize2 aria-hidden="true" /> : <Maximize2 aria-hidden="true" />}
          </button>
          <button type="button" aria-label={`Cerrar panel ${n}`} onClick={() => onClose(panel)}><X aria-hidden="true" /></button>
        </header>
        <div ref={body} className="hud-body" style={panel.kind === "photo" ? { "--ratio": panel.ratio } as React.CSSProperties : undefined}>
          {children}
          {!focused && (panel.kind === "artifact" || panel.kind === "results") && <div className="hud-shield" />}
          {panel.looking && <div className="hud-scan" aria-hidden="true" />}
        </div>
        {tools}
        {panel.answer && focused && <p className="hud-answer">{panel.answer}</p>}
      </div>
    </article>
  );
});
