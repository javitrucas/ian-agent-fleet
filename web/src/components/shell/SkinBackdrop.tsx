import React, { useEffect, useRef, useState } from "react";
import type { SkinId, ThemeId } from "../../types";
import { AquaLife } from "./AquaLife";

interface SkinBackdropProps {
  skin: SkinId;
  theme: ThemeId;
  /** Página con el escenario a la vista (el chat): solo ahí hay burbujas. */
  onStage: boolean;
  /** Un turno en marcha: circula corriente por los circuitos; al terminar suben burbujas. */
  busy: boolean;
  /** Sin animación (vida apagada o movimiento reducido). */
  calm: boolean;
}

/* x: % del escenario · s: diámetro en px · t: segundos en subir · d: retraso (negativo: ya en marcha)
   · w: vaivén en px · y: altura en reposo, en % (cuando no hay movimiento) */
const BUBBLES = [
  { x: 7, s: 54, t: 27, d: -4, w: 16, y: 22 },
  { x: 17, s: 20, t: 19, d: -13, w: 9, y: 64 },
  { x: 26, s: 86, t: 36, d: -21, w: 20, y: 9 },
  { x: 38, s: 14, t: 16, d: -6, w: 7, y: 48 },
  { x: 47, s: 34, t: 23, d: -17, w: 12, y: 82 },
  { x: 58, s: 18, t: 18, d: -2, w: 8, y: 30 },
  { x: 67, s: 62, t: 31, d: -25, w: 18, y: 58 },
  { x: 78, s: 26, t: 21, d: -9, w: 10, y: 14 },
  { x: 88, s: 44, t: 26, d: -15, w: 14, y: 74 },
  { x: 95, s: 16, t: 17, d: -11, w: 7, y: 40 },
];

type BurstBubble = { id: number; x: number; s: number; t: number; d: number; w: number };

const bubbleStyle = (b: { x: number; s: number; t: number; d: number; w: number; y?: number }) =>
  ({
    left: `${b.x}%`,
    "--s": `${b.s}px`,
    "--t": `${b.t}s`,
    "--d": `${b.d}s`,
    "--w": `${b.w}px`,
    "--y": `${b.y ?? 0}`,
  }) as React.CSSProperties;

/** Burbujas de jabón: suben despacio, estallan si las tocas y salen en tropel al acabar un turno. */
const Bubbles: React.FC<{ busy: boolean; calm: boolean }> = ({ busy, calm }) => {
  const root = useRef<HTMLDivElement | null>(null);
  const [burst, setBurst] = useState<BurstBubble[]>([]);
  const wasBusy = useRef(busy);
  const burstId = useRef(0);

  useEffect(() => {
    const ended = wasBusy.current && !busy;
    wasBusy.current = busy;
    if (!ended || calm) return;
    setBurst(
      Array.from({ length: 14 }, () => ({
        id: ++burstId.current,
        x: 28 + Math.random() * 44,
        s: 8 + Math.random() * 30,
        t: 3.4 + Math.random() * 2.6,
        d: Math.random() * 0.7,
        w: 6 + Math.random() * 16,
      })),
    );
    const timer = window.setTimeout(() => setBurst([]), 7000);
    return () => window.clearTimeout(timer);
  }, [busy, calm]);

  // Las burbujas van por detrás de todo: el toque se comprueba aquí, sin robar clics a los controles.
  useEffect(() => {
    const onDown = (e: PointerEvent) => {
      if (e.button !== 0) return;
      if ((e.target as Element | null)?.closest?.("button, a, input, textarea, [role='separator'], .chat-shell, .drawer-panel, .ian-win")) return;
      root.current?.querySelectorAll<HTMLElement>(".skin-bubble__skin").forEach((el) => {
        const r = el.getBoundingClientRect();
        const rad = r.width / 2;
        if (Math.hypot(e.clientX - r.left - rad, e.clientY - r.top - rad) > Math.max(rad, 16)) return;
        const outer = el.closest<HTMLElement>(".skin-bubble");
        el.classList.add("is-pop");
        window.setTimeout(() => {
          if (!outer?.isConnected) return;
          // Vuelve a nacer abajo.
          outer.style.setProperty("--d", "0.6s");
          outer.style.animation = "none";
          void outer.offsetWidth;
          outer.style.animation = "";
          el.classList.remove("is-pop");
        }, 340);
      });
    };
    window.addEventListener("pointerdown", onDown, { passive: true });
    return () => window.removeEventListener("pointerdown", onDown);
  }, []);

  const one = (key: React.Key, style: React.CSSProperties, fast = false) => (
    <span key={key} className={`skin-bubble ${fast ? "skin-bubble--burst" : ""}`} style={style}>
      <span className="skin-bubble__sway">
        <i className="skin-bubble__skin" />
      </span>
    </span>
  );
  return (
    <div ref={root} className="skin-bubbles">
      {BUBBLES.map((b, i) => one(i, bubbleStyle(b)))}
      {burst.map((b) => one(`b${b.id}`, bubbleStyle(b), true))}
    </div>
  );
};

const hex = (cx: number, cy: number, r: number) =>
  Array.from({ length: 6 }, (_, i) => {
    const a = (Math.PI / 3) * i;
    return `${(cx + r * Math.cos(a)).toFixed(1)},${(cy + r * Math.sin(a)).toFixed(1)}`;
  }).join(" ");

