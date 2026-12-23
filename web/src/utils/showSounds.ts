/**
 * Sonidos del mando de Aero (baile, aplausos, tachán, bocina). Se sintetizan al vuelo con WebAudio:
 * no hay archivos ni peticiones, y solo suenan cuando alguien pulsa un botón.
 */
export type ShowSound = "dance" | "clap" | "tada" | "horn";

/** Lo que dura el baile, en segundos (cuatro compases a 128 pulsaciones). */
export const DANCE_SECONDS = 7.5;

let ctx: AudioContext | null = null;
let noise: AudioBuffer | null = null;
let current: GainNode | null = null;

function engine(): AudioContext | null {
  try {
    ctx ??= new AudioContext();
    if (ctx.state === "suspended") void ctx.resume();
    if (!noise) {
      noise = ctx.createBuffer(1, ctx.sampleRate, ctx.sampleRate);
      const d = noise.getChannelData(0);
      for (let i = 0; i < d.length; i++) d[i] = Math.random() * 2 - 1;
    }
    return ctx;
  } catch {
    return null;
  }
}

export function stopSound() {
  if (!ctx || !current) return;
  current.gain.cancelScheduledValues(ctx.currentTime);
  current.gain.setTargetAtTime(0, ctx.currentTime, 0.04);
  current = null;
}

export function playSound(kind: ShowSound) {
  const c = engine();
  if (!c || !noise) return;
  stopSound();
  const out = c.createGain();
  out.gain.value = 0.5;
  const limiter = c.createDynamicsCompressor();
  out.connect(limiter).connect(c.destination);
  current = out;
  const t0 = c.currentTime + 0.03;

  const tone = (type: OscillatorType, freq: number, at: number, dur: number, vol: number, to?: number) => {
    const o = c.createOscillator();
    const g = c.createGain();
    o.type = type;
    o.frequency.setValueAtTime(freq, at);
    if (to) o.frequency.exponentialRampToValueAtTime(to, at + dur);
    g.gain.setValueAtTime(0.0001, at);
    g.gain.exponentialRampToValueAtTime(vol, at + 0.008);
    g.gain.exponentialRampToValueAtTime(0.0001, at + dur);
    o.connect(g).connect(out);
    o.start(at);
    o.stop(at + dur + 0.05);
  };
  const hiss = (at: number, dur: number, vol: number, freq: number, q: number, type: BiquadFilterType = "bandpass") => {
    const s = c.createBufferSource();
    const f = c.createBiquadFilter();
    const g = c.createGain();
    s.buffer = noise;
    f.type = type;
    f.frequency.value = freq;
    f.Q.value = q;
    g.gain.setValueAtTime(vol, at);
    g.gain.exponentialRampToValueAtTime(0.0001, at + dur);
    s.connect(f).connect(g).connect(out);
    s.start(at, Math.random() * 0.8, dur + 0.02);
  };

  if (kind === "dance") {
    const beat = 60 / 128;
    const roots = [220, 220, 174.61, 196];
    for (let b = 0; b < 16; b++) {
      const at = t0 + b * beat;
      const root = roots[Math.floor(b / 4)];
      tone("sine", 150, at, 0.26, 0.9, 42);
      if (b % 2) hiss(at, 0.16, 0.45, 1700, 0.8);
      hiss(at + beat / 2, 0.05, 0.22, 8000, 0.7, "highpass");
      tone("sawtooth", root / 2, at + beat / 2, 0.17, 0.2);
      [1, 1.5, 2, 1.5].forEach((m, i) => tone("square", root * 2 * m, at + (i * beat) / 4, 0.09, 0.07));
    }
  } else if (kind === "clap") {
    for (let i = 0; i < 150; i++) {
      const u = Math.random() * 2.6;
      hiss(t0 + u, 0.03 + Math.random() * 0.03, 0.34 * Math.min(1, u * 5 + 0.2) * Math.min(1, (2.9 - u) * 0.8), 900 + Math.random() * 1500, 1.4);
    }
  } else if (kind === "tada") {
    for (const [at, dur] of [[0, 0.16], [0.2, 1.3]])
      for (const f of [261.63, 329.63, 392, 523.25]) {
        tone("sawtooth", f, t0 + at, dur, 0.1);
        tone("triangle", f * 2, t0 + at, dur, 0.09);
      }
    hiss(t0 + 0.2, 1.1, 0.16, 6500, 0.5, "highpass");
  } else {
    for (const [at, dur] of [[0, 0.16], [0.21, 0.16], [0.42, 0.75]])
      for (const f of [466, 554, 698]) tone("sawtooth", f, t0 + at, dur, 0.15, f * 0.97);
  }
}
