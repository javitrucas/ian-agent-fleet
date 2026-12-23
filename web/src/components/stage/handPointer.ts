import type { Hand, Landmarks } from "./handTracking";

const DEAD_ZONE = 34;
/** Al cerrar la mano el cursor se mueve un poco: hasta que se asienta no cuenta como arrastre. */
const SETTLE_MS = 300;
const TAP_MS = 900;
const BUTTON_SLIP = 45;
/** Los botones atraen el cursor: en el aire no se afina como con un dedo. */
const BUTTON_REACH = 14;
const FOLLOW_MS = 45;
/** Lejos de los identificadores que reparte el navegador a ratones y dedos. */
const POINTER_ID = 90000;

interface Anchor { restX: number; restY: number; since: number }
/** Dedos (cadenas de puntos) y contorno de la palma, para dibujar la mano. */
const FINGERS = [[1, 2, 3, 4], [5, 6, 7, 8], [9, 10, 11, 12], [13, 14, 15, 16], [17, 18, 19, 20]];
const PALM = [0, 1, 2, 5, 9, 13, 17];
/** Cerrar la mano un poco antes de llegar al panel, o casi encima, también lo agarra. */
const LATE_MS = 700;
const PANEL_REACH = 60;
const HAND_BOX = 380;

/** Silueta de la mano con su contorno; la transparencia la pone el CSS para que los dedos no se marquen al cruzarse. */
function drawHand(canvas: HTMLCanvasElement, shape: Landmarks, size: number) {
  const ratio = Math.min(2, devicePixelRatio || 1);
  if (canvas.width !== HAND_BOX * ratio) canvas.width = canvas.height = HAND_BOX * ratio;
  const pen = canvas.getContext("2d");
  if (!pen) return;
  pen.setTransform(ratio * size, 0, 0, ratio * size, (canvas.width / 2), (canvas.height / 2));
  pen.clearRect(-9, -9, 18, 18);
  pen.lineCap = pen.lineJoin = "round";
  const { color, borderTopColor } = getComputedStyle(canvas);
  for (const [paint, extra] of [[borderTopColor, 0.07], [color, 0]] as const) {
    pen.strokeStyle = pen.fillStyle = paint;
    pen.lineWidth = 0.24 + extra;
    pen.beginPath();
    for (const finger of FINGERS) finger.forEach((i, at) => (at ? pen.lineTo(...shape[i]) : pen.moveTo(...shape[i])));
    pen.stroke();
    pen.beginPath();
    PALM.forEach((i, at) => (at ? pen.lineTo(...shape[i]) : pen.moveTo(...shape[i])));
    pen.closePath();
    pen.fill();
    pen.stroke();
  }
}

type Hold =
  | Anchor & { kind: "panel"; panel: Element; x: number; y: number; slipX: number; slipY: number; free: boolean }
  | { kind: "scroll"; box: Element; y: number }
  | Anchor & { kind: "press"; target: HTMLElement };

interface Cursor {
  hand: Hand;
  el: HTMLElement;
  canvas: HTMLCanvasElement;
  shape: Landmarks;
  x: number;
  y: number;
  hold: Hold | null;
  held: boolean;
  closedAt: number;
  aim: Element | null;
}

/**
 * Convierte las manos en punteros sobre la pantalla de la llamada: los paneles reciben los mismos eventos
 * que con un dedo. Un solo bucle rAF escribe directo en el DOM, sin pasar por React.
 */
export class HandPointer {
  private cursors = new Map<number, Cursor>();
  private raf = 0;
  private last = performance.now();

  constructor(private layer: HTMLElement, private host: HTMLElement, private onGrab?: (what: string) => void) {
    this.raf = requestAnimationFrame(this.frame);
  }

