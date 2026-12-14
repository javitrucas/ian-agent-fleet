import React, { useEffect, useLayoutEffect, useRef, useState } from "react";
import { RotateCcw } from "lucide-react";
import { OrganicFaceSvg, ROLE_PROFILES, type AvatarRole } from "../IanFace";
import type { AvatarState, ReminderItem } from "../../types";

/**
 * "Pecera": the fleet swims freely in the two lanes beside the chat column.
 * - Whoever is talking to Javi takes the spotlight (top-left, big).
 * - Specialists working on the current turn swim to the right lane, next to the
 *   live card, with a beam back to the speaker and a bubble saying what they do.
 * Positions are simulated in a rAF loop that writes transforms directly (no React
 * re-render per frame).
 */

const ROLES: AvatarRole[] = [
  "orchestrator",
  "calendar",
  "librarian",
  "finance",
  "engineer",
  "graphics",
  "memory",
  "music",
  "trainer",
  "teacher",
  "browser",
].filter((r) => r in ROLE_PROFILES) as AvatarRole[];

const BASE = 54; // specialist sphere (px)
const IAN_BASE = 62;
const SPOT_D = 108; // spotlight diameter
const HELPER_K = 1.25;
const SPOT_Y = 104;
const RING_TOP = 14;
const RING_H = 196;

const STATE_LABEL: Record<AvatarState, string> = {
  idle: "En escena",
  listening: "Escuchando",
  thinking: "Pensando…",
  working: "Trabajando…",
  speaking: "Hablando",
  error: "Algo ha fallado",
};

interface Body {
  x: number;
  y: number;
  vx: number;
  vy: number;
  k: number;
}

export interface AquariumProps {
  /** The chat column the fish must swim around. */
  chatRef: React.RefObject<HTMLElement | null>;
  speaker: AvatarRole;
  helpers: AvatarRole[];
  /** What each agent is doing right now (bubble text). */
  sayings: Partial<Record<string, string>>;
  busy: boolean;
  state: AvatarState;
  paused: boolean;
  reducedMotion: boolean;
  voiceEnergyRef?: React.MutableRefObject<number>;
  nextReminder?: ReminderItem | null;
  onOpenReminders: () => void;
  errorMessage?: string | null;
  onRetry?: () => void;
  onInspect: (agentId: string) => void;
}

function fmtDue(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const now = new Date();
  const day = (x: Date) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const diff = Math.round((day(d) - day(now)) / 86400000);
  const hm = d.toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" });
  if (diff === 0) return `hoy · ${hm}`;
  if (diff === 1) return `mañana · ${hm}`;
  if (diff > 1 && diff < 7) return `${d.toLocaleDateString("es-ES", { weekday: "long" })} · ${hm}`;
  return d.toLocaleDateString("es-ES", { day: "numeric", month: "short" }) + ` · ${hm}`;
}

