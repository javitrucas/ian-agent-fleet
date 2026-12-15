import React, { useCallback, useEffect, useRef, useState } from "react";
import { Check } from "lucide-react";
import type { AvatarState, LiveStepItem } from "../types";
import { OrganicFaceSvg, ROLE_PROFILES, type AvatarRole } from "./IanFace";
import { agentColor } from "../utils/agents";
import { activityByAgent, ToolPropBadge } from "./AgentToolProp";

/**
 * Capa "libre": cuando Ian delega, el especialista sale volando de su asiento del escenario
 * a los márgenes del chat (nunca sobre la columna de lectura), deambula con física suave
 * sujetando la herramienta que usa, y al terminar lleva el resultado hasta la respuesta
 * y vuelve a su asiento. Todo con transforms + un único requestAnimationFrame.
 */

type Phase = "fly" | "deliver" | "home";

interface Sprite {
  role: AvatarRole;
  phase: Phase;
  failed?: boolean;
}

interface Sim {
  phase: Phase;
  x: number;
  y: number;
  vx: number;
  vy: number;
  tx: number;
  ty: number;
  side: -1 | 1;
  nextWanderMs: number;
  phaseStartMs: number;
  scale: number;
  seed: number;
}

interface Lanes {
  left: { x0: number; x1: number } | null;
  right: { x0: number; x1: number } | null;
  y0: number;
  y1: number;
}

const SIZE = 50;
const LANE_MIN = SIZE + 14;

interface AgentSwarmLayerProps {
  enabled: boolean;
  state: AvatarState;
  activeAgents: string[];
  steps: LiveStepItem[];
  roamRef: React.RefObject<HTMLElement | null>;
  /** Ancho máximo de la columna de lectura que hay que respetar (max-w-3xl = 768px). */
  columnMaxPx?: number;
  onLanesAvailable: (ok: boolean) => void;
  onSpritesChange: (roles: string[]) => void;
  onInspectAgent: (agentId: string) => void;
}

function computeLanes(roam: HTMLElement | null, columnMaxPx: number): Lanes | null {
  if (!roam) return null;
  const r = roam.getBoundingClientRect();
  if (r.width < 10 || r.height < 200) return null;
  // La columna vive dentro de un scroller con px-8 (32px por lado).
  const colW = Math.min(columnMaxPx, r.width - 64);
  const colL = r.left + (r.width - colW) / 2;
  const colR = colL + colW;
  const left = { x0: r.left + 6, x1: colL - 4 };
  const right = { x0: colR + 4, x1: r.right - 6 };
  return {
    left: left.x1 - left.x0 >= LANE_MIN ? left : null,
    right: right.x1 - right.x0 >= LANE_MIN ? right : null,
    y0: r.top + 70,
    y1: r.bottom - SIZE - 30,
  };
}

function orbCenter(role: string): { x: number; y: number; r: number } | null {
  const el = document.querySelector<HTMLElement>(`[data-agent-orb="${role}"]`);
  if (!el) return null;
  const rect = el.getBoundingClientRect();
  if (rect.width === 0) return null;
  // El botón incluye la etiqueta: el orbe está en la parte superior.
  const orb = el.firstElementChild as HTMLElement | null;
  const target = orb ? orb.getBoundingClientRect() : rect;
  return { x: target.left + target.width / 2, y: target.top + target.height / 2, r: target.width / 2 };
}

const rand = (a: number, b: number) => a + Math.random() * (b - a);
const clamp = (v: number, a: number, b: number) => Math.max(a, Math.min(b, v));