  setHands(hands: Hand[]) {
    const alive = new Set(hands.map(({ id }) => id));
    for (const [id, cursor] of this.cursors) if (!alive.has(id)) this.drop(id, cursor);
    for (const hand of hands) {
      const cursor = this.cursors.get(hand.id);
      if (cursor) {
        cursor.hand = hand;
        continue;
      }
      const el = document.createElement("div");
      el.className = "hud-hand";
      const canvas = document.createElement("canvas");
      el.append(canvas, document.createElement("i"));
      this.host.append(el);
      this.cursors.set(hand.id, {
        hand, el, canvas, shape: hand.shape, x: hand.x * innerWidth, y: hand.y * innerHeight, hold: null, held: false, closedAt: 0, aim: null,
      });
    }
  }

  /** Si alguna mano tiene algo cogido, o se cerró donde no hay nada. */
  get grip(): "holding" | "missed" | null {
    const all = [...this.cursors.values()];
    if (all.some((cursor) => cursor.hold)) return "holding";
    return all.some((cursor) => cursor.held && performance.now() - cursor.closedAt > LATE_MS) ? "missed" : null;
  }

  stop() {
    cancelAnimationFrame(this.raf);
    for (const [id, cursor] of this.cursors) this.drop(id, cursor);
  }

  private drop(id: number, cursor: Cursor) {
    this.release(cursor, true);
    this.aim(cursor, null);
    cursor.el.remove();
    this.cursors.delete(id);
  }

  private frame = (now: number) => {
    const blend = 1 - Math.exp(-Math.min(100, Math.max(0, now - this.last)) / FOLLOW_MS);
    this.last = now;
    for (const cursor of this.cursors.values()) {
      const { hand } = cursor;
      cursor.x += (hand.x * innerWidth - cursor.x) * blend;
      cursor.y += (hand.y * innerHeight - cursor.y) * blend;
      if (hand.holding && !cursor.held) cursor.closedAt = now;
      if (hand.holding && !cursor.hold && now - cursor.closedAt < LATE_MS) this.grab(cursor, now);
      else if (hand.holding) this.drag(cursor, now);
      else if (cursor.held) this.release(cursor, false, now);
      cursor.held = hand.holding;
      if (!cursor.hold) this.aim(cursor, this.under(cursor.x, cursor.y));
      cursor.el.style.transform = `translate(${cursor.x.toFixed(1)}px, ${cursor.y.toFixed(1)}px)`;
      cursor.shape = cursor.shape.map(([x, y], i) => [x + (hand.shape[i][0] - x) * blend, y + (hand.shape[i][1] - y) * blend]);
      if (cursor.shape.length) drawHand(cursor.canvas, cursor.shape, Math.max(62, Math.min(96, innerHeight * 0.1)));
      cursor.el.dataset.pose = hand.holding ? "hold" : "open";
    }
    this.raf = requestAnimationFrame(this.frame);
  };

  /** Botón, panel o fondo bajo el punto; nada que esté fuera de la pantalla flotante. Los enlaces no cuentan. */
  private under(x: number, y: number): HTMLElement | null {
    const hit = document.elementFromPoint(x, y);
    if (!hit || !this.layer.contains(hit)) return hit?.closest("button") ? null : this.nearest(x, y, ".hud-panel:not([data-closing])", this.layer, PANEL_REACH);
    const target = hit.closest<HTMLElement>("button:not(:disabled), .hud-panel, .hud-scrim");
    if (!target?.matches(".hud-panel")) return target;
    return this.nearest(x, y, ".hud-head button, .hud-tools button:not(:disabled)", target, BUTTON_REACH) ?? target;
  }

  private nearest(x: number, y: number, selector: string, inside: HTMLElement, reach: number): HTMLElement | null {
    let near: HTMLElement | null = null;
    let best = reach;
    for (const el of inside.querySelectorAll<HTMLElement>(selector)) {
      const { left, right, top, bottom } = el.getBoundingClientRect();
      const away = Math.hypot(Math.max(left - x, 0, x - right), Math.max(top - y, 0, y - bottom));
      if (away < best) [near, best] = [el, away];
    }
    return near;
  }

  private aim(cursor: Cursor, target: Element | null) {
    if (cursor.aim === target) return;
    const old = cursor.aim;
    cursor.aim = target;
    if (old && ![...this.cursors.values()].some((other) => other.aim === old)) old.removeAttribute("data-aim");
    target?.setAttribute("data-aim", "");
  }