/** Panal: columnas a 1,5·r y filas a √3·r. */
const honey = (ox: number, oy: number, r: number, cells: Array<[number, number]>) =>
  cells.map(([c, f]) => hex(ox + c * r * 1.56, oy + (f + (c % 2 ? 0.5 : 0)) * r * 1.8, r));

const MESH = Array.from({ length: 18 }, (_, i) => {
  const k = i * 26;
  return `M760 ${1010 - i * 2} C 1000 ${900 - k * 0.9} 1240 ${760 + k * 0.32} 1640 ${270 + k}`;
});
const MESH_X = Array.from({ length: 11 }, (_, i) => {
  const x = 1060 + i * 56;
  return `M${x} ${840 - i * 38} L${x + 26} ${1000 - i * 6}`;
});

/** Escena DORFic: bloques naranjas biselados, circuitos con nodos, panal y malla de alambre. */
const DorficScene: React.FC = () => (
  <svg className="skin-dorfic" viewBox="0 0 1600 1000" preserveAspectRatio="xMinYMax slice">
    <defs>
      <linearGradient id="dfOr" x2="0" y2="1">
        <stop stopColor="#ffb735" />
        <stop offset=".5" stopColor="#ff8a00" />
        <stop offset="1" stopColor="#ee5606" />
      </linearGradient>
      <linearGradient id="dfSteel" x2="0" y2="1">
        <stop className="df-steel-a" />
        <stop offset="1" className="df-steel-b" />
      </linearGradient>
      <radialGradient id="dfFlare">
        <stop stopColor="#fff" />
        <stop offset=".16" stopColor="#fff" stopOpacity=".8" />
        <stop offset="1" stopColor="#ffd9a3" stopOpacity="0" />
      </radialGradient>
    </defs>
    <g className="df-hexline">
      {honey(70, 40, 58, [[0, 0], [1, 0], [2, 0], [3, 0], [0, 1], [1, 1], [0, 2]]).map((p) => <polygon key={p} points={p} />)}
      {honey(1180, 330, 74, [[0, 0], [1, 0], [2, 0], [3, 0], [1, 1], [2, 1], [3, 1]]).map((p) => <polygon key={p} points={p} />)}
    </g>
    <path d="M0 640 H70 L150 720 H560 L640 800 H1000 L1090 890 H1600 V1000 H0Z" fill="url(#dfSteel)" />
    <path d="M0 716 H118 L200 798 H520 L604 882 H970 L1040 952 H1600 V1000 H0Z" fill="url(#dfOr)" />
    <path d="M0 716 H118 L200 798 H520 L604 882 H970 L1040 952 H1600" fill="none" stroke="#fff" strokeOpacity=".75" strokeWidth="2.5" />
    <path d="M0 800 H84 L176 892 H470 L546 968 H900" fill="none" stroke="#fff" strokeOpacity=".28" strokeWidth="26" />
    <path d="M1600 0 H1130 L1230 100 H1420 L1470 150 H1600Z" fill="url(#dfOr)" />
    <path className="df-wire" d="M1096 0 L1218 122 H1408 L1462 176 H1600" />
    <g className="df-wire">
      <path d="M0 604 H86 L166 684 H574 L654 764 H1010" />
      <path d="M0 572 H98 L128 602" />
      <path d="M300 684 L356 628 H470" />
      <path d="M700 764 L742 722 H860" />
    </g>
    <g className="df-node">
      <circle cx="134" cy="608" r="8" />
      <circle cx="478" cy="628" r="8" />
      <circle cx="868" cy="722" r="8" />
      <circle cx="1018" cy="764" r="8" />
    </g>
    <path className="df-pulse" pathLength="100" d="M0 604 H86 L166 684 H574 L654 764 H1010" />
    <path className="df-pulse df-pulse--b" pathLength="100" d="M0 572 H98 L128 602" />
    <g fill="none" stroke="#fff" strokeWidth="1.3" className="df-mesh">
      {MESH.map((d) => <path key={d} d={d} />)}
      {MESH_X.map((d) => <path key={d} d={d} />)}
    </g>
    <circle cx="1490" cy="905" r="230" fill="url(#dfFlare)" className="df-flare" />
    <g className="df-hexfill">
      {honey(64, 872, 38, [[0, 0], [1, 0], [2, 0], [0, 1], [1, -1]]).map((p, i) => (
        <polygon key={p} points={p} fillOpacity={i % 2 ? 0.34 : 0} />
      ))}
    </g>
    <g fill="none" stroke="#fff" strokeWidth="9" strokeLinejoin="miter">
      <path d="M300 916l26 26-26 26" />
      <path d="M326 916l26 26-26 26" strokeOpacity=".6" />
      <path d="M352 916l26 26-26 26" strokeOpacity=".3" />
    </g>
  </svg>
);

/** Fondo de las pieles Aero (paisaje + burbujas, y peces en los temas de agua) y DORFic (escena vectorial). Decorativo. */
export const SkinBackdrop: React.FC<SkinBackdropProps> = React.memo(({ skin, theme, onStage, busy, calm }) => (
  <div aria-hidden="true" className={`skin-bg skin-bg--${skin}`} data-busy={busy ? "" : undefined} data-calm={calm ? "" : undefined}>
    {skin === "dorfic" ? <DorficScene /> : onStage && (
      <>
        {(theme === "arrecife" || theme === "abisal") && <AquaLife deep={theme === "abisal"} busy={busy} calm={calm} />}
        <Bubbles busy={busy} calm={calm} />
      </>
    )}
  </div>
));
SkinBackdrop.displayName = "SkinBackdrop";
