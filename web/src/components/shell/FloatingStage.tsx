import React, { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Check, RotateCcw } from "lucide-react";
import type { AvatarState, LiveAgentsSnapshot, LiveStepItem } from "../../types";
import type { AgentLifeMode } from "../../utils/agentLife";
import { humanToolLabel } from "../../utils/toolLabels";
import { ROLE_PROFILES, type AvatarRole, type SubagentOrbItem } from "../IanFace";
import { activityByAgent, ToolPropBadge, type AgentActivity } from "../AgentToolProp";
import { useReducedMotion } from "../uiMotion";
import { Mola } from "./Mola";
import { useDesign } from "./useDesign";

interface PointerNorm {
  x: number;
  y: number;
  activeUntil: number;
}

export interface FloatingStageProps {
  state: AvatarState;
  activeAgents: string[];
  activeSubagents?: SubagentOrbItem[];
  activeToolLabel?: string | null;
  steps?: LiveStepItem[];
  errorMessage?: string | null;
  liveJobs?: LiveAgentsSnapshot;
  voiceEnergyRef?: React.MutableRefObject<number>;
  auraRef?: React.RefObject<HTMLDivElement>;
  callActive?: boolean;
  paused?: boolean;
  lifeMode?: AgentLifeMode;
  detachedRoles?: string[];
  onInspectAgent: (agentId: string) => void;
  onRetry?: () => void;
  onInterruptVoice?: () => void;
}

const ALL_ROLES: AvatarRole[] = ["orchestrator", "engineer", "graphics", "browser"];

const STATE_WORD: Record<AvatarState, string> = {
  idle: "En calma",
  listening: "Escuchando",
  thinking: "Pensando",
  working: "Trabajando",
  speaking: "Hablando",
  error: "Algo ha fallado",
};

function cap(text: string): string {
  return text ? text.charAt(0).toUpperCase() + text.slice(1) : text;
}

function clip(text: string, n: number): string {
  const t = text.replace(/\s+/g, " ").trim();
  return t.length > n ? `${t.slice(0, n - 1).trimEnd()}…` : t;
}

/**
 * Escena de los diseños Visión y Juguete: las molas FLOTAN (sin tarjetas). El agente en foco sube y
 * crece (Ian por defecto); el resto del equipo flota debajo, cada uno con su texto de estado.
 * Todo con flex + CSS: no hay posiciones calculadas. En móvil, una banda compacta arriba.
 */