export const AgentSwarmLayer: React.FC<AgentSwarmLayerProps> = ({
  enabled,
  state,
  activeAgents,
  steps,
  roamRef,
  columnMaxPx = 768,
  onLanesAvailable,
  onSpritesChange,
  onInspectAgent,
}) => {
  const [sprites, setSprites] = useState<Sprite[]>([]);
  const [lanesOk, setLanesOk] = useState(false);
  const spritesRef = useRef<Sprite[]>([]);
  spritesRef.current = sprites;
  const simsRef = useRef<Map<AvatarRole, Sim>>(new Map());
  const nodesRef = useRef<Map<AvatarRole, HTMLDivElement>>(new Map());
  const threadsRef = useRef<Map<AvatarRole, SVGPathElement>>(new Map());
  const lanesRef = useRef<Lanes | null>(null);

  const isBusy = state === "thinking" || state === "working";

  // ── Carriles libres (márgenes a ambos lados de la columna de lectura) ──
  useEffect(() => {
    const roam = roamRef.current;
    if (!roam) return;
    const sync = () => {
      const lanes = computeLanes(roamRef.current, columnMaxPx);
      lanesRef.current = lanes;
      const ok = Boolean(lanes && (lanes.left || lanes.right) && lanes.y1 - lanes.y0 > 120);
      setLanesOk(ok);
    };
    sync();
    const obs = typeof ResizeObserver !== "undefined" ? new ResizeObserver(sync) : null;
    obs?.observe(roam);
    window.addEventListener("resize", sync);
    return () => {
      obs?.disconnect();
      window.removeEventListener("resize", sync);
    };
  }, [roamRef, columnMaxPx]);

  useEffect(() => onLanesAvailable(lanesOk), [lanesOk, onLanesAvailable]);
  useEffect(() => onSpritesChange(sprites.map((s) => s.role)), [sprites, onSpritesChange]);

  // ── Ciclo de vida: despegar, entregar, volver ──
  const desiredKey = isBusy
    ? activeAgents.filter((a) => a !== "orchestrator" && a in ROLE_PROFILES).join(",")
    : "";

  useEffect(() => {
    if (!enabled || !lanesOk) {
      simsRef.current.clear();
      setSprites([]);
      return;
    }
    const desired = desiredKey ? (desiredKey.split(",") as AvatarRole[]) : [];
    const now = performance.now();
    setSprites((prev) => {
      let next = prev.map((sp) => {
        if (desired.includes(sp.role)) {
          // Vuelve a necesitarse mientras regresaba: despega otra vez.
          if (sp.phase !== "fly") {
            const sim = simsRef.current.get(sp.role);
            if (sim) {
              sim.phase = "fly";
              sim.phaseStartMs = now;
              sim.nextWanderMs = 0;
            }
            return { role: sp.role, phase: "fly" as Phase };
          }
          return sp;
        }
        if (sp.phase === "fly") {
          const sim = simsRef.current.get(sp.role);
          const failed = state === "error";
          const phase: Phase = failed ? "home" : "deliver";
          if (sim) {
            sim.phase = phase;
            sim.phaseStartMs = now;
          }
          return { role: sp.role, phase, failed };
        }
        return sp;
      });
      const lanes = lanesRef.current;
      for (const role of desired) {
        if (next.some((sp) => sp.role === role)) continue;
        const flyingCount = next.filter((sp) => sp.phase === "fly").length;
        let side: -1 | 1 = flyingCount < 3 ? -1 : 1;
        if (side === -1 && !lanes?.left) side = 1;
        if (side === 1 && !lanes?.right) side = -1;
        const start =
          orbCenter(role) ||
          (lanes
            ? { x: side === -1 ? (lanes.left?.x0 ?? 0) : (lanes.right?.x1 ?? 0), y: lanes.y0 }
            : { x: 0, y: 0 });
        simsRef.current.set(role, {
          phase: "fly",
          x: start.x,
          y: start.y,
          vx: 0,
          vy: -120,
          tx: start.x,
          ty: start.y,
          side,
          nextWanderMs: 0,
          phaseStartMs: now,
          scale: 0.75,
          seed: Math.random() * 10,
        });
        next = [...next, { role, phase: "fly" }];
      }
      return next;
    });
    // `state` solo importa en el instante en que termina el turno.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [enabled, lanesOk, desiredKey]);

  const removeSprite = useCallback((role: AvatarRole) => {
    simsRef.current.delete(role);
    setSprites((prev) => prev.filter((sp) => sp.role !== role));
  }, []);

  // ── Física: un único rAF para todos los sprites ──
  const hasSprites = sprites.length > 0;
  useEffect(() => {
    if (!hasSprites) return;
    let raf = 0;
    let prev = performance.now();
    let lastLaneSync = 0;

    const tick = (now: number) => {
      const dt = Math.min(0.05, Math.max(0.001, (now - prev) / 1000));
      prev = now;
      if (now - lastLaneSync > 500) {
        lanesRef.current = computeLanes(roamRef.current, columnMaxPx) || lanesRef.current;
        lastLaneSync = now;
      }
      const lanes = lanesRef.current;
      const list = spritesRef.current;
      const liveCard = document.querySelector<HTMLElement>("[data-agent-live-card]");
      const liveY = liveCard ? liveCard.getBoundingClientRect().top + 40 : null;
      const anchors = document.querySelectorAll<HTMLElement>("[data-agent-result-anchor]");
      const lastAnchor = anchors.length > 0 ? anchors[anchors.length - 1] : null;
      const ian = orbCenter("orchestrator");

      list.forEach((sp, idx) => {
        const sim = simsRef.current.get(sp.role);
        const node = nodesRef.current.get(sp.role);
        if (!sim || !node) return;
        const elapsed = now - sim.phaseStartMs;
        let k = 10;
        let c = 6;
        let targetScale = 1;

        if (sim.phase === "fly" && lanes) {
          const lane = (sim.side === -1 ? lanes.left : lanes.right) || lanes.left || lanes.right;
          if (lane && now >= sim.nextWanderMs) {
            const anchorY = liveY ?? (lanes.y0 + lanes.y1) / 2;
            // Cada compañero tiene su "franja" vertical para no apilarse en márgenes estrechos.
            const sameSide = list.filter((o) => simsRef.current.get(o.role)?.side === sim.side);
            const slotIdx = Math.max(0, sameSide.indexOf(sp));
            const slot = (slotIdx - (sameSide.length - 1) / 2) * 96;
            sim.tx = rand(lane.x0 + SIZE / 2, lane.x1 - SIZE / 2);
            sim.ty = clamp(anchorY + slot + rand(-30, 30), lanes.y0, lanes.y1);
            sim.nextWanderMs = now + rand(1600, 3400);
          }
        } else if (sim.phase === "deliver") {
          k = 16;
          c = 7.5;
          if (lastAnchor) {
            const r = lastAnchor.getBoundingClientRect();
            // Se posa en el margen, a la altura de la cabecera de la respuesta, sin taparla.
            const sameDeliver = list.filter((o) => simsRef.current.get(o.role)?.phase === "deliver");
            const di = Math.max(0, sameDeliver.indexOf(sp));
            sim.tx = r.left - SIZE * 0.5 - 12;
            sim.ty = clamp(r.top + SIZE * 0.5 + di * (SIZE + 26), 60, window.innerHeight - 90);
            if (!lastAnchor.classList.contains("agent-delivered")) {
              lastAnchor.style.setProperty("--delivered-color", agentColor(sp.role));
              lastAnchor.classList.add("agent-delivered");
              window.setTimeout(() => lastAnchor.classList.remove("agent-delivered"), 1800);
            }
          }
          if ((lastAnchor && elapsed > 1300) || elapsed > 2200 || (!lastAnchor && elapsed > 400)) {
            sim.phase = "home";
            sim.phaseStartMs = now;
            setSprites((cur) => cur.map((x) => (x.role === sp.role ? { ...x, phase: "home" } : x)));
          }
        } else if (sim.phase === "home") {
          k = 14;
          c = 7;
          targetScale = 0.6;
          const seat = orbCenter(sp.role);
          if (seat) {
            sim.tx = seat.x;
            sim.ty = seat.y;
          }
          const dist = Math.hypot(sim.tx - sim.x, sim.ty - sim.y);
          if ((dist < 18 && elapsed > 300) || elapsed > 2200 || !seat) {
            node.style.opacity = "0";
            removeSprite(sp.role);
            return;
          }
          node.style.opacity = dist < 70 ? (0.3 + dist / 100).toFixed(2) : "1";
        }

        // Muelle amortiguado hacia el objetivo
        let ax = (sim.tx - sim.x) * k - sim.vx * c;
        let ay = (sim.ty - sim.y) * k - sim.vy * c;
        // Repulsión suave entre compañeros para que no se solapen
        list.forEach((other) => {
          if (other === sp) return;
          const o = simsRef.current.get(other.role);
          if (!o) return;
          const dx = sim.x - o.x;
          const dy = sim.y - o.y;
          const d2 = dx * dx + dy * dy;
          const R = 92; // orbe + etiqueta
          if (d2 > 1 && d2 < R * R) {
            const d = Math.sqrt(d2);
            const f = ((R - d) / R) * 1400;
            // En carriles estrechos se separan sobre todo en vertical.
            ax += (dx / d) * f * 0.5;
            ay += (dy / d) * f + (dy === 0 ? f : 0);
          }
        });
        sim.vx += ax * dt;
        sim.vy += ay * dt;
        sim.x += sim.vx * dt;
        sim.y += sim.vy * dt;
        sim.scale += (targetScale - sim.scale) * Math.min(1, dt * 6);

        // En vuelo libre nunca invade la columna de lectura
        if (sim.phase === "fly" && lanes && elapsed > 900) {
          const lane = (sim.side === -1 ? lanes.left : lanes.right) || lanes.left || lanes.right;
          if (lane) {
            const minX = lane.x0 + SIZE / 2;
            const maxX = lane.x1 - SIZE / 2 - 8;
            if (sim.x < minX || sim.x > maxX) {
              sim.x = clamp(sim.x, minX, maxX);
              sim.vx *= -0.3;
            }
          }
        }

        const bob = Math.sin(now * 0.0021 + sim.seed) * 3.5;
        const tilt = clamp(sim.vx * 0.045, -14, 14);
        node.style.transform = `translate3d(${(sim.x - SIZE / 2).toFixed(1)}px, ${(sim.y - SIZE / 2 + bob).toFixed(
          1,
        )}px, 0) rotate(${tilt.toFixed(1)}deg) scale(${sim.scale.toFixed(3)})`;

        // Hilo de delegación desde Ian hasta el especialista
        const thread = threadsRef.current.get(sp.role);
        if (thread) {
          if (ian && sim.phase === "fly") {
            // Sale del borde del orbe de Ian, no de su cara.
            const dxI = sim.x - ian.x;
            const dyI = sim.y - ian.y;
            const dI = Math.max(1, Math.hypot(dxI, dyI));
            const sx = ian.x + (dxI / dI) * ian.r;
            const sy = ian.y + (dyI / dI) * ian.r;
            const mx = (sx + sim.x) / 2;
            const my = Math.min(sy, sim.y) - 50;
            thread.setAttribute(
              "d",
              `M ${sx.toFixed(1)} ${sy.toFixed(1)} Q ${mx.toFixed(1)} ${my.toFixed(1)} ${sim.x.toFixed(1)} ${sim.y.toFixed(1)}`,
            );
            thread.style.opacity = "0.55";
          } else {
            thread.style.opacity = "0";
          }
        }
      });

      raf = window.requestAnimationFrame(tick);
    };
    raf = window.requestAnimationFrame(tick);
    return () => window.cancelAnimationFrame(raf);
  }, [hasSprites, roamRef, columnMaxPx, removeSprite]);

  if (!enabled || sprites.length === 0) return null;

  const activity = activityByAgent(steps);

  return (
    <div className="agent-swarm-layer" aria-label="Especialistas trabajando">
      <svg aria-hidden="true" className="absolute inset-0 w-full h-full pointer-events-none">
        {sprites.map((sp) => (
          <path
            key={sp.role}
            ref={(el) => {
              if (el) threadsRef.current.set(sp.role, el);
              else threadsRef.current.delete(sp.role);
            }}
            className="agent-swarm-thread"
            stroke={agentColor(sp.role)}
            style={{ opacity: 0 }}
          />
        ))}
      </svg>
      {sprites.map((sp, idx) => {
        const prof = ROLE_PROFILES[sp.role];
        const act = activity[sp.role];
        const faceState: AvatarState =
          sp.failed ? "error" : sp.phase === "fly" ? (isBusy ? state : "working") : sp.phase === "deliver" ? "speaking" : "idle";
        return (
          <div
            key={sp.role}
            ref={(el) => {
              if (el) nodesRef.current.set(sp.role, el);
              else nodesRef.current.delete(sp.role);
            }}
            className="agent-swarm-sprite group"
            data-phase={sp.phase}
            style={{ width: SIZE, height: SIZE, transform: "translate3d(-200px,-200px,0)" }}
          >
            <button
              type="button"
              onClick={() => onInspectAgent(sp.role)}
              aria-label={`${prof.name} (${prof.profession})${act ? ` · ${act.label}` : ""}. Abrir su ficha y traza`}
              title={`${prof.name} · ${act ? act.label : prof.profession} — pulsa para ver su traza`}
              className="relative w-full h-full rounded-full agent-orb-surface flex items-center justify-center focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75"
              style={
                {
                  border: `1.5px solid ${sp.failed ? "rgba(251,113,133,0.8)" : agentColor(sp.role)}`,
                  boxShadow: `0 8px 24px ${agentColor(sp.role)}40, inset 0 0 14px ${agentColor(sp.role)}22`,
                  "--agent-color": agentColor(sp.role),
                } as React.CSSProperties
              }
            >
              <OrganicFaceSvg
                role={sp.role}
                state={faceState}
                sizeClass="w-[80%] h-[56%]"
                phaseOffset={idx * 0.9 + 0.3}
                reducedMotion={false}
                isOrbit
              />
              {sp.phase === "fly" && act && (
                <span className="pointer-events-none absolute -top-3 -right-3">
                  <ToolPropBadge activity={act} color={agentColor(sp.role)} compact />
                </span>
              )}
              {sp.phase !== "fly" && !sp.failed && (
                <span className="agent-cheer-badge pointer-events-none absolute -top-1 -right-1 w-4.5 h-4.5 rounded-full bg-emerald-500 text-white flex items-center justify-center shadow">
                  <Check className="w-3 h-3" aria-hidden="true" />
                </span>
              )}
            </button>
            <span
              translate="no"
              className="pointer-events-none absolute left-1/2 -translate-x-1/2 top-full mt-1 px-1.5 py-0.5 rounded-full glass-pill text-[10px] whitespace-nowrap text-fg opacity-80 group-hover:opacity-100"
            >
              {prof.name}
              {act && sp.phase === "fly" && (
                <span className="hidden group-hover:inline text-fg-2"> · {act.label}</span>
              )}
            </span>
          </div>
        );
      })}
    </div>
  );
};
