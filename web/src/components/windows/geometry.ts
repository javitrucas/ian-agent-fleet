import type { WinRect } from "./types";

export const MAX_WINDOWS = 5;
export const MIN_W = 360;
export const MIN_H = 260;
export const SNAP_DIST = 16;

export interface Usable {
  l: number;
  t: number;
  r: number;
  b: number;
}

/** Zona donde viven las ventanas: respeta la navegación fija de cada diseño. */
export function usableArea(): Usable {
  const design = typeof document !== "undefined" ? document.documentElement.dataset.design : "teatro";
  // Visión tiene un dock lateral (≈ 100 px) y Juguete/Visión una píldora superior; Teatro, la cabecera clásica.
  return { l: design === "vision" ? 112 : 12, t: design === "teatro" ? 58 : 70, r: window.innerWidth - 12, b: window.innerHeight - 12 };
}

export function clamp(v: number, lo: number, hi: number): number {
  return Math.min(hi, Math.max(lo, v));
}

/** Rango permitido para la esquina superior izquierda: siempre queda a la vista un trozo de la barra de título. */
export function positionBounds(w: number, u = usableArea()) {
  return {
    minX: u.l - w + 150,
    maxX: window.innerWidth - 150,
    minY: u.t - 6,
    maxY: window.innerHeight - 56,
  };
}

export function clampRect(rect: WinRect, minW = MIN_W, minH = MIN_H): WinRect {
  const u = usableArea();
  const w = clamp(rect.w, minW, Math.max(minW, u.r - u.l));
  const h = clamp(rect.h, minH, Math.max(minH, u.b - u.t + 6));
  const b = positionBounds(w, u);
  return { w: Math.round(w), h: Math.round(h), x: Math.round(clamp(rect.x, b.minX, b.maxX)), y: Math.round(clamp(rect.y, b.minY, b.maxY)) };
}

/** Imán: pega la ventana a los bordes de la pantalla y a los de las demás ventanas visibles. */
export function snapPosition(x: number, y: number, w: number, h: number, others: WinRect[]): [number, number] {
  const u = usableArea();
  const xs = [u.l, u.r - w];
  const ys = [u.t, u.b - h];
  for (const o of others) {
    xs.push(o.x + o.w, o.x - w, o.x, o.x + o.w - w);
    ys.push(o.y + o.h, o.y - h, o.y, o.y + o.h - h);
  }
  let bx = SNAP_DIST;
  let by = SNAP_DIST;
  let nx = x;
  let ny = y;
  for (const c of xs) {
    const d = Math.abs(c - x);
    if (d < bx) {
      bx = d;
      nx = c;
    }
  }
  for (const c of ys) {
    const d = Math.abs(c - y);
    if (d < by) {
      by = d;
      ny = c;
    }
  }
  return [nx, ny];
}

const KEY = "ian.windows.v1";

interface Stored {
  rects: Record<string, WinRect>;
  snap: boolean;
}

export function readStored(): Stored {
  try {
    const raw = JSON.parse(window.localStorage.getItem(KEY) || "{}") as Partial<Stored>;
    return { rects: raw.rects && typeof raw.rects === "object" ? raw.rects : {}, snap: raw.snap !== false };
  } catch {
    return { rects: {}, snap: true };
  }
}

export function writeStored(next: Partial<Stored>) {
  try {
    window.localStorage.setItem(KEY, JSON.stringify({ ...readStored(), ...next }));
  } catch {
    /* sin almacenamiento: solo en memoria */
  }
}

export function isRect(v: unknown): v is WinRect {
  const r = v as WinRect;
  return !!r && [r.x, r.y, r.w, r.h].every((n) => typeof n === "number" && Number.isFinite(n));
}