export const FloatingStage: React.FC<FloatingStageProps> = ({
  state,
  activeAgents,
  activeSubagents = [],
  activeToolLabel,
  steps = [],
  errorMessage,
  liveJobs,
  voiceEnergyRef,
  auraRef,
  callActive = false,
  paused = false,
  lifeMode = "free",
  detachedRoles = [],
  onInspectAgent,
  onRetry,
  onInterruptVoice,
}) => {
  const design = useDesign();
  const systemReducedMotion = useReducedMotion();
  const reducedMotion = systemReducedMotion || lifeMode === "off";
  const [hovered, setHovered] = useState<AvatarRole | null>(null);
  const [celebrating, setCelebrating] = useState<AvatarRole[]>([]);
  const [box, setBox] = useState<{ w: number; h: number }>({ w: 520, h: 700 });
  const [isDesktop, setIsDesktop] = useState(() => window.matchMedia("(min-width: 768px)").matches);
  const [docHidden, setDocHidden] = useState(() => document.hidden);
  const pointerNormRef = useRef<PointerNorm>({ x: 0, y: 0, activeUntil: 0 });
  const rootRef = useRef<HTMLDivElement | null>(null);
  const btnRefs = useRef<Partial<Record<AvatarRole, HTMLButtonElement | null>>>({});
  const [beams, setBeams] = useState<Array<{ role: AvatarRole; d: string }>>([]);

  useEffect(() => {
    const mq = window.matchMedia("(min-width: 768px)");
    const on = () => setIsDesktop(mq.matches);
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, []);
  useEffect(() => {
    const on = () => setDocHidden(document.hidden);
    document.addEventListener("visibilitychange", on);
    return () => document.removeEventListener("visibilitychange", on);
  }, []);
  useEffect(() => {
    const el = rootRef.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const sync = () => {
      const r = el.getBoundingClientRect();
      if (r.width > 40 && r.height > 40) setBox((b) => (Math.abs(b.w - r.width) < 1 && Math.abs(b.h - r.height) < 1 ? b : { w: r.width, h: r.height }));
    };
    sync();
    const obs = new ResizeObserver(sync);
    obs.observe(el);
    return () => obs.disconnect();
  }, []);

  // La mirada sigue al puntero (solo puntero fino y con vida activada).
  useEffect(() => {
    if (reducedMotion || paused) return;
    if (!window.matchMedia("(pointer: fine)").matches) return;
    const onMove = (e: PointerEvent) => {
      const w = window.innerWidth || 1;
      const h = window.innerHeight || 1;
      pointerNormRef.current.x = Math.max(-1, Math.min(1, (e.clientX / w) * 2 - 1));
      pointerNormRef.current.y = Math.max(-1, Math.min(1, (e.clientY / h) * 2 - 1));
      pointerNormRef.current.activeUntil = performance.now() + 2600;
    };
    const onLeave = () => {
      pointerNormRef.current.activeUntil = 0;
    };
    window.addEventListener("pointermove", onMove, { passive: true });
    document.addEventListener("mouseleave", onLeave);
    return () => {
      window.removeEventListener("pointermove", onMove);
      document.removeEventListener("mouseleave", onLeave);
    };
  }, [paused, reducedMotion]);

  const normalizedActive = activeAgents.filter((a): a is AvatarRole => a in ROLE_PROFILES && !detachedRoles.includes(a));
  const centerRoles: AvatarRole[] = normalizedActive.length > 0 ? normalizedActive : ["orchestrator"];
  const isBusy = state === "thinking" || state === "working";
  const activity = activityByAgent(steps);
  const awayNames = detachedRoles
    .filter((r): r is AvatarRole => r in ROLE_PROFILES && r !== "orchestrator")
    .map((r) => ROLE_PROFILES[r].name);
  if (isBusy && awayNames.length > 0) {
    activity.orchestrator = {
      tool: "delegate_to_team",
      label: `coordinando a ${awayNames.length > 2 ? `${awayNames.length} especialistas` : awayNames.join(" y ")}`,
      status: "active",
    };
  }
  const primaryRole: AvatarRole = centerRoles[centerRoles.length - 1] || "orchestrator";
  const primaryProfile = ROLE_PROFILES[primaryRole];
  const stagePaused = paused || docHidden;

  // Celebración breve (salto + ✓) de quien acaba de terminar con éxito.
  const prevBusyRef = useRef<{ busy: boolean; roles: AvatarRole[] }>({ busy: false, roles: [] });
  const celebrateTimerRef = useRef<number>(0);
  const centerKey = centerRoles.join(",");
  useEffect(() => {
    const prev = prevBusyRef.current;
    prevBusyRef.current = { busy: isBusy, roles: isBusy ? centerRoles : prev.roles };
    if (prev.busy && !isBusy && state !== "error" && !reducedMotion) {
      setCelebrating(prev.roles.length > 0 ? prev.roles : ["orchestrator"]);
      window.clearTimeout(celebrateTimerRef.current);
      celebrateTimerRef.current = window.setTimeout(() => setCelebrating([]), 1600);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isBusy, state, centerKey]);
  useEffect(() => () => window.clearTimeout(celebrateTimerRef.current), []);

  const crewRoles = ALL_ROLES.filter((r) => !centerRoles.includes(r));
  const multi = centerRoles.length > 1;

  // Tamaños (px de diámetro del cuerpo) según el hueco real de la columna.
  const { w, h } = box;
  let focusPx: number;
  let crewPx: number;
  if (!isDesktop) {
    focusPx = design === "juguete" ? 66 : 62;
    crewPx = design === "juguete" ? 50 : 46;
  } else if (design === "juguete") {
    focusPx = Math.round(Math.max(150, Math.min(h * 0.36, w * 0.56, 320)));
    crewPx = Math.round(Math.max(72, Math.min(h * 0.13, w * 0.19, 112)));
  } else {
    focusPx = Math.round(Math.max(132, Math.min(h * 0.27, w * 0.46, 232)));
    crewPx = Math.round(Math.max(54, Math.min(h * 0.085, w * 0.14, 76)));
  }
  if (multi && isDesktop) focusPx = Math.round(focusPx * 0.68);

  // Hilo de delegación Ian → especialista activo (solo mientras Ian no es el foco).
  const beamTargets = isBusy && !centerRoles.includes("orchestrator") && isDesktop ? centerRoles : [];
  const beamKey = beamTargets.join(",");
  useLayoutEffect(() => {
    const root = rootRef.current;
    const from = btnRefs.current.orchestrator;
    if (!root || !from || beamTargets.length === 0) {
      setBeams((b) => (b.length ? [] : b));
      return;
    }
    const rr = root.getBoundingClientRect();
    const center = (el: HTMLElement) => {
      const body = el.querySelector<HTMLElement>(".mola-orb") || el;
      const r = body.getBoundingClientRect();
      return { x: r.left - rr.left + r.width / 2, y: r.top - rr.top + r.height / 2, rad: r.width / 2 };
    };
    const a = center(from);
    const next: Array<{ role: AvatarRole; d: string }> = [];
    for (const role of beamTargets) {
      const el = btnRefs.current[role];
      if (!el) continue;
      const t = center(el);
      const dx = t.x - a.x;
      const dy = t.y - a.y;
      const dist = Math.max(1, Math.hypot(dx, dy));
      const ux = dx / dist;
      const uy = dy / dist;
      const sx = a.x + ux * (a.rad + 6);
      const sy = a.y + uy * (a.rad + 6);
      const ex = t.x - ux * (t.rad + 10);
      const ey = t.y - uy * (t.rad + 10);
      const mx = (sx + ex) / 2 - uy * 28;
      const my = (sy + ey) / 2 + ux * 28;
      next.push({ role, d: `M ${sx.toFixed(1)} ${sy.toFixed(1)} Q ${mx.toFixed(1)} ${my.toFixed(1)} ${ex.toFixed(1)} ${ey.toFixed(1)}` });
    }
    setBeams(next);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [beamKey, w, h, focusPx, crewPx, isDesktop]);

  const lineFor = (role: AvatarRole): string => {
    const isCenter = centerRoles.includes(role);
    const act: AgentActivity | undefined = activity[role];
    if (detachedRoles.includes(role)) return "Trabajando en el chat";
    if (isCenter && isBusy) {
      if (act?.tool || (act && act.label)) return `${cap(act.label)}…`;
      if (activeToolLabel) return activeToolLabel;
      return `${STATE_WORD[state]}…`;
    }
    if (isCenter && state !== "idle") return STATE_WORD[state];
    const running = liveJobs?.running.find((j) => j.agent_name === role && !j.is_subagent);
    if (running) {
      return running.current_tool ? `${cap(humanToolLabel(running.current_tool))}…` : "Trabajando en segundo plano";
    }
    const last = liveJobs?.recent.find((j) => j.agent_name === role && !j.is_subagent);
    if (last) {
      const task = clip(last.task || "", 44);
      if (last.status === "error") return task ? `Falló: ${task}` : "Algo falló";
      if (last.status === "done" && task) return `Terminó: ${task}`;
    }
    return STATE_WORD.idle;
  };

  const renderAgent = (role: AvatarRole, idx: number, isCenter: boolean, px: number) => {
    const prof = ROLE_PROFILES[role];
    const isHov = hovered === role;
    const isDetached = detachedRoles.includes(role);
    const isCheering = celebrating.includes(role);
    const hasRunningJob = Boolean(liveJobs?.running.some((j) => j.agent_name === role && !j.is_subagent));
    const roleState: AvatarState = isCenter ? state : hasRunningJob ? "working" : "idle";
    const roleActivity = isCenter && isBusy ? activity[role] : undefined;
    const line = lineFor(role);
    let lookAt: { x: number; y: number } | null = null;
    if (!isCenter && isBusy && !isDetached) lookAt = { x: 0, y: -0.6 };
    const showCaption = isCenter && state === "error" && errorMessage;
    return (
      <button
        key={role}
        ref={(el) => {
          btnRefs.current[role] = el;
        }}
        type="button"
        data-agent-orb={role}
        data-agent-tint={role}
        data-center={isCenter ? "" : undefined}
        data-detached={isDetached ? "" : undefined}
        data-state={roleState}
        onClick={() => onInspectAgent(role)}
        onPointerEnter={() => setHovered(role)}
        onPointerLeave={() => setHovered((cur) => (cur === role ? null : cur))}
        aria-label={`Ver a ${prof.name} — ${prof.profession}${isDetached ? " (trabajando en el chat)" : ""}`}
        title={
          isDetached
            ? `${prof.name} ha salido a trabajar en el chat (pulsa para ver su ficha)`
            : `${prof.name} — ${prof.profession} (pulsa para abrir ficha)`
        }
        className={`sf-agent ${isCenter ? "sf-agent--focus" : "sf-agent--crew"}`}
      >
        <span className="sf-agent__mola" style={{ width: px, height: px }}>
          {roleActivity && (
            <span key={`${roleActivity.tool || "think"}`} className="sf-agent__prop" aria-hidden="true">
              <ToolPropBadge activity={roleActivity} color={prof.color} animate={!reducedMotion} compact={px < 110} />
            </span>
          )}
          {isCheering && (
            <span aria-hidden="true" className="agent-cheer-badge sf-agent__cheer">
              <Check className="w-3 h-3" />
            </span>
          )}
          {activeSubagents
            .filter((sub) => sub.parent_agent === role)
            .slice(0, 4)
            .map((sub, sIdx, arr) => (
              <span
                key={sub.job_id}
                aria-label={`Subagente activo: ${sub.role_name}`}
                title={`Subagente temporal: ${sub.role_name}`}
                style={{ transform: `rotate(${Math.round((360 / arr.length) * sIdx)}deg)` }}
                className="sf-sat"
              >
                <span className={`sf-sat__orbit ${reducedMotion ? "" : "animate-subagent-orbit"}`}>
                  <span className={`sf-sat__dot ${reducedMotion ? "" : "animate-subagent-counter"}`}>
                    <i />
                    <i />
                  </span>
                </span>
              </span>
            ))}
          <Mola
            role={role}
            state={roleState}
            size={px}
            phaseOffset={idx * 0.85}
            paused={stagePaused || isDetached}
            reducedMotion={reducedMotion}
            isOrbit={!isCenter}
            hovered={isHov}
            cheering={isCheering}
            lookAt={lookAt}
            pointerNormRef={pointerNormRef}
            voiceEnergyRef={isCenter ? voiceEnergyRef : undefined}
            haloRef={isCenter && role === primaryRole ? (auraRef as React.Ref<HTMLSpanElement>) : undefined}
            haloVoice={isCenter && role === primaryRole && callActive && state === "listening"}
          />
        </span>
        <span className="sf-agent__label">
          <span className="sf-agent__name" translate="no">
            {isCenter && state !== "idle" && <i className="sf-agent__dot" aria-hidden="true" />}
            <b>{prof.name}</b>
            {(isCenter || isHov) && <span className="sf-agent__role">{prof.profession}</span>}
            {isCenter && state === "speaking" && (
              <span className="sf-agent__voice" aria-hidden="true">
                <i className="animate-voice-bar-1" />
                <i className="animate-voice-bar-2" />
                <i className="animate-voice-bar-3" />
              </span>
            )}
          </span>
          <span className="sf-agent__line">{showCaption ? clip(errorMessage || "", 90) : line}</span>
        </span>
      </button>
    );
  };

  const statusBlock = (
    <div aria-live="polite" className="sf-status">
      {state === "listening" && (
        <span className="sf-chip sf-chip--listen">
          <i aria-hidden="true" className="animate-pulse" />
          {callActive ? "Llamada activa" : "Escuchando…"}
        </span>
      )}
      {state === "speaking" && onInterruptVoice && (
        <span className="sf-chip sf-chip--ok">
          <i aria-hidden="true" className="animate-pulse" />
          <span>{primaryProfile.name}</span>
          <button type="button" onClick={onInterruptVoice} className="sf-chip__btn pressable">
            Cortar voz
          </button>
        </span>
      )}
      {state === "error" && (
        <span className="sf-chip sf-chip--err">
          <i aria-hidden="true" />
          <span className="sf-chip__text">{errorMessage || "Error procesando la petición."}</span>
          {onRetry && (
            <button type="button" onClick={onRetry} className="sf-chip__btn pressable">
              <RotateCcw className="w-3 h-3" aria-hidden="true" />
              Reintentar
            </button>
          )}
        </span>
      )}
    </div>
  );

  const showStatus = state === "listening" || state === "speaking" || state === "error";

  return (
    <div
      ref={rootRef}
      className="fstage"
      data-design={design}
      data-multi={multi ? "" : undefined}
      aria-label="Flota de agentes"
      role="group"
    >
      {beams.length > 0 && (
        <svg aria-hidden="true" className="fstage__beams" width={w} height={h} viewBox={`0 0 ${w} ${h}`}>
          {beams.map((b) => (
            <g key={b.role} style={{ color: `var(--mola-${b.role === "orchestrator" ? "ian" : b.role === "engineer" ? "val" : b.role === "graphics" ? "nat" : "eli"}-fg)` }}>
              <path d={b.d} fill="none" stroke="currentColor" strokeOpacity={0.55} strokeWidth={1.6} strokeDasharray="5 7" className={reducedMotion ? "" : "agent-beam-dash"} />
              {!reducedMotion && (
                <circle r={3.4} fill="currentColor">
                  <animateMotion dur="1.6s" repeatCount="indefinite" path={b.d} />
                </circle>
              )}
            </g>
          ))}
        </svg>
      )}

      <div className="fstage__focus">
        {centerRoles.map((role) => renderAgent(role, ALL_ROLES.indexOf(role), true, focusPx))}
      </div>

      {showStatus && statusBlock}

      <div className="fstage__crew" role="group" aria-label="Especialistas de la flota">
        {crewRoles.map((role) => renderAgent(role, ALL_ROLES.indexOf(role), false, crewPx))}
      </div>
    </div>
  );
};

export default FloatingStage;
