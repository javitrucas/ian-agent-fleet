import React, { useEffect, useRef } from "react";
import balloonA from "../../assets/props/globo-a.webp";
import balloonB from "../../assets/props/globo-b.webp";

/** Lo que se mueve en Pradera y Boreal: globos aerostáticos a la deriva. Decorativo. */

/* s: ancho en px · v: px/s · x, y: sitio de partida (fracción del escenario) */
const BALLOONS = [
  { src: balloonA, ratio: 1.27, s: 78, v: 5, x: 0.86, y: 0.36 },
  { src: balloonB, ratio: 1.308, s: 46, v: 3.2, x: 0.1, y: 0.4 },
];

export const SkyLife: React.FC<{ busy: boolean; calm: boolean }> = ({ busy, calm }) => {
  const root = useRef<HTMLDivElement | null>(null);
  const busyRef = useRef(busy);
  busyRef.current = busy;

  useEffect(() => {
    const host = root.current;
    if (!host) return;
    const area = () => {
      const r = document.querySelector(".stage-aside")?.getBoundingClientRect();
      const wide = window.innerWidth >= 768;
      if (!r?.width) return { l: 0, t: 0, w: window.innerWidth, h: window.innerHeight, k: 0.5 };
      return { l: r.left, t: r.top, w: r.width, h: r.height, k: wide ? Math.min(1.2, Math.max(0.7, r.width / 600)) : 0.55 };
    };
    let box = area();
    const balloons = Array.from(host.querySelectorAll<HTMLElement>(".sky-balloon")).map((el, i) => ({ ...BALLOONS[i], el, u: BALLOONS[i].x }));
    const paintBalloon = (b: (typeof balloons)[number], now: number) => {
      const w = b.s * box.k;
      b.el.style.width = `${w}px`;
      b.el.style.transform = `translate3d(${(box.l + box.w * b.u - w / 2).toFixed(1)}px, ${(box.t + box.h * b.y - w * 0.6 + Math.sin(now / 3100 + b.x * 9) * 9).toFixed(1)}px, 0) rotate(${(Math.sin(now / 2700 + b.y * 7) * 1.8).toFixed(2)}deg)`;
    };
    const layout = () => {
      box = area();
      balloons.forEach((b) => paintBalloon(b, 0));
    };
    layout();
    window.addEventListener("resize", layout);
    const stage = document.querySelector(".stage-aside");
    const ro = stage && typeof ResizeObserver !== "undefined" ? new ResizeObserver(layout) : null;
    if (stage) ro?.observe(stage);
    const stopLayout = () => {
      window.removeEventListener("resize", layout);
      ro?.disconnect();
    };
    if (calm) return stopLayout;

    let raf = 0;
    let last = 0;
    const tick = (now: number) => {
      raf = requestAnimationFrame(tick);
      const dt = Math.min(0.05, (now - (last || now)) / 1000);
      last = now;
      for (const b of balloons) {
        b.u += ((b.v * box.k) / Math.max(1, box.w)) * dt * (busyRef.current ? 2.4 : 1);
        if (b.u > 1.15) b.u = -0.15;
        paintBalloon(b, now);
      }
    };
    raf = requestAnimationFrame(tick);
    return () => {
      cancelAnimationFrame(raf);
      stopLayout();
    };
  }, [calm]);

  return (
    <div ref={root} className="sky-life">
      {BALLOONS.map((b) => (
        <img key={b.src} src={b.src} alt="" className="sky-balloon" />
      ))}
    </div>
  );
};
