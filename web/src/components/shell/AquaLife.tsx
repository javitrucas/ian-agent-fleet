import React, { useEffect, useRef } from "react";
import payaso from "../../assets/aqua/payaso.webp";
import cirujano from "../../assets/aqua/cirujano.webp";
import limon from "../../assets/aqua/limon.webp";
import mariposa from "../../assets/aqua/mariposa.webp";
import idolo from "../../assets/aqua/idolo.webp";
import labios from "../../assets/aqua/labios.webp";
import leon from "../../assets/aqua/leon.webp";
import betta from "../../assets/aqua/betta.webp";
import tortuga from "../../assets/aqua/tortuga.webp";
import medusa from "../../assets/aqua/medusa.webp";
import dolphin from "../../assets/aqua/delfin.webp";

/**
 * Vida submarina de los temas acuáticos de Aero (Arrecife y Abisal). Decorativa.
 * Los peces (fotos reales, con el cuerpo ondulando) nadan por el escenario; si tocas el agua cae comida y acuden, y si tocas a uno, huye.
 */

type Species = "payaso" | "cirujano" | "mariposa" | "limon" | "idolo" | "labios" | "leon" | "tortuga" | "betta" | "medusa";

/* Fotos recortadas (dominio público / CC0; ver src/assets/aqua/CREDITOS.md). Todas miran a la derecha.
   flex: cuánto cuerpo ondula, contando desde la cola · amp: cuánto se encoge la cola al girarla */
const ART: Record<Species, { src: string; ratio: number; flex: number; amp: number }> = {
  payaso: { src: payaso, ratio: 0.450, flex: 0.6, amp: 0.5 },
  cirujano: { src: cirujano, ratio: 0.366, flex: 0.55, amp: 0.5 },
  limon: { src: limon, ratio: 0.589, flex: 0.5, amp: 0.5 },
  mariposa: { src: mariposa, ratio: 0.804, flex: 0.42, amp: 0.45 },
  idolo: { src: idolo, ratio: 0.757, flex: 0.42, amp: 0.45 },
  labios: { src: labios, ratio: 0.312, flex: 0.6, amp: 0.5 },
  leon: { src: leon, ratio: 0.729, flex: 0.45, amp: 0.28 },
  betta: { src: betta, ratio: 0.754, flex: 0.72, amp: 0.34 },
  tortuga: { src: tortuga, ratio: 0.443, flex: 0.3, amp: 0.05 },
  medusa: { src: medusa, ratio: 2.200, flex: 0, amp: 0 },
};

/** Láminas verticales en que se parte la foto para que el cuerpo ondule. */
const SLICES = 26;
/** Redibujar el cuerpo cuesta mucho más que moverlo: el lienzo va a unas 24 imágenes por segundo y la posición, a las de la pantalla. */
const REDRAW_MS = 40;

const photos = new Map<Species, HTMLImageElement>();
const photo = (kind: Species) => {
  let img = photos.get(kind);
  if (!img) {
    img = new Image();
    img.decoding = "async";
    img.src = ART[kind].src;
    photos.set(kind, img);
  }
  return img;
};