  private send(type: string, panel: Element, { hand }: Cursor, x: number, y: number) {
    panel.dispatchEvent(new PointerEvent(type, {
      pointerId: POINTER_ID + hand.id, pointerType: "touch", clientX: x, clientY: y, button: type === "pointermove" ? -1 : 0, bubbles: true, cancelable: true,
    }));
  }

  private grab(cursor: Cursor, now: number) {
    const { x, y } = cursor;
    // Con un panel ya cogido, la otra mano se suma a él esté donde esté: es más fácil que acertar con las dos.
    const partner = [...this.cursors.values()].find((c) => c !== cursor && c.hold?.kind === "panel" && c.hold.panel.isConnected);
    const target = partner?.hold?.kind === "panel" ? partner.hold.panel as HTMLElement : this.under(x, y);
    if (!target) return;
    this.aim(cursor, target);
    this.onGrab?.(partner ? "segunda mano" : target.getAttribute("aria-label") ?? "fondo");
    if (!target.matches(".hud-panel")) {
      cursor.hold = { kind: "press", target, restX: x, restY: y, since: now };
      return;
    }
    const scroller = target.matches("[data-focused]") ? target.querySelector(".hud-artifact, .hud-results") : null;
    if (scroller) {
      cursor.hold = { kind: "scroll", box: scroller, y };
      return;
    }
    if (partner?.hold?.kind === "panel") this.unstick(partner, partner.hold);
    this.hold(cursor, target, Boolean(partner), now);
  }

  private hold(cursor: Cursor, panel: HTMLElement, free: boolean, now: number) {
    const { x, y } = cursor;
    this.aim(cursor, panel);
    cursor.hold = { kind: "panel", panel, x, y, slipX: 0, slipY: 0, free, restX: x, restY: y, since: now };
    this.send("pointerdown", panel, cursor, x, y);
  }

  /** Sale de la zona muerta sin que el panel dé un salto. */
  private unstick(cursor: Cursor, hold: Extract<Hold, { kind: "panel" }>) {
    if (hold.free) return;
    hold.free = true;
    hold.slipX = cursor.x - hold.x;
    hold.slipY = cursor.y - hold.y;
  }

  private drag(cursor: Cursor, now: number) {
    const { hold, x, y } = cursor;
    if (hold?.kind === "scroll") {
      hold.box.scrollTop -= y - hold.y;
      hold.y = y;
    }
    if (hold && hold.kind !== "scroll" && now - hold.since < SETTLE_MS) [hold.restX, hold.restY] = [x, y];
    if (hold?.kind === "press" && Math.hypot(x - hold.restX, y - hold.restY) > BUTTON_SLIP) {
      // Cerró la mano sobre un botón pero tira de él: quería agarrar el panel.
      const panel = hold.target.closest<HTMLElement>(".hud-panel:not([data-focused])");
      if (panel) this.hold(cursor, panel, true, now);
    }
    if (hold?.kind !== "panel") return;
    if (!hold.free && Math.hypot(x - hold.restX, y - hold.restY) > DEAD_ZONE) this.unstick(cursor, hold);
    if (hold.free) this.send("pointermove", hold.panel, cursor, x - hold.slipX, y - hold.slipY);
  }

  private release(cursor: Cursor, cancelled: boolean, now = 0) {
    const { hold, x, y } = cursor;
    cursor.hold = null;
    if (hold?.kind === "panel") {
      const still = !hold.free && now - hold.since > TAP_MS;
      this.send(cancelled || still ? "pointercancel" : "pointerup", hold.panel, cursor, x - hold.slipX, y - hold.slipY);
    } else if (hold?.kind === "press" && !cancelled && hold.target.isConnected
      && (hold.target.matches(".hud-scrim") || Math.hypot(x - hold.restX, y - hold.restY) < BUTTON_SLIP)) {
      hold.target.click();
    }
  }
}
