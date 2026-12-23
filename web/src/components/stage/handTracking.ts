/** De los 21 puntos de cada mano a un cursor que agarra. Sin DOM: solo números. */
export type Landmarks = [number, number][];

/** Huesos para dibujar la mano: pares de puntos. */
export const BONES = [
  [0, 1], [1, 2], [2, 3], [3, 4], [0, 5], [5, 6], [6, 7], [7, 8], [5, 9], [9, 10], [10, 11], [11, 12],
  [9, 13], [13, 14], [14, 15], [15, 16], [13, 17], [0, 17], [17, 18], [18, 19], [19, 20],
];

export interface Hand {
  id: number;
  /** Posición en pantalla, de 0 a 1. */
  x: number;
  y: number;
  /** Mano cerrada o pellizcando: las dos cosas agarran, porque cada persona hace una. */
  holding: boolean;
}

/** Zona de la imagen que recorre toda la pantalla: así se llega a las esquinas sin sacar la mano del encuadre. */
const REGION = { left: 0.2, right: 0.8, top: 0.25, bottom: 0.8 };
const PINCH_ON = 0.32;
const PINCH_OFF = 0.42;
const LOST_MS = 350;
const SAME_HAND = 0.3;
const [WRIST, THUMB_TIP, INDEX_MCP, INDEX_TIP, MIDDLE_MCP, PINKY_MCP] = [0, 4, 5, 8, 9, 17];
/** Los nudillos: a diferencia de los dedos, casi no se mueven al cerrar la mano, y el cursor no salta. */
const KNUCKLES = [5, 9, 13, 17];

const clamp = (v: number) => Math.max(0, Math.min(1, v));

/** Filtro One Euro: quieto cuando la mano está quieta y sin retraso cuando se mueve. */
class Smooth {
  private value: number | null = null;
  private speed = 0;

  next(raw: number, dt: number): number {
    if (this.value === null || dt <= 0) return (this.value ??= raw);
    const blend = (cutoff: number) => 1 / (1 + 1 / (2 * Math.PI * cutoff * dt));
    this.speed += ((raw - this.value) / dt - this.speed) * blend(1);
    this.value += (raw - this.value) * blend(1.3 + 7 * Math.abs(this.speed));
    return this.value;
  }
}

export function readPose(hand: Landmarks, aspect: number) {
  const d = (a: number, b: number) => Math.hypot((hand[a][0] - hand[b][0]) * aspect, hand[a][1] - hand[b][1]);
  const palm = Math.max(d(WRIST, MIDDLE_MCP), 1.3 * d(INDEX_MCP, PINKY_MCP), 1e-6);
  const folded = [8, 12, 16, 20].filter((tip) => d(tip, WRIST) < d(tip - 2, WRIST)).length;
  return {
    palm, folded,
    gap: d(THUMB_TIP, INDEX_TIP) / palm,
  };
}

interface Tracked extends Hand {
  palm: [number, number];
  seen: number;
  smoothX: Smooth;
  smoothY: Smooth;
  /** Fotogramas seguidos en los que la mano parece haber cambiado entre abierta y cerrada. */
  changing: number;
}

export class HandTracker {
  private hands: Tracked[] = [];
  private nextId = 1;
  private last = 0;

  update(found: Landmarks[], view: { aspect: number; mirrored: boolean }, now: number): Hand[] {
    const fresh: Landmarks[] = [];
    for (const hand of found) {
      // A veces el modelo devuelve la misma mano dos veces.
      const { palm } = readPose(hand, view.aspect);
      const twin = fresh.some((other) => Math.hypot(
        (other[MIDDLE_MCP][0] - hand[MIDDLE_MCP][0]) * view.aspect, other[MIDDLE_MCP][1] - hand[MIDDLE_MCP][1]) < palm * 0.5);
      if (!twin) fresh.push(hand);
    }
    const pairs = this.hands.flatMap((hand) => fresh.map((points) => ({
      hand, points, away: Math.hypot(points[MIDDLE_MCP][0] - hand.palm[0], points[MIDDLE_MCP][1] - hand.palm[1]),
    }))).filter(({ away }) => away < SAME_HAND).sort((a, b) => a.away - b.away);
    const known = new Set<Tracked>();
    const used = new Set<Landmarks>();
    for (const { hand, points } of pairs) {
      if (known.has(hand) || used.has(points)) continue;
      known.add(hand);
      used.add(points);
      this.read(hand, points, view, now);
    }
    // En un aparato lento, un solo fotograma fallido ya pasaría del margen.
    const margin = Math.max(LOST_MS, 2.2 * Math.min(400, now - this.last));
    this.last = now;
    this.hands = this.hands.filter((hand) => now - hand.seen <= margin);
    for (const points of fresh) {
      if (used.has(points)) continue;
      const hand: Tracked = {
        id: this.nextId++, x: 0, y: 0, holding: false, palm: points[MIDDLE_MCP], seen: now,
        smoothX: new Smooth(), smoothY: new Smooth(), changing: 0,
      };
      this.read(hand, points, view, now);
      this.hands.push(hand);
    }
    return this.hands.map(({ id, x, y, holding }) => ({ id, x, y, holding }));
  }

  private read(hand: Tracked, points: Landmarks, { aspect, mirrored }: { aspect: number; mirrored: boolean }, now: number) {
    const dt = (now - hand.seen) / 1000;
    hand.seen = now;
    hand.palm = points[MIDDLE_MCP];
    const { gap, folded } = readPose(points, aspect);
    const holding = hand.holding ? gap < PINCH_OFF || folded >= 3 : gap < PINCH_ON || folded === 4;
    // Dos fotogramas seguidos: uno suelto suele ser un error de lectura.
    hand.changing = holding === hand.holding ? 0 : hand.changing + 1;
    if (hand.changing >= 2) {
      hand.holding = holding;
      hand.changing = 0;
    }
    const middle = (axis: 0 | 1) => KNUCKLES.reduce((sum, i) => sum + points[i][axis], 0) / KNUCKLES.length;
    const rawX = middle(0);
    hand.x = hand.smoothX.next(clamp(((mirrored ? 1 - rawX : rawX) - REGION.left) / (REGION.right - REGION.left)), dt);
    hand.y = hand.smoothY.next(clamp((middle(1) - REGION.top) / (REGION.bottom - REGION.top)), dt);
  }
}
