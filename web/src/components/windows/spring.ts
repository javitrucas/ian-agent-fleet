/**
 * Muelle amortiguado interrumpible (sin librerías). `response` = periodo en segundos, `damping` = 1 es crítico.
 * Se puede retargetear en pleno vuelo conservando la velocidad (`to`), o pararse (`stop`) para tomar el control a mano.
 * Con `prefers-reduced-motion` salta directo al destino.
 */
export class Spring {
  x: number;
  v = 0;
  t: number;
  onFrame: ((x: number) => void) | null = null;
  private raf = 0;
  private last = 0;
  private k = 0;
  private c = 0;

  constructor(value = 0, response = 0.35, damping = 1) {
    this.x = this.t = value;
    this.configure(response, damping);
  }

  private configure(response: number, damping: number) {
    this.k = (2 * Math.PI / response) ** 2;
    this.c = (4 * Math.PI * damping) / response;
  }

  get moving(): boolean {
    return this.raf !== 0;
  }

  to(target: number, opts: { response?: number; damping?: number; velocity?: number; instant?: boolean } = {}) {
    if (opts.response) this.configure(opts.response, opts.damping ?? 1);
    this.t = target;
    if (opts.velocity !== undefined) this.v = opts.velocity;
    if (opts.instant || prefersReducedMotion()) {
      this.stop();
      this.x = target;
      this.v = 0;
      this.onFrame?.(this.x);
      return;
    }
    if (!this.raf) {
      this.last = performance.now();
      this.raf = requestAnimationFrame(this.tick);
    }
  }

  /** Coloca el valor sin animar (también lo pone como destino). */
  set(value: number) {
    this.stop();
    this.x = this.t = value;
    this.v = 0;
    this.onFrame?.(value);
  }

  stop() {
    if (this.raf) cancelAnimationFrame(this.raf);
    this.raf = 0;
  }

  private tick = (now: number) => {
    const dt = Math.min((now - this.last) / 1000, 1 / 20);
    this.last = now;
    const steps = Math.max(1, Math.ceil(dt * 240));
    const h = dt / steps;
    for (let i = 0; i < steps; i++) {
      this.v += (this.k * (this.t - this.x) - this.c * this.v) * h;
      this.x += this.v * h;
    }
    if (Math.abs(this.v) < 0.04 && Math.abs(this.t - this.x) < 0.04) {
      this.x = this.t;
      this.v = 0;
      this.raf = 0;
    }
    this.onFrame?.(this.x);
    if (this.raf) this.raf = requestAnimationFrame(this.tick);
  };
}

export function prefersReducedMotion(): boolean {
  return typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/** Hasta dónde llegaría un impulso con rozamiento (para el lanzamiento al soltar). */
export function project(velocity: number, rate = 0.96): number {
  return (velocity * rate) / (1 - rate) / 60;
}

/** Resistencia elástica cuando se tira más allá del límite. */
export function rubber(distance: number, max = 160): number {
  return max * (1 - 1 / ((distance * 0.55) / max + 1));
}