export const Aquarium: React.FC<AquariumProps> = (props) => {
  const { speaker, helpers, sayings, busy, state, paused, reducedMotion, voiceEnergyRef, nextReminder } = props;
  const rootRef = useRef<HTMLDivElement | null>(null);
  const orbEls = useRef<Partial<Record<AvatarRole, HTMLButtonElement | null>>>({});
  const ballEls = useRef<Partial<Record<AvatarRole, HTMLSpanElement | null>>>({});
  const lblEls = useRef<Partial<Record<AvatarRole, HTMLSpanElement | null>>>({});
  const sayEls = useRef<Partial<Record<AvatarRole, HTMLSpanElement | null>>>({});
  const beamEls = useRef<Partial<Record<AvatarRole, SVGPathElement | null>>>({});
  const bodies = useRef<Map<AvatarRole, Body>>(new Map());
  const geom = useRef<{ W: number; H: number; L: number; R: number } | null>(null);
  const [laneL, setLaneL] = useState(0);
  const live = useRef({ speaker, helpers, reducedMotion, hasNext: Boolean(nextReminder) });
  live.current = { speaker, helpers, reducedMotion, hasNext: Boolean(nextReminder) };

  // Measure container + chat column (lanes = what's left on each side).
  useLayoutEffect(() => {
    const root = rootRef.current;
    const chat = props.chatRef.current;
    if (!root || !chat) return;
    const measure = () => {
      const r = root.getBoundingClientRect();
      const c = chat.getBoundingClientRect();
      const g = { W: r.width, H: r.height, L: c.left - r.left, R: c.right - r.left };
      geom.current = g;
      setLaneL(g.L);
      // Seed bodies the first time we know the geometry.
      if (bodies.current.size === 0 && g.W > 0) {
        ROLES.forEach((role, i) => {
          if (role === "orchestrator") {
            bodies.current.set(role, { x: g.L / 2, y: SPOT_Y, vx: 0, vy: 0, k: 1 });
            return;
          }
          const right = i % 2 === 0;
          const laneW = right ? g.W - g.R : g.L;
          const x0 = right ? g.R : 0;
          const top = right ? 70 : RING_TOP + RING_H + 90;
          const slots = 5;
          const idx = Math.floor((i - 1) / 2);
          bodies.current.set(role, {
            x: x0 + laneW * (0.3 + 0.4 * ((idx * 37) % 10) / 10),
            y: top + ((g.H - top - 60) * (idx + 0.5)) / slots,
            vx: (Math.random() - 0.5) * 0.6,
            vy: (Math.random() - 0.5) * 0.6,
            k: 1,
          });
        });
      }
    };
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(root);
    ro.observe(chat);
    return () => ro.disconnect();
  }, [props.chatRef]);

  // Physics loop.
  useEffect(() => {
    if (paused) return;
    let raf = 0;
    let frame = 0;
    let anchorY: number | null = null;
    const tick = () => {
      frame++;
      const g = geom.current;
      const root = rootRef.current;
      if (!g || !root || bodies.current.size === 0) {
        raf = requestAnimationFrame(tick);
        return;
      }
      const { W, H, L, R } = g;
      const { speaker: spk, helpers: hs, reducedMotion: still, hasNext } = live.current;
      if (frame % 10 === 1) {
        const card = document.querySelector("[data-agent-live-card]") as HTMLElement | null;
        if (card) {
          const cr = card.getBoundingClientRect();
          const rr = root.getBoundingClientRect();
          anchorY = cr.top - rr.top + Math.min(cr.height, 120) / 2;
        } else anchorY = null;
      }
      const freeTop = RING_TOP + RING_H + (hasNext ? 74 : 12);
      const gap = BASE * HELPER_K + 34;
      const all = ROLES.map((role) => [role, bodies.current.get(role)!] as const);

      for (const [role, o] of all) {
        const base = role === "orchestrator" ? IAN_BASE : BASE;
        const hIdx = hs.indexOf(role);
        let tgt: [number, number] | null = null;
        if (role === spk) tgt = [L / 2, SPOT_Y];
        else if (hIdx >= 0) {
          const cy = anchorY ?? H / 2;
          const y = cy - ((hs.length - 1) * gap) / 2 + hIdx * gap;
          tgt = [R + (W - R) / 2, Math.min(H - 70, Math.max(70, y))];
        }
        const kT = role === spk ? SPOT_D / base : hIdx >= 0 ? HELPER_K : 1;
        o.k += (kT - o.k) * (still ? 1 : 0.07);
        if (still) {
          if (tgt) {
            o.x = tgt[0];
            o.y = tgt[1];
          }
          o.vx = 0;
          o.vy = 0;
          continue;
        }
        o.vx += (Math.random() - 0.5) * 0.07;
        o.vy += (Math.random() - 0.5) * 0.07;
        if (tgt) {
          o.vx += (tgt[0] - o.x) * 0.005;
          o.vy += (tgt[1] - o.y) * 0.005;
          o.vx *= 0.9;
          o.vy *= 0.9;
        } else {
          o.vx *= 0.985;
          o.vy *= 0.985;
          const sp = Math.hypot(o.vx, o.vy);
          if (sp > 0.45) {
            o.vx *= 0.45 / sp;
            o.vy *= 0.45 / sp;
          }
        }
      }

      // Soft collisions (the spotlight never gets pushed).
      for (let i = 0; i < all.length; i++)
        for (let j = i + 1; j < all.length; j++) {
          const [ra, a] = all[i];
          const [rb, b] = all[j];
          const sa = (ra === "orchestrator" ? IAN_BASE : BASE) * a.k;
          const sb = (rb === "orchestrator" ? IAN_BASE : BASE) * b.k;
          const dx = b.x - a.x;
          const dy = b.y - a.y;
          const d = Math.hypot(dx, dy) || 0.01;
          const min = sa / 2 + sb / 2 + 26;
          if (d >= min) continue;
          const f = (min - d) * 0.25;
          const nx = dx / d;
          const ny = dy / d;
          if (ra === spk) {
            b.x += nx * f * 2;
            b.y += ny * f * 2;
          } else if (rb === spk) {
            a.x -= nx * f * 2;
            a.y -= ny * f * 2;
          } else {
            a.x -= nx * f;
            a.y -= ny * f;
            b.x += nx * f;
            b.y += ny * f;
            a.vx -= nx * 0.04;
            a.vy -= ny * 0.04;
            b.vx += nx * 0.04;
            b.vy += ny * 0.04;
          }
        }

      const spkBody = bodies.current.get(spk);
      for (const [role, o] of all) {
        const base = role === "orchestrator" ? IAN_BASE : BASE;
        const r = (base * o.k) / 2;
        if (!still) {
          o.x += o.vx;
          o.y += o.vy;
        }
        // Walls (leave room for the label below and the bubble above).
        if (o.x < r + 8) (o.x = r + 8), (o.vx = Math.abs(o.vx));
        if (o.x > W - r - 8) (o.x = W - r - 8), (o.vx = -Math.abs(o.vx));
        if (o.y < r + 26) (o.y = r + 26), (o.vy = Math.abs(o.vy));
        if (o.y > H - r - 30) (o.y = H - r - 30), (o.vy = -Math.abs(o.vy));
        // Never swim over the chat column.
        if (o.x + r > L - 10 && o.x - r < R + 10) {
          if (o.x < (L + R) / 2) (o.x = L - 10 - r), (o.vx = -Math.abs(o.vx));
          else (o.x = R + 10 + r), (o.vx = Math.abs(o.vx));
        }
        // Keep the spotlight corner (and the "Próximo" card) clear.
        if (role !== spk && o.x < L && o.y - r < freeTop) {
          o.y = freeTop + r;
          o.vy = Math.abs(o.vy);
        }
        const el = orbEls.current[role];
        if (el) el.style.transform = `translate3d(${(o.x - base / 2).toFixed(1)}px, ${(o.y - base / 2).toFixed(1)}px, 0)`;
        const ball = ballEls.current[role];
        if (ball) ball.style.transform = `scale(${o.k.toFixed(3)})`;
        const grow = ((o.k - 1) * base) / 2;
        const lbl = lblEls.current[role];
        if (lbl) lbl.style.transform = `translate(-50%, ${grow.toFixed(1)}px)`;
        const say = sayEls.current[role];
        if (say) say.style.transform = `translate(-50%, ${(-grow).toFixed(1)}px)`;
        const beam = beamEls.current[role];
        if (beam) {
          const on = hs.includes(role) && spkBody && role !== spk;
          beam.style.opacity = on ? "0.75" : "0";
          if (on && spkBody) {
            const mx = (spkBody.x + o.x) / 2;
            const my = Math.min(spkBody.y, o.y) - 50;
            beam.setAttribute("d", `M${spkBody.x.toFixed(1)},${spkBody.y.toFixed(1)} Q${mx.toFixed(1)},${my.toFixed(1)} ${o.x.toFixed(1)},${o.y.toFixed(1)}`);
          }
        }
      }
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [paused]);

  const spkProf = ROLE_PROFILES[speaker] || ROLE_PROFILES.orchestrator;
  const ringW = Math.max(0, laneL - 28);

  return (
    <div ref={rootRef} className="absolute inset-0 z-0 overflow-hidden pointer-events-none" aria-label="Pecera de agentes">
      <svg className="absolute inset-0 w-full h-full" aria-hidden="true">
        {ROLES.map((role) => (
          <path
            key={role}
            ref={(el) => {
              beamEls.current[role] = el;
            }}
            className="aquarium-beam"
            stroke={ROLE_PROFILES[role].color}
            style={{ opacity: 0 }}
          />
        ))}
      </svg>

      {ringW > 60 && (
        <div
          aria-hidden="true"
          className="absolute rounded-3xl border border-dashed border-[color:var(--border-strong)]"
          style={{ left: 14, top: RING_TOP, width: ringW, height: RING_H }}
        >
          <span className="absolute top-2 inset-x-0 text-center text-[9.5px] uppercase tracking-[0.16em] text-slate-500">
            hablando
          </span>
        </div>
      )}

      {nextReminder && ringW > 60 && (
        <button
          type="button"
          onClick={props.onOpenReminders}
          className="pointer-events-auto absolute text-left rounded-2xl border border-white/10 bg-[color:var(--glass-bg)] backdrop-blur px-3 py-2 hover:border-amber-400/40 transition-colors"
          style={{ left: 14, top: RING_TOP + RING_H + 10, width: ringW }}
        >
          <span className="block text-[9.5px] uppercase tracking-[0.14em] text-slate-500">Próximo</span>
          <span className="block text-[11.5px] text-slate-200 truncate">🔔 {nextReminder.title}</span>
          <span className="block text-[10.5px] text-slate-400">{fmtDue(nextReminder.due_at)}</span>
        </button>
      )}

      {ROLES.map((role) => {
        const prof = ROLE_PROFILES[role];
        const base = role === "orchestrator" ? IAN_BASE : BASE;
        const isSpk = role === speaker;
        const isHelper = helpers.includes(role);
        const part = isSpk || isHelper;
        const faceState: AvatarState = isSpk ? state : isHelper ? "working" : "idle";
        const text = sayings[role] || "";
        return (
          <button
            key={role}
            type="button"
            ref={(el) => {
              orbEls.current[role] = el;
            }}
            onClick={() => props.onInspect(role)}
            aria-label={`${prof.name}, ${prof.profession}${isSpk ? " (hablando)" : isHelper ? " (trabajando)" : ""}. Abrir detalle`}
            className="pointer-events-auto absolute left-0 top-0 group focus-visible:outline-none"
            style={{
              width: base,
              height: base,
              opacity: busy && !part ? 0.38 : 1,
              transition: "opacity 400ms ease",
              transform: "translate3d(-200px,-200px,0)",
              zIndex: isSpk ? 3 : isHelper ? 2 : 1,
            }}
          >
            <span
              ref={(el) => {
                ballEls.current[role] = el;
              }}
              className="absolute inset-0 rounded-full flex items-center justify-center agent-orb-surface group-focus-visible:ring-2 group-focus-visible:ring-amber-400/70"
              style={
                {
                  border: `2px solid ${part ? prof.color : prof.ringStyle}`,
                  boxShadow: part
                    ? `0 0 30px ${prof.color}66, 0 4px 18px ${prof.color}33, inset 0 0 14px ${prof.color}26`
                    : `0 4px 16px ${prof.color}24, inset 0 0 10px ${prof.color}14`,
                  "--agent-color": prof.color,
                  transition: "border-color 400ms, box-shadow 400ms",
                } as React.CSSProperties
              }
            >
              <OrganicFaceSvg
                role={role}
                state={faceState}
                sizeClass="w-[70%] h-[50%]"
                reducedMotion={reducedMotion}
                paused={paused}
                isOrbit
                voiceEnergyRef={isSpk ? voiceEnergyRef : undefined}
              />
            </span>
            <span
              ref={(el) => {
                lblEls.current[role] = el;
              }}
              className="absolute left-1/2 top-full mt-1.5 whitespace-nowrap text-center pointer-events-none"
              style={{ transform: "translate(-50%,0)" }}
            >
              <span
                className={`block font-medium [text-shadow:0_1px_4px_rgba(0,0,0,.8)] ${isSpk ? "text-[13px]" : "text-[11px] text-slate-200"}`}
                style={isSpk ? { color: prof.color } : undefined}
              >
                {prof.name}
              </span>
              {isSpk && (
                <span className="block text-[10.5px] text-slate-400">
                  {prof.profession} · <span className="text-slate-300">{text || STATE_LABEL[state]}</span>
                </span>
              )}
            </span>
            <span
              ref={(el) => {
                sayEls.current[role] = el;
              }}
              className={`absolute left-1/2 bottom-full mb-1.5 pointer-events-none whitespace-nowrap max-w-[220px] truncate rounded-xl px-2.5 py-1 text-[11px] text-slate-100 bg-[color:var(--dropdown-bg)] border transition-opacity duration-300 ${
                text && !isSpk ? "opacity-100" : "opacity-0"
              }`}
              style={{ borderColor: prof.color, transform: "translate(-50%,0)" }}
            >
              {text}
            </span>
          </button>
        );
      })}

      {props.errorMessage && props.onRetry && ringW > 60 && (
        <button
          type="button"
          onClick={props.onRetry}
          className="pointer-events-auto absolute inline-flex items-center gap-1.5 rounded-full border border-rose-400/40 bg-rose-500/15 px-3 py-1 text-[11px] text-rose-100 hover:bg-rose-500/25"
          style={{ left: 14 + ringW / 2, top: RING_TOP + RING_H - 34, transform: "translateX(-50%)" }}
        >
          <RotateCcw className="w-3 h-3" aria-hidden="true" /> Reintentar
        </button>
      )}
      <span className="sr-only" aria-live="polite">
        {busy ? `${spkProf.name} está trabajando` : ""}
      </span>
    </div>
  );
};

export default Aquarium;
