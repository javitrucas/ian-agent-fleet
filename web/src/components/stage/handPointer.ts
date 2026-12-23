import type { Hand } from "./handTracking";

const DEAD_ZONE = 26;
const TAP_MS = 900;
const FIST_MS = 900;
const BUTTON_SLIP = 40;
const FOLLOW_MS = 45;
/** Lejos de los identificadores que reparte el navegador a ratones y dedos. */
const POINTER_ID = 90000;

type Hold =
  | { kind: "panel"; panel: Element; x: number; y: number; slipX: number; slipY: number; free: boolean; since: number }
  | { kind: "scroll"; box: Element; y: number }
  | { kind: "press"; target: HTMLElement; x: number; y: number };

interface Cursor {
  hand: Hand;
  el: HTMLElement;
  x: number;
  y: number;
  hold: Hold | null;
  pinched: boolean;
  aim: Element | null;
  fist: { panel: Element; since: number } | null;
  fistUsed: boolean;
}

/**
 * Convierte las manos en punteros sobre la pantalla de la llamada: los paneles reciben los mismos eventos
 * que con un dedo. Un solo bucle rAF escribe directo en el DOM, sin pasar por React.
 */
export class HandPointer {
  private cursors = new Map<number, Cursor>();
  private raf = 0;
  private last = performance.now();

  constructor(private layer: HTMLElement, private host: HTMLElement) {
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
      el.append(document.createElement("i"));
      this.host.append(el);
      this.cursors.set(hand.id, {
        hand, el, x: hand.x * innerWidth, y: hand.y * innerHeight, hold: null, pinched: false, aim: null, fist: null, fistUsed: false,
      });
    }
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
      if (hand.pinching && !cursor.pinched) this.grab(cursor, now);
      else if (hand.pinching) this.drag(cursor);
      else if (cursor.pinched) this.release(cursor, false, now);
      cursor.pinched = hand.pinching;
      if (!cursor.hold) this.aim(cursor, this.under(cursor.x, cursor.y));
      this.squeeze(cursor, now);
      cursor.el.style.transform = `translate(${cursor.x.toFixed(1)}px, ${cursor.y.toFixed(1)}px)`;
      cursor.el.dataset.pose = hand.fist ? "fist" : hand.pinching ? "pinch" : "open";
    }
    this.raf = requestAnimationFrame(this.frame);
  };

  /** Botón, panel o fondo bajo el punto; nada que esté fuera de la pantalla flotante. Los enlaces no cuentan. */
  private under(x: number, y: number): HTMLElement | null {
    const hit = document.elementFromPoint(x, y);
    if (!hit || !this.layer.contains(hit)) return null;
    return hit.closest<HTMLElement>("button:not(:disabled), .hud-panel, .hud-scrim");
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
    if (!target.matches(".hud-panel")) {
      cursor.hold = { kind: "press", target, x, y };
      return;
    }
    const scroller = target.matches("[data-focused]") ? target.querySelector(".hud-artifact, .hud-results") : null;
    if (scroller) {
      cursor.hold = { kind: "scroll", box: scroller, y };
      return;
    }
    if (partner?.hold?.kind === "panel") this.unstick(partner, partner.hold);
    cursor.hold = { kind: "panel", panel: target, x, y, slipX: 0, slipY: 0, free: Boolean(partner), since: now };
    this.send("pointerdown", target, cursor, x, y);
  }

  /** Sale de la zona muerta sin que el panel dé un salto. */
  private unstick(cursor: Cursor, hold: Extract<Hold, { kind: "panel" }>) {
    if (hold.free) return;
    hold.free = true;
    hold.slipX = cursor.x - hold.x;
    hold.slipY = cursor.y - hold.y;
  }

  private drag(cursor: Cursor) {
    const { hold, x, y } = cursor;
    if (hold?.kind === "scroll") {
      hold.box.scrollTop -= y - hold.y;
      hold.y = y;
    }
    if (hold?.kind !== "panel") return;
    if (!hold.free && Math.hypot(x - hold.x, y - hold.y) > DEAD_ZONE) this.unstick(cursor, hold);
    if (hold.free) this.send("pointermove", hold.panel, cursor, x - hold.slipX, y - hold.slipY);
  }

  private release(cursor: Cursor, cancelled: boolean, now = 0) {
    const { hold, x, y } = cursor;
    cursor.hold = null;
    if (hold?.kind === "panel") {
      const still = !hold.free && now - hold.since > TAP_MS;
      this.send(cancelled || still ? "pointercancel" : "pointerup", hold.panel, cursor, x - hold.slipX, y - hold.slipY);
    } else if (hold?.kind === "press" && !cancelled && hold.target.isConnected
      && (hold.target.matches(".hud-scrim") || Math.hypot(x - hold.x, y - hold.y) < BUTTON_SLIP)) {
      hold.target.click();
    }
  }

  private squeeze(cursor: Cursor, now: number) {
    if (!cursor.hand.fist) {
      cursor.fistUsed = false;
      if (cursor.fist) cursor.el.style.setProperty("--held", "0");
      cursor.fist = null;
      return;
    }
    if (cursor.fistUsed) return;
    if (!cursor.fist) {
      const target = this.under(cursor.hand.x * innerWidth, cursor.hand.y * innerHeight);
      const panel = target?.matches(".hud-scrim") ? this.layer.querySelector(".hud-panel[data-focused]") : target?.closest(".hud-panel");
      cursor.fistUsed = !panel || panel.matches('[data-kind="camera"], [data-closing]');
      if (!cursor.fistUsed && panel) cursor.fist = { panel, since: now };
      return;
    }
    const { panel, since } = cursor.fist;
    const held = Math.min(1, (now - since) / FIST_MS);
    cursor.el.style.setProperty("--held", held.toFixed(3));
    if (held < 1) return;
    cursor.fistUsed = true;
    cursor.fist = null;
    cursor.el.style.setProperty("--held", "0");
    // Los mismos botones de la cabecera: el primero amplía o reduce y el último cierra.
    const buttons = panel.querySelectorAll<HTMLElement>(".hud-head button");
    buttons[panel.matches("[data-focused]") ? 0 : buttons.length - 1]?.click();
  }
}
