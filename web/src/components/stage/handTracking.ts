/** De los 21 puntos de cada mano a un cursor con pellizco y puño. Sin DOM: solo números. */
export type Landmarks = [number, number][];

export interface Hand {
  id: number;
  /** Posición en pantalla, de 0 a 1. */
  x: number;
  y: number;
  pinching: boolean;
  fist: boolean;
}

/** Zona de la imagen que recorre toda la pantalla: así se llega a las esquinas sin sacar la mano del encuadre. */
const REGION = { left: 0.15, right: 0.85, top: 0.2, bottom: 0.78 };
const PINCH_ON = 0.28;
const PINCH_OFF = 0.42;
const FIST_FRAMES = 2;
const LOST_MS = 250;
/** Cerrar la mano mueve el cursor: vale el sitio al que apuntaba justo antes. */
const REWIND_MS = 200;
const SAME_HAND = 0.3;
const [WRIST, THUMB_TIP, INDEX_MCP, INDEX_TIP, MIDDLE_MCP, PINKY_MCP] = [0, 4, 5, 8, 9, 17];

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
    closed: folded === 4 && d(INDEX_TIP, WRIST) < 1.15 * d(INDEX_MCP, WRIST),
  };
}

interface Tracked extends Hand {
  palm: [number, number];
  seen: number;
  smoothX: Smooth;
  smoothY: Smooth;
  closedFrames: number;
  trail: { at: number; x: number; y: number }[];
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
        id: this.nextId++, x: 0, y: 0, pinching: false, fist: false, palm: points[MIDDLE_MCP], seen: now,
        smoothX: new Smooth(), smoothY: new Smooth(), closedFrames: 0, trail: [],
      };
      this.read(hand, points, view, now);
      this.hands.push(hand);
    }
    return this.hands.map(({ id, x, y, pinching, fist }) => ({ id, x, y, pinching, fist }));
  }

  private read(hand: Tracked, points: Landmarks, { aspect, mirrored }: { aspect: number; mirrored: boolean }, now: number) {
    const dt = (now - hand.seen) / 1000;
    hand.seen = now;
    hand.palm = points[MIDDLE_MCP];
    const pose = readPose(points, aspect);
    hand.closedFrames = pose.closed && !hand.pinching ? hand.closedFrames + 1 : 0;
    const wasFist = hand.fist;
    hand.fist = wasFist ? pose.folded >= 3 : hand.closedFrames >= FIST_FRAMES;
    // Mientras parece un puño no se empieza un pellizco, pero un pellizco en marcha nunca pasa a puño.
    hand.pinching = !hand.fist && (hand.pinching ? pose.gap < PINCH_OFF : pose.gap < PINCH_ON && !pose.closed);

    const rawX = (points[THUMB_TIP][0] + points[INDEX_TIP][0]) / 2;
    const rawY = (points[THUMB_TIP][1] + points[INDEX_TIP][1]) / 2;
    const x = hand.smoothX.next(clamp(((mirrored ? 1 - rawX : rawX) - REGION.left) / (REGION.right - REGION.left)), dt);
    const y = hand.smoothY.next(clamp((rawY - REGION.top) / (REGION.bottom - REGION.top)), dt);
    if (hand.fist) {
      if (!wasFist) {
        const before = hand.trail.filter(({ at }) => at <= now - REWIND_MS).pop() ?? hand.trail[0];
        if (before) [hand.x, hand.y] = [before.x, before.y];
        hand.trail = [];
      }
      return;
    }
    [hand.x, hand.y] = [x, y];
    hand.trail = [...hand.trail.filter(({ at }) => at > now - 600), { at: now, x, y }];
  }
}