/** Dibuja el pez con la cola a medio batir: una onda recorre el cuerpo y muere antes de la cabeza. */
function drawFish(cv: HTMLCanvasElement, kind: Species, w: number, ph: number, deep: boolean) {
  const img = photo(kind);
  const g = cv.getContext("2d");
  if (!g || !img.complete || !img.naturalWidth) return;
  const { ratio } = ART[kind];
  const dpr = Math.min(2, window.devicePixelRatio || 1);
  const W = Math.round(w * dpr);
  const pad = Math.round(W * 0.05);
  const H = Math.round(W * ratio);
  if (cv.width !== W || cv.height !== H + pad * 2) {
    cv.width = W;
    cv.height = H + pad * 2;
  } else g.clearRect(0, 0, cv.width, cv.height);
  const sh = img.naturalHeight;
  if (kind === "medusa") {
    // Campana arriba y tentáculos que ondean: láminas horizontales.
    const rows = SLICES * 2;
    const rh = sh / rows;
    const beat = Math.sin(ph);
    for (let r = 0; r < rows; r++) {
      const u = r / rows;
      const k = u < 0.36 ? 1 - beat * 0.05 * (0.4 + u * 2) : 1;
      const dx = Math.sin(ph * 0.8 - u * 6) * W * 0.07 * Math.max(0, u - 0.3);
      const y = pad + (H * r) / rows;
      g.drawImage(img, 0, r * rh, img.naturalWidth, rh, (W * 0.94 * (1 - k)) / 2 + W * 0.03 + dx, y, W * 0.94 * k, H / rows + 0.8);
    }
    return;
  }
  drawBody(g, img, kind, W, H, pad, ph);
  // De noche, a media luz. Se pinta aquí y no con un filtro CSS, que habría que recalcular en cada fotograma.
  if (deep && kind !== "betta") {
    g.globalCompositeOperation = "source-atop";
    g.fillStyle = "rgba(2, 14, 44, 0.24)";
    g.fillRect(0, 0, cv.width, cv.height);
    g.globalCompositeOperation = "source-over";
  }
}

function drawBody(g: CanvasRenderingContext2D, img: HTMLImageElement, kind: Species, W: number, H: number, pad: number, ph: number) {
  const { flex, amp } = ART[kind];
  const sw = img.naturalWidth / SLICES;
  const sh = img.naturalHeight;
  // De la cabeza (derecha) a la cola: cada lámina se estrecha según gira hacia el fondo.
  let x = W - 2;
  for (let n = SLICES - 1; n >= 0; n--) {
    const u = (n + 0.5) / SLICES;
    const t = Math.max(0, 1 - u / flex);
    const bend = t * t;
    const wave = Math.sin(ph - t * 2.2);
    const width = (W / SLICES) * (1 - amp * bend * (0.5 + 0.5 * wave));
    x -= width;
    g.drawImage(img, n * sw, 0, sw, sh, x, pad + Math.cos(ph - t * 2.2) * bend * W * 0.03, width + 0.8, H);
  }
}

/* s: ancho en px · v: velocidad de crucero en px/s · x, y: sitio de partida (fracción del agua) */
type FishSpec = { kind: Species; s: number; v: number; x: number; y: number };
const REEF: FishSpec[] = [
  { kind: "tortuga", s: 168, v: 17, x: 0.14, y: 0.13 },
  { kind: "cirujano", s: 118, v: 38, x: 0.06, y: 0.5 },
  { kind: "labios", s: 122, v: 27, x: 0.94, y: 0.36 },
  { kind: "idolo", s: 92, v: 25, x: 0.88, y: 0.56 },
  { kind: "payaso", s: 84, v: 33, x: 0.6, y: 0.62 },
  { kind: "payaso", s: 60, v: 36, x: 0.7, y: 0.67 },
  { kind: "limon", s: 74, v: 30, x: 0.22, y: 0.62 },
  { kind: "limon", s: 54, v: 32, x: 0.12, y: 0.68 },
  { kind: "mariposa", s: 76, v: 24, x: 0.9, y: 0.12 },
  { kind: "mariposa", s: 58, v: 25, x: 0.8, y: 0.2 },
];
const DEEP: FishSpec[] = [
  { kind: "betta", s: 158, v: 20, x: 0.84, y: 0.6 },
  { kind: "medusa", s: 66, v: 9, x: 0.1, y: 0.4 },
  { kind: "medusa", s: 42, v: 7, x: 0.9, y: 0.24 },
  { kind: "medusa", s: 32, v: 6, x: 0.78, y: 0.12 },
  { kind: "leon", s: 128, v: 15, x: 0.16, y: 0.64 },
  { kind: "cirujano", s: 92, v: 32, x: 0.3, y: 0.56 },
  { kind: "idolo", s: 74, v: 24, x: 0.92, y: 0.46 },
  { kind: "payaso", s: 58, v: 34, x: 0.5, y: 0.7 },
];

type Swimmer = FishSpec & { el: HTMLElement; cv: HTMLCanvasElement; px: number; py: number; vx: number; vy: number; face: number; dir: 1 | -1; ph: number; lane: number; scared: number; hidden: boolean; drawn: number };
type Flake = { el: HTMLElement; x: number; y: number; vy: number; ph: number };

/** Lo que no es agua: los controles y las ventanas se quedan con su clic. */
const NOT_WATER = "button, a, input, textarea, [role='separator'], .chat-shell, .drawer-panel, .modal-panel, .ian-win, .jg-top, .mhead, .mtab, .glass-dropdown, .cmdk";
const MAX_FLAKES = 18;
/** Altura del siguiente paseo: a menudo por el hueco libre entre Ian y el equipo, donde mejor se ven. */
const newLane = () => (Math.random() < 0.45 ? 0.52 + Math.random() * 0.16 : 0.06 + Math.random() * 0.76);

export const AquaLife: React.FC<{ deep: boolean; busy: boolean; calm: boolean }> = ({ deep, busy, calm }) => {
  const root = useRef<HTMLDivElement | null>(null);
  const water = useRef<HTMLDivElement | null>(null);
  const leap = useRef<HTMLDivElement | null>(null);
  const busyRef = useRef(busy);
  const fish = deep ? DEEP : REEF;

  // Al acabar un turno, un delfín salta sobre la línea del agua.
  useEffect(() => {
    const ended = busyRef.current && !busy;
    busyRef.current = busy;
    if (!ended || calm || !leap.current) return;
    leap.current.classList.remove("is-leaping");
    void leap.current.offsetWidth;
    leap.current.classList.add("is-leaping");
  }, [busy, calm]);

  useEffect(() => {
    const host = root.current;
    if (!host) return;
    /** El agua visible: el escenario, por debajo de la superficie. */
    const area = () => {
      const stage = document.querySelector(".stage-aside")?.getBoundingClientRect();
      const surface = water.current?.getBoundingClientRect().top ?? 0;
      const wide = window.innerWidth >= 768;
      const l = stage?.width ? stage.left : 0;
      const r = stage?.width ? stage.right : window.innerWidth;
      const t = Math.max(surface + 14, stage?.height ? stage.top : 0);
      const b = stage?.height ? stage.bottom : window.innerHeight;
      // En el móvil el escenario es una franja: peces más pequeños.
      return { l, r, t, b: Math.max(b, t + 60), k: wide ? Math.min(1.15, Math.max(0.7, (r - l) / 620)) : 0.5 };
    };
    let box = area();
    const flakes: Flake[] = [];
    const list: Swimmer[] = Array.from(host.querySelectorAll<HTMLElement>(".aq-fish")).map((el, i) => {
      const f = fish[i];
      const dir = f.x < 0.5 ? 1 : -1;
      return { ...f, el, cv: el.querySelector("canvas") as HTMLCanvasElement, px: box.l + (box.r - box.l) * f.x, py: box.t + (box.b - box.t) * f.y, vx: f.v * dir, vy: 0, face: dir, dir, ph: i * 1.7, lane: f.y, scared: 0, hidden: false, drawn: 0 };
    });
    /** `now` a 0: redibujar siempre (tamaño nuevo, foto recién llegada). */
    const paint = (f: Swimmer, now = 0) => {
      if (f.hidden) return;
      const w = f.s * box.k;
      const h = w * ART[f.kind].ratio + w * 0.1;
      if (!now) f.el.style.width = `${w}px`;
      const tilt = f.kind === "medusa" ? Math.sin(f.ph * 0.4) * 6 : Math.max(-24, Math.min(24, (f.vy / (Math.abs(f.vx) + 24)) * 40)) * Math.sign(f.face || 1);
      const face = f.kind === "medusa" ? 1 : Math.abs(f.face) < 0.14 ? 0.14 * Math.sign(f.face || 1) : f.face;
      f.el.style.transform = `translate3d(${(f.px - w / 2).toFixed(1)}px, ${(f.py - h / 2).toFixed(1)}px, 0) rotate(${tilt.toFixed(1)}deg) scaleX(${face.toFixed(3)})`;
      if (now && now - f.drawn < REDRAW_MS) return;
      f.drawn = now;
      drawFish(f.cv, f.kind, w, f.ph, deep);
    };
    // En el móvil el CSS esconde medio banco: esos ni se mueven ni se dibujan.
    const checkHidden = () => list.forEach((f) => (f.hidden = getComputedStyle(f.el).display === "none"));
    checkHidden();
    list.forEach((f) => paint(f));
    // Quietos (vida apagada) no hay bucle que los repinte cuando llega la foto.
    const ready = () => list.forEach((f) => paint(f));
    for (const k of new Set(list.map((f) => f.kind))) if (!photo(k).complete) photo(k).addEventListener("load", ready, { once: true });
    const onResize = () => {
      const old = box;
      box = area();
      checkHidden();
      for (const f of list) {
        f.px = box.l + ((f.px - old.l) / Math.max(1, old.r - old.l)) * (box.r - box.l);
        f.py = box.t + ((f.py - old.t) / Math.max(1, old.b - old.t)) * (box.b - box.t);
        paint(f);
      }
    };
    window.addEventListener("resize", onResize);
    // El separador también cambia el ancho del escenario.
    const stageEl = document.querySelector(".stage-aside");
    const ro = stageEl && typeof ResizeObserver !== "undefined" ? new ResizeObserver(onResize) : null;
    if (stageEl) ro?.observe(stageEl);
    const stopLayout = () => {
      window.removeEventListener("resize", onResize);
      ro?.disconnect();
      for (const f of list) photo(f.kind).removeEventListener("load", ready);
    };
    if (calm) return stopLayout;

    const drop = (x: number, y: number) => {
      for (let i = 0; i < 5; i++) {
        if (flakes.length >= MAX_FLAKES) {
          flakes.shift()?.el.remove();
        }
        const el = document.createElement("i");
        el.className = "aq-flake";
        host.appendChild(el);
        flakes.push({ el, x: x + (Math.random() - 0.5) * 46, y: y + (Math.random() - 0.5) * 18, vy: 13 + Math.random() * 12, ph: Math.random() * 6 });
      }
    };
    const onDown = (e: PointerEvent) => {
      if (e.button !== 0) return;
      if ((e.target as Element | null)?.closest?.(NOT_WATER)) return;
      const { clientX: x, clientY: y } = e;
      if (x < box.l || x > box.r || y < box.t || y > box.b) return;
      // Una burbuja bajo el dedo estalla (SkinBackdrop); no echa comida además.
      for (const b of document.querySelectorAll(".skin-bubble__skin")) {
        const r = b.getBoundingClientRect();
        if (Math.hypot(x - r.left - r.width / 2, y - r.top - r.height / 2) <= Math.max(r.width / 2, 16)) return;
      }
      const hit = list.find((f) => Math.abs(x - f.px) < Math.max(22, (f.s * box.k) / 2) && Math.abs(y - f.py) < Math.max(20, f.s * box.k * 0.4));
      if (!hit) return drop(x, y);
      for (const f of list) {
        const d = Math.hypot(f.px - x, f.py - y);
        if (f !== hit && d > 90) continue;
        f.scared = 1;
        f.dir = f.px >= x ? 1 : -1;
        f.vy = (f.py >= y ? 1 : -1) * 60;
      }
    };
    window.addEventListener("pointerdown", onDown, { passive: true });

    let raf = 0;
    let last = 0;
    const tick = (now: number) => {
      raf = requestAnimationFrame(tick);
      const dt = Math.min(0.05, (now - (last || now)) / 1000);
      last = now;
      for (let i = flakes.length - 1; i >= 0; i--) {
        const k = flakes[i];
        k.ph += dt * 2.4;
        k.y += k.vy * dt;
        k.x += Math.sin(k.ph) * 9 * dt;
        if (k.y > box.b) {
          k.el.remove();
          flakes.splice(i, 1);
        } else k.el.style.transform = `translate3d(${k.x.toFixed(1)}px, ${k.y.toFixed(1)}px, 0) rotate(${(k.ph * 50).toFixed(0)}deg)`;
      }
      const hurry = busyRef.current ? 1.7 : 1;
      for (const f of list) {
        if (f.hidden) continue;
        const w = f.s * box.k;
        f.scared = Math.max(0, f.scared - dt * 0.8);
        if (f.kind === "medusa") {
          // Late: impulso hacia arriba y caída lenta.
          f.ph += dt * 2;
          f.px += f.vx * dt * 0.6 + Math.sin(f.ph * 0.3) * 4 * dt;
          f.py += (Math.max(0, Math.sin(f.ph)) * -15 + 5 - f.scared * 70) * dt;
          if (f.py < box.t + w) f.py += 12 * dt;
          if (f.px > box.r - w / 2) f.vx = -f.v;
          if (f.px < box.l + w / 2) f.vx = f.v;
          paint(f, now);
          continue;
        }
        let food: Flake | null = null;
        if (!f.scared) {
          let best = 420;
          for (const k of flakes) {
            const d = Math.hypot(k.x - f.px, k.y - f.py);
            if (d < best) {
              best = d;
              food = k;
            }
          }
        }
        let tx: number;
        let ty: number;
        if (food) {
          const mouth = f.px + f.dir * w * 0.42;
          if (Math.abs(food.x - f.px) > w * 0.3) f.dir = food.x > f.px ? 1 : -1;
          const d = Math.hypot(food.x - mouth, food.y - f.py);
          tx = ((food.x - mouth) / (d + 1)) * f.v * 2.7;
          ty = ((food.y - f.py) / (d + 1)) * f.v * 2.7;
          if (d < Math.max(9, w * 0.14)) {
            food.el.remove();
            flakes.splice(flakes.indexOf(food), 1);
          }
        } else {
          // Sale del todo por un lado antes de dar la vuelta, y vuelve a otra altura.
          if (f.px > box.r + w * 0.7 && f.dir > 0) {
            f.dir = -1;
            f.lane = newLane();
          } else if (f.px < box.l - w * 0.7 && f.dir < 0) {
            f.dir = 1;
            f.lane = newLane();
          }
          tx = f.dir * f.v * hurry * (1 + f.scared * 6);
          ty = (box.t + (box.b - box.t) * f.lane + Math.sin(now / 2600 + f.x * 9) * 16 - f.py) * 0.5;
          ty = Math.max(-26, Math.min(26, ty));
        }
        const ease = 1 - Math.exp(-dt * (food || f.scared ? 5 : 1.8));
        f.vx += (tx - f.vx) * ease;
        f.vy += (ty - f.vy) * ease;
        f.px += f.vx * dt;
        f.py = Math.max(box.t + w * 0.3, Math.min(box.b - w * 0.2, f.py + f.vy * dt));
        f.face += (f.dir - f.face) * (1 - Math.exp(-dt * 7));
        f.ph += dt * (f.kind === "tortuga" ? 1.5 : 3 + Math.hypot(f.vx, f.vy) * 0.075);
        paint(f, now);
      }
    };
    raf = requestAnimationFrame(tick);
    return () => {
      cancelAnimationFrame(raf);
      window.removeEventListener("pointerdown", onDown);
      stopLayout();
      flakes.forEach((k) => k.el.remove());
    };
  }, [calm, deep, fish]);

  return (
    <div ref={root} className="aq-life">
      <div ref={water} className="aq-surface" />
      <div ref={leap} className="aq-leap">
        <img src={dolphin} alt="" />
      </div>
      {fish.map((f, i) => (
        <div key={`${deep}-${i}`} className={`aq-fish aq-fish--${f.kind} ${i >= 5 ? "aq-fish--extra" : ""}`}>
          <canvas />
        </div>
      ))}
    </div>
  );
};
