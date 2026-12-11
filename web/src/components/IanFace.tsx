import React, { useEffect, useRef, useState } from "react";
import { Check, RotateCcw } from "lucide-react";
import type { AgentId, AvatarState, LiveStepItem } from "../types";
import type { AgentLifeMode } from "../utils/agentLife";
import { AgentTitle } from "./AgentTitle";
import { activityByAgent, ToolPropBadge } from "./AgentToolProp";
import { useReducedMotion } from "./uiMotion";

export type ProcessStep = LiveStepItem;

interface PointerNorm {
  x: number;
  y: number;
  activeUntil: number;
}

export interface SubagentOrbItem {
  job_id: string;
  parent_agent: string;
  role_name: string;
}

interface IanFaceProps {
  state: AvatarState;
  activeAgents: string[];
  activeSubagents?: SubagentOrbItem[];
  activeToolLabel?: string | null;
  steps?: ProcessStep[];
  errorMessage?: string | null;
  voiceLevel?: number;
  voiceEnergyRef?: React.MutableRefObject<number>;
  auraRef?: React.RefObject<HTMLDivElement>;
  callActive?: boolean;
  paused?: boolean;
  compactStage?: boolean;
  chatOpen?: boolean;
  layoutMode?: "stage" | "rail";
  /** Nivel de animación elegido en Ajustes (off / sutil / libre). */
  lifeMode?: AgentLifeMode;
  /** Especialistas que han salido volando a la capa libre: dejan su asiento vacío. */
  detachedRoles?: string[];
  onInspectAgent: (agentId: string) => void;
  onRetry?: () => void;
  onInterruptVoice?: () => void;
}

export type AvatarRole = Exclude<AgentId, "stt">;

interface RoleProfile {
  id: AvatarRole;
  name: string;
  profession: string;
  color: string;
  fill: string;
  lightInk: string;
  listeningFill: string;
  speakingFill: string;
  ringStyle: string;
  lRx: number;
  lRy: number;
  rRx: number;
  rRy: number;
  eyeSpacing: number;
  eyeY: number;
  lSkewX: number;
  lSkewY: number;
  rSkewX: number;
  rSkewY: number;
  topCurve: number;
  botCurve: number;
  sideCurve: number;
  mouthRx: number;
  mouthRy: number;
  mouthY: number;
  motionStyle: "expressive" | "scan" | "tick" | "analyze" | "tinker" | "sketch" | "dream";
}

export const ROLE_PROFILES: Record<AvatarRole, RoleProfile> = {
  orchestrator: {
    id: "orchestrator",
    name: "Ian",
    profession: "Orquestador",
    color: "#E89B48",
    fill: "#F6F1E7",
    lightInk: "#B45309",
    listeningFill: "#FDE68A",
    speakingFill: "#FFFBEB",
    ringStyle: "rgba(232, 155, 72, 0.52)",
    lRx: 20.5,
    lRy: 23.5,
    rRx: 19.5,
    rRy: 22.5,
    eyeSpacing: 44,
    eyeY: 61,
    lSkewX: -1.9,
    lSkewY: 1.3,
    rSkewX: 2.0,
    rSkewY: -1.2,
    topCurve: 0.59,
    botCurve: 0.53,
    sideCurve: 0.57,
    mouthRx: 21,
    mouthRy: 8.5,
    mouthY: 118,
    motionStyle: "expressive",
  },
  calendar: {
    id: "calendar",
    name: "Claudia",
    profession: "Secretaria",
    color: "#60A5FA",
    fill: "#DBEAFE",
    lightInk: "#2563EB",
    listeningFill: "#EFF6FF",
    speakingFill: "#F0F9FF",
    ringStyle: "rgba(96, 165, 250, 0.50)",
    lRx: 18.5,
    lRy: 25.5,
    rRx: 20,
    rRy: 24,
    eyeSpacing: 42,
    eyeY: 59,
    lSkewX: -1.3,
    lSkewY: -1.4,
    rSkewX: 1.5,
    rSkewY: 1.2,
    topCurve: 0.55,
    botCurve: 0.61,
    sideCurve: 0.59,
    mouthRx: 20,
    mouthRy: 9.2,
    mouthY: 118,
    motionStyle: "tick",
  },
  librarian: {
    id: "librarian",
    name: "Aitor",
    profession: "Bibliotecario",
    color: "#FBBF24",
    fill: "#FDE68A",
    lightInk: "#A16207",
    listeningFill: "#FEF3C7",
    speakingFill: "#FFFBEB",
    ringStyle: "rgba(251, 191, 36, 0.50)",
    lRx: 24,
    lRy: 16.5,
    rRx: 23.5,
    rRy: 16,
    eyeSpacing: 46,
    eyeY: 63,
    lSkewX: 2.4,
    lSkewY: 1.1,
    rSkewX: -2.2,
    rSkewY: 1.0,
    topCurve: 0.64,
    botCurve: 0.48,
    sideCurve: 0.52,
    mouthRx: 17,
    mouthRy: 7.4,
    mouthY: 116,
    motionStyle: "scan",
  },
  finance: {
    id: "finance",
    name: "Jaime",
    profession: "Economista",
    color: "#34D399",
    fill: "#A7F3D0",
    lightInk: "#059669",
    listeningFill: "#D1FAE5",
    speakingFill: "#ECFDF5",
    ringStyle: "rgba(52, 211, 153, 0.50)",
    lRx: 22.5,
    lRy: 14.5,
    rRx: 22.5,
    rRy: 14.5,
    eyeSpacing: 45,
    eyeY: 62,
    lSkewX: -2.6,
    lSkewY: 0.7,
    rSkewX: 2.6,
    rSkewY: -0.7,
    topCurve: 0.66,
    botCurve: 0.52,
    sideCurve: 0.46,
    mouthRx: 23,
    mouthRy: 6.5,
    mouthY: 117,
    motionStyle: "analyze",
  },
  engineer: {
    id: "engineer",
    name: "Valencia",
    profession: "Ingeniero",
    color: "#A78BFA",
    fill: "#DDD6FE",
    lightInk: "#7C3AED",
    listeningFill: "#EDE9FE",
    speakingFill: "#F5F3FF",
    ringStyle: "rgba(167, 139, 250, 0.50)",
    lRx: 21,
    lRy: 25.5,
    rRx: 21.5,
    rRy: 15.5,
    eyeSpacing: 44,
    eyeY: 60,
    lSkewX: -2.2,
    lSkewY: -1.6,
    rSkewX: 2.8,
    rSkewY: 1.5,
    topCurve: 0.57,
    botCurve: 0.58,
    sideCurve: 0.56,
    mouthRx: 18.5,
    mouthRy: 8.2,
    mouthY: 118,
    motionStyle: "tinker",
  },
  graphics: {
    id: "graphics",
    name: "Natalia",
    profession: "Analista de datos",
    color: "#FB7185",
    fill: "#FECDD3",
    lightInk: "#E11D48",
    listeningFill: "#FFE4E6",
    speakingFill: "#FFF1F2",
    ringStyle: "rgba(251, 113, 133, 0.52)",
    lRx: 23,
    lRy: 21,
    rRx: 19,
    rRy: 24,
    eyeSpacing: 43,
    eyeY: 61,
    lSkewX: 2.2,
    lSkewY: -1.8,
    rSkewX: -1.6,
    rSkewY: 1.9,
    topCurve: 0.61,
    botCurve: 0.57,
    sideCurve: 0.58,
    mouthRx: 19.5,
    mouthRy: 10.0,
    mouthY: 118,
    motionStyle: "sketch",
  },
  memory: {
    id: "memory",
    name: "Maia",
    profession: "Memoria",
    color: "#F472B6",
    fill: "#FBCFE8",
    lightInk: "#C026D3",
    listeningFill: "#FCE7F3",
    speakingFill: "#FDF2F8",
    ringStyle: "rgba(244, 114, 182, 0.50)",
    lRx: 22,
    lRy: 20,
    rRx: 21,
    rRy: 20.5,
    eyeSpacing: 43,
    eyeY: 63,
    lSkewX: 1.6,
    lSkewY: 1.8,
    rSkewX: -1.7,
    rSkewY: -1.6,
    topCurve: 0.62,
    botCurve: 0.62,
    sideCurve: 0.61,
    mouthRx: 15.5,
    mouthRy: 9.2,
    mouthY: 116,
    motionStyle: "dream",
  },
  music: {
    id: "music",
    name: "Sofía",
    profession: "Músico",
    color: "#1DB954",
    fill: "#BBF7D0",
    lightInk: "#15803D",
    listeningFill: "#DCFCE7",
    speakingFill: "#F0FDF4",
    ringStyle: "rgba(29, 185, 84, 0.50)",
    lRx: 21.5,
    lRy: 19.5,
    rRx: 20.5,
    rRy: 21.5,
    eyeSpacing: 43,
    eyeY: 62,
    lSkewX: 2.1,
    lSkewY: -1.4,
    rSkewX: -1.9,
    rSkewY: 1.5,
    topCurve: 0.63,
    botCurve: 0.58,
    sideCurve: 0.6,
    mouthRx: 18.5,
    mouthRy: 9.6,
    mouthY: 117,
    motionStyle: "dream",
  },
  trainer: {
    id: "trainer",
    name: "Matías",
    profession: "Entrenador",
    color: "#FC4C02",
    fill: "#FED7AA",
    lightInk: "#C2410C",
    listeningFill: "#FFEDD5",
    speakingFill: "#FFF7ED",
    ringStyle: "rgba(252, 76, 2, 0.52)",
    lRx: 23.0,
    lRy: 18.0,
    rRx: 23.0,
    rRy: 18.0,
    eyeSpacing: 45,
    eyeY: 61,
    lSkewX: -2.4,
    lSkewY: 1.0,
    rSkewX: 2.4,
    rSkewY: -1.0,
    topCurve: 0.62,
    botCurve: 0.52,
    sideCurve: 0.54,
    mouthRx: 21.5,
    mouthRy: 8.2,
    mouthY: 117,
    motionStyle: "tick",
  },
  teacher: {
    id: "teacher",
    name: "Mr. Che",
    profession: "Profesor",
    color: "#818CF8",
    fill: "#E0E7FF",
    lightInk: "#4338CA",
    listeningFill: "#EEF2FF",
    speakingFill: "#F5F7FF",
    ringStyle: "rgba(129, 140, 248, 0.52)",
    lRx: 20.5,
    lRy: 21.0,
    rRx: 20.5,
    rRy: 21.0,
    eyeSpacing: 42,
    eyeY: 61,
    lSkewX: 1.2,
    lSkewY: -0.6,
    rSkewX: -1.2,
    rSkewY: 0.6,
    topCurve: 0.66,
    botCurve: 0.6,
    sideCurve: 0.62,
    mouthRx: 19.5,
    mouthRy: 10.2,
    mouthY: 116,
    motionStyle: "expressive",
  },
  browser: {
    id: "browser",
    name: "Elias",
    profession: "Navegante",
    color: "#2DD4BF",
    fill: "#CCFBF1",
    lightInk: "#0F766E",
    listeningFill: "#F0FDFA",
    speakingFill: "#F0FDFA",
    ringStyle: "rgba(45, 212, 191, 0.52)",
    lRx: 22.0,
    lRy: 17.0,
    rRx: 19.0,
    rRy: 20.0,
    eyeSpacing: 44,
    eyeY: 62,
    lSkewX: -1.8,
    lSkewY: 1.2,
    rSkewX: 1.6,
    rSkewY: -1.1,
    topCurve: 0.6,
    botCurve: 0.55,
    sideCurve: 0.58,
    mouthRx: 20.0,
    mouthRy: 8.8,
    mouthY: 117,
    motionStyle: "scan",
  },
};

const ALL_ROLES: AvatarRole[] = [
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
];

const MOUTH_KEYFRAMES = [
  { rx: 25, ry: 15.5, sx: 2.2, sy: 1.0 },
  { rx: 15, ry: 18.0, sx: -1.6, sy: -0.9 },
  { rx: 29, ry: 10.5, sx: 2.4, sy: 0.6 },
  { rx: 19, ry: 16.5, sx: -1.3, sy: 1.2 },
  { rx: 27, ry: 13.5, sx: 1.4, sy: -0.7 },
  { rx: 14, ry: 12.0, sx: -0.8, sy: 0.5 },
];

function buildOrganicBlobCoords(
  cx: number,
  cy: number,
  rx: number,
  ry: number,
  skewX = 0,
  skewY = 0,
  topCurve = 0.56,
  botCurve = 0.56,
  sideCurve = 0.56,
): number[] {
  const kxTop = rx * topCurve;
  const kxBot = rx * botCurve;
  const kySide = ry * sideCurve;

  const tx = cx + skewX;
  const ty = cy - ry;
  const rgtX = cx + rx;
  const rgtY = cy + skewY;
  const bx = cx - skewX * 0.7;
  const by = cy + ry;
  const lftX = cx - rx;
  const lftY = cy - skewY * 0.8;

  return [
    tx, ty,
    tx + kxTop, ty, rgtX, rgtY - kySide, rgtX, rgtY,
    rgtX, rgtY + kySide, bx + kxBot, by, bx, by,
    bx - kxBot, by, lftX, lftY + kySide, lftX, lftY,
    lftX, lftY - kySide, tx - kxTop, ty, tx, ty,
  ];
}

function coordsToPath(c: number[]): string {
  return (
    `M ${c[0].toFixed(1)} ${c[1].toFixed(1)} ` +
    `C ${c[2].toFixed(1)} ${c[3].toFixed(1)}, ${c[4].toFixed(1)} ${c[5].toFixed(1)}, ${c[6].toFixed(1)} ${c[7].toFixed(1)} ` +
    `C ${c[8].toFixed(1)} ${c[9].toFixed(1)}, ${c[10].toFixed(1)} ${c[11].toFixed(1)}, ${c[12].toFixed(1)} ${c[13].toFixed(1)} ` +
    `C ${c[14].toFixed(1)} ${c[15].toFixed(1)}, ${c[16].toFixed(1)} ${c[17].toFixed(1)}, ${c[18].toFixed(1)} ${c[19].toFixed(1)} ` +
    `C ${c[20].toFixed(1)} ${c[21].toFixed(1)}, ${c[22].toFixed(1)} ${c[23].toFixed(1)}, ${c[24].toFixed(1)} ${c[25].toFixed(1)} Z`
  );
}

function lerpCoordsInPlace(cur: number[], target: number[], alpha: number): void {
  for (let i = 0; i < cur.length; i++) {
    cur[i] += (target[i] - cur[i]) * alpha;
  }
}

interface OrganicFaceSvgProps {
  role: AvatarRole;
  state: AvatarState;
  sizeClass: string;
  phaseOffset?: number;
  paused?: boolean;
  reducedMotion: boolean;
  isOrbit?: boolean;
  homeBias?: { x: number; y: number };
  hovered?: boolean;
  pointerNormRef?: React.MutableRefObject<PointerNorm>;
  voiceEnergyRef?: React.MutableRefObject<number>;
  /** Dirección normalizada (-1..1) a la que mirar con prioridad sobre el cursor (p. ej. quien trabaja). */
  lookAt?: { x: number; y: number } | null;
}

export const OrganicFaceSvg: React.FC<OrganicFaceSvgProps> = React.memo(
  ({
    role,
    state,
    sizeClass,
    phaseOffset = 0,
    paused = false,
    reducedMotion,
    isOrbit = false,
    homeBias,
    hovered = false,
    pointerNormRef,
    voiceEnergyRef,
    lookAt = null,
  }) => {
    const profile = ROLE_PROFILES[role];
    const lookAtRef = useRef(lookAt);
    lookAtRef.current = lookAt;
    const leftEyeRef = useRef<SVGPathElement>(null);
    const rightEyeRef = useRef<SVGPathElement>(null);
    const mouthRef = useRef<SVGPathElement>(null);
    const headGroupRef = useRef<SVGGElement>(null);

    const stateRef = useRef(state);
    stateRef.current = state;
    const profileRef = useRef(profile);
    profileRef.current = profile;
    const hoveredRef = useRef(hovered);
    hoveredRef.current = hovered;
    const homeBiasRef = useRef(homeBias);
    homeBiasRef.current = homeBias;

    useEffect(() => {
      const applyStaticPose = (curState: AvatarState, p: RoleProfile) => {
        let lRx = p.lRx;
        let lRy = p.lRy;
        let rRx = p.rRx;
        let rRy = p.rRy;
        let mRx = p.mouthRx;
        let mRy = p.mouthRy;
        let mCy = p.mouthY;
        let mSkewX = 1.2;
        let tilt = 0;

        if (curState === "listening") {
          lRx *= 1.1;
          lRy *= 1.1;
          rRx *= 1.1;
          rRy *= 1.1;
          mRx = 14;
          mRy = 10;
        } else if (curState === "thinking" || curState === "working") {
          lRy *= curState === "working" ? 0.86 : 0.92;
          rRy *= curState === "working" ? 0.86 : 0.92;
          mRx = curState === "working" ? 18 : 15;
          mRy = curState === "working" ? 6.2 : 7;
          tilt = curState === "working" ? 2 : -2;
        } else if (curState === "speaking") {
          mRx = 22;
          mRy = 13.5;
        } else if (curState === "error") {
          lRx *= 1.15;
          lRy = 11.5;
          rRx *= 1.1;
          rRy = 14.5;
          mRx = 24;
          mRy = 6.2;
          mCy = p.mouthY + 3;
          mSkewX = -2.4;
          tilt = -4;
        }

        const leftD = coordsToPath(
          buildOrganicBlobCoords(120 - p.eyeSpacing, p.eyeY, lRx, lRy, p.lSkewX, p.lSkewY, p.topCurve, p.botCurve, p.sideCurve),
        );
        const rightD = coordsToPath(
          buildOrganicBlobCoords(120 + p.eyeSpacing, p.eyeY, rRx, rRy, p.rSkewX, p.rSkewY, p.topCurve, p.botCurve, p.sideCurve),
        );
        const mouthD = coordsToPath(buildOrganicBlobCoords(120, mCy, mRx, mRy, mSkewX, 0.5, 0.61, 0.54, 0.53));

        if (leftEyeRef.current) leftEyeRef.current.setAttribute("d", leftD);
        if (rightEyeRef.current) rightEyeRef.current.setAttribute("d", rightD);
        if (mouthRef.current) mouthRef.current.setAttribute("d", mouthD);
        if (headGroupRef.current) headGroupRef.current.setAttribute("transform", `rotate(${tilt} 120 80)`);
      };

      if (reducedMotion || paused) {
        applyStaticPose(state, profile);
        return;
      }

      let rafId = 0;
      const p0 = profileRef.current;
      const curLeft = buildOrganicBlobCoords(120 - p0.eyeSpacing, p0.eyeY, p0.lRx, p0.lRy, p0.lSkewX, p0.lSkewY);
      const curRight = buildOrganicBlobCoords(120 + p0.eyeSpacing, p0.eyeY, p0.rRx, p0.rRy, p0.rSkewX, p0.rSkewY);
      const curMouth = buildOrganicBlobCoords(120, p0.mouthY, p0.mouthRx, p0.mouthRy, 1.2, 0.5);

      let gazeTargetX = 0;
      let gazeTargetY = 0;
      let curGazeX = 0;
      let curGazeY = 0;
      let gazeVelX = 0;
      let gazeVelY = 0;
      let nextGazeSwitchMs = performance.now() + 900 + phaseOffset * 400;
      let curTilt = 0;
      let tiltVel = 0;
      let prevNowMs = performance.now();

      // Blink timing tracked in closure (zero React re-renders)
      let nextBlinkMs = prevNowMs + 2200 + Math.random() * 2400;
      let leftBlinkStart = -1;
      let leftBlinkEnd = -1;
      let rightBlinkStart = -1;
      let rightBlinkEnd = -1;
      let doubleBlinkQueuedAt = -1;

      const stiffness = isOrbit ? 95 : 135;
      const damping = isOrbit ? 16 : 18;

      const tick = (nowMs: number) => {
        const dt = Math.min(0.05, Math.max(0.001, (nowMs - prevNowMs) * 0.001));
        prevNowMs = nowMs;
        const dtScale = dt * 60;

        const t = nowMs * 0.001 + phaseOffset;
        const p = profileRef.current;
        const curState = stateRef.current;
        const isHovered = hoveredRef.current;
        const bias = homeBiasRef.current;
        const ptr = pointerNormRef?.current;
        const pointerActive = Boolean(ptr && nowMs < ptr.activeUntil);
        const voiceEnergy = voiceEnergyRef?.current || 0;

        // Autonomous blink scheduling
        if (curState !== "error") {
          if (nowMs >= nextBlinkMs) {
            leftBlinkStart = nowMs;
            leftBlinkEnd = nowMs + 148;
            rightBlinkStart = nowMs + 36;
            rightBlinkEnd = nowMs + 190;
            doubleBlinkQueuedAt = Math.random() < 0.28 ? nowMs + 330 : -1;
            nextBlinkMs = nowMs + 2400 + Math.random() * 2400;
          } else if (doubleBlinkQueuedAt > 0 && nowMs >= doubleBlinkQueuedAt) {
            leftBlinkStart = nowMs;
            leftBlinkEnd = nowMs + 148;
            rightBlinkStart = nowMs + 36;
            rightBlinkEnd = nowMs + 190;
            doubleBlinkQueuedAt = -1;
          }
        }

        const isBlinkL = nowMs >= leftBlinkStart && nowMs <= leftBlinkEnd;
        const isBlinkR = nowMs >= rightBlinkStart && nowMs <= rightBlinkEnd;

        // Gaze target: watching a working teammate wins; then pointer; else natural curiosity
        const look = lookAtRef.current;
        if (look && !isHovered && curState === "idle") {
          const maxX = isOrbit ? 8 : 13;
          const maxY = isOrbit ? 5 : 8;
          gazeTargetX = look.x * maxX + Math.sin(t * 0.8) * 0.8;
          gazeTargetY = look.y * maxY + Math.cos(t * 0.6) * 0.6;
        } else if (pointerActive && ptr && (curState === "idle" || curState === "listening" || isHovered)) {
          const maxPtrX = isOrbit ? (isHovered ? 6 : 7.5) : 13.5;
          const maxPtrY = isOrbit ? (isHovered ? 4 : 4.8) : 8.5;
          gazeTargetX = ptr.x * maxPtrX;
          gazeTargetY = ptr.y * maxPtrY;
        } else {
          if (nowMs >= nextGazeSwitchMs) {
            const rangeX = curState === "idle" ? 10.5 : 5.0;
            const rangeY = curState === "idle" ? 6.0 : 3.0;
            const biasX = bias ? bias.x * 5.0 : 0;
            const biasY = bias ? bias.y * 3.0 : 0;
            gazeTargetX = biasX + (Math.random() * 2 - 1) * rangeX * (bias ? 0.55 : 1);
            gazeTargetY = biasY + (Math.random() * 2 - 1) * rangeY * (bias ? 0.55 : 1);
            nextGazeSwitchMs = nowMs + (1500 + Math.random() * 2200);
          }
        }

        // Spring-damped gaze integration (smooth momentum, frame-rate independent)
        const expDamp = Math.exp(-damping * dt);
        gazeVelX = (gazeVelX + (gazeTargetX - curGazeX) * stiffness * dt) * expDamp;
        gazeVelY = (gazeVelY + (gazeTargetY - curGazeY) * stiffness * dt) * expDamp;
        curGazeX += gazeVelX * dt;
        curGazeY += gazeVelY * dt;

        const breath = Math.sin(t * 2.15) * 1.45;
        const breathAlt = Math.cos(t * 1.65) * 1.15;
        const microMood = Math.sin(t * 0.72);
        const organicRipple = Math.sin(t * 2.9) * 0.055;

        const hoverBoost = isHovered ? 1.12 : 1;
        let lCx = 120 - p.eyeSpacing + curGazeX * 0.78;
        let lCy = p.eyeY + curGazeY * 0.62;
        let lRx = (p.lRx + breath * 0.75 + microMood * 0.9) * hoverBoost;
        let lRy = (p.lRy - breath * 0.55 + (microMood > 0.35 ? 1.8 : 0)) * hoverBoost;

        let rCx = 120 + p.eyeSpacing + curGazeX * 0.78;
        let rCy = p.eyeY + curGazeY * 0.62 - (microMood > 0.45 ? 1.6 : 0);
        let rRx = (p.rRx - breathAlt * 0.65) * hoverBoost;
        let rRy = (p.rRy + breathAlt * 0.75 - (microMood < -0.4 ? 1.5 : 0)) * hoverBoost;

        let mCx = 120 + curGazeX * 0.32;
        let mCy = p.mouthY + curGazeY * 0.28 + Math.sin(t * 1.9) * 1.1;
        let mRx = p.mouthRx + breath * 1.2 + Math.sin(t * 1.1) * 2.2 + (isHovered ? 3.5 : 0);
        let mRy = p.mouthRy + breathAlt * 0.8 + (microMood > 0.3 ? 1.4 : -0.6) + (isHovered ? 2.2 : 0);
        let mSkewX = 1.5 + Math.sin(t * 1.4) * 1.6;
        let mSkewY = 0.7 + Math.cos(t * 1.2) * 1.1;
        let targetTilt = curGazeX * 0.34 + Math.sin(t * 0.95) * 1.5;

        if (curState === "listening") {
          // Attentive lean-in + live voice energy reactivity during call mode
          const pulse = Math.sin(t * 4.4) * 1.1 + voiceEnergy * 3.8;
          lCx = 120 - p.eyeSpacing + curGazeX * 0.45;
          rCx = 120 + p.eyeSpacing + curGazeX * 0.45;
          lCy = p.eyeY + 4.5 + Math.sin(t * 2.6) * 1.2;
          rCy = p.eyeY + 4.5 + Math.cos(t * 2.6) * 1.2;
          lRx = p.lRx * 1.1 + pulse * 0.55;
          lRy = p.lRy * 1.12 - pulse * 0.25;
          rRx = p.rRx * 1.1 - pulse * 0.4;
          rRy = p.rRy * 1.12 + pulse * 0.45;
          mCx = 120 + curGazeX * 0.2;
          mCy = p.mouthY + 1.5;
          mRx = 14.5 + Math.sin(t * 5.2) * 1.8 + voiceEnergy * 6.5;
          mRy = 10.2 + Math.cos(t * 5.2) * 1.4 + voiceEnergy * 4.2;
          mSkewX = Math.sin(t * 3.1) * 1.4;
          targetTilt = curGazeX * 0.28 + Math.sin(t * 2.2) * 2.2;
        } else if (curState === "thinking" || curState === "working") {
          const speedMul = curState === "working" ? 1.45 : 1.0;
          let driftX = Math.sin(t * 2.9 * speedMul) * 10.5;
          let driftY = Math.cos(t * 2.1 * speedMul) * 4.5 - 5.5;
          let squash = Math.sin(t * 4.2 * speedMul) * 2.4;

          if (p.motionStyle === "scan") {
            driftX = ((t * 1.4) % 2 - 1) * 12;
            driftY = Math.floor((t * 0.7) % 3) * 2.5 - 4;
            squash = Math.sin(t * 3.0) * 1.4;
          } else if (p.motionStyle === "tick") {
            driftX = Math.sin(t * 4.5) * 9.5;
            driftY = -Math.abs(Math.cos(t * 4.5)) * 7;
            squash = Math.sin(t * 6.0) * 2.8;
          } else if (p.motionStyle === "analyze") {
            driftX = Math.sin(t * 3.6) * 11;
            driftY = -3 + Math.sin(t * 7.2) * 1.6;
            squash = Math.cos(t * 4.8) * 1.8;
          } else if (p.motionStyle === "tinker") {
            driftX = Math.sin(t * 3.3) * 9;
            driftY = Math.cos(t * 4.4) * 5 - 3;
            squash = Math.sin(t * 5.2) * 3.0;
            targetTilt = -4.5 + Math.sin(t * 2.8) * 3.0;
          } else if (p.motionStyle === "sketch") {
            driftX = Math.cos(t * 3.2) * 10;
            driftY = Math.sin(t * 4.6) * 5 - 3;
            squash = Math.sin(t * 4.5) * 2.6;
            targetTilt = Math.sin(t * 2.4) * 4.2;
          } else if (p.motionStyle === "dream") {
            driftX = Math.sin(t * 2.0) * 8;
            driftY = Math.sin(t * 4.0) * 3.5 - 4;
            squash = Math.sin(t * 2.5) * 1.9;
          } else {
            targetTilt = Math.sin(t * 2.5) * 3.4;
          }

          lCx = 120 - p.eyeSpacing + driftX;
          rCx = 120 + p.eyeSpacing + driftX;
          lCy = p.eyeY + driftY;
          rCy = p.eyeY + driftY;
          lRx = p.lRx - squash * 0.55;
          lRy = p.lRy + squash * 0.75;
          rRx = p.rRx + squash * 0.45;
          rRy = p.rRy - squash * 0.55;
          mCx = 120 + driftX * 0.4;
          mCy = p.mouthY;
          mRx = 14 + Math.sin(t * 3.4) * 3.2;
          mRy = 7.4 + Math.cos(t * 3.4) * 1.6;
          mSkewX = -2.1 + Math.sin(t * 3.8) * 1.8;
        } else if (curState === "speaking") {
          const bounce = Math.sin(t * 9.0) * 1.8;
          lCy = p.eyeY - 1.5 + bounce * 0.6;
          rCy = p.eyeY - 1.5 - bounce * 0.5;
          lRx = p.lRx * 1.09;
          lRy = Math.max(11, p.lRy * 0.78) + Math.sin(t * 6.5) * 1.8;
          rRx = p.rRx * 1.09;
          rRy = Math.max(11, p.rRy * 0.78) + Math.cos(t * 6.5) * 1.8;

          const speakIdx = Math.floor(nowMs / 125) % MOUTH_KEYFRAMES.length;
          const kf = MOUTH_KEYFRAMES[speakIdx];
          mCx = 120 + Math.sin(t * 4.5) * 1.5;
          mCy = p.mouthY + bounce * 0.8;
          mRx = kf.rx;
          mRy = kf.ry;
          mSkewX = kf.sx;
          mSkewY = kf.sy;
          targetTilt = Math.sin(t * 4.2) * 2.8;
        } else if (curState === "error") {
          lRx = p.lRx * 1.15;
          lRy = 11.5;
          rRx = p.rRx * 1.1;
          rRy = 14.5;
          mRx = 24;
          mRy = 6.2;
          mCy = p.mouthY + 3;
          mSkewX = -2.4;
          targetTilt = -4;
        }

        if (isBlinkL) {
          lRy = 2.4;
          lRx += 2.8;
        }
        if (isBlinkR) {
          rRy = 2.4;
          rRx += 2.6;
        }

        const targetLeft = buildOrganicBlobCoords(
          lCx,
          lCy,
          lRx,
          lRy,
          p.lSkewX,
          p.lSkewY,
          p.topCurve + organicRipple,
          p.botCurve - organicRipple * 0.5,
          p.sideCurve,
        );
        const targetRight = buildOrganicBlobCoords(
          rCx,
          rCy,
          rRx,
          rRy,
          p.rSkewX,
          p.rSkewY,
          p.topCurve - organicRipple * 0.6,
          p.botCurve + organicRipple,
          p.sideCurve,
        );
        const targetMouth = buildOrganicBlobCoords(
          mCx,
          mCy,
          mRx,
          mRy,
          mSkewX,
          mSkewY,
          0.61 + organicRipple * 0.5,
          0.54,
          0.53,
        );

        const baseAlpha = curState === "speaking" ? 0.34 : isBlinkL || isBlinkR ? 0.46 : 0.19;
        const frameAlpha = 1 - Math.pow(1 - baseAlpha, dtScale);

        lerpCoordsInPlace(curLeft, targetLeft, frameAlpha);
        lerpCoordsInPlace(curRight, targetRight, frameAlpha);
        lerpCoordsInPlace(curMouth, targetMouth, frameAlpha);

        // Spring-damped head tilt
        tiltVel = (tiltVel + (targetTilt - curTilt) * 110 * dt) * Math.exp(-15 * dt);
        curTilt += tiltVel * dt;

        if (leftEyeRef.current) leftEyeRef.current.setAttribute("d", coordsToPath(curLeft));
        if (rightEyeRef.current) rightEyeRef.current.setAttribute("d", coordsToPath(curRight));
        if (mouthRef.current) mouthRef.current.setAttribute("d", coordsToPath(curMouth));
        if (headGroupRef.current) {
          headGroupRef.current.setAttribute("transform", `rotate(${curTilt.toFixed(2)} 120 80)`);
        }

        rafId = window.requestAnimationFrame(tick);
      };

      rafId = window.requestAnimationFrame(tick);
      return () => window.cancelAnimationFrame(rafId);
    }, [phaseOffset, paused, reducedMotion, role, state, profile, isOrbit, pointerNormRef, voiceEnergyRef]);

    const fillColor =
      state === "error"
        ? "#FDA4AF"
        : state === "listening"
          ? profile.listeningFill
          : state === "speaking"
            ? profile.speakingFill
            : profile.fill;

    const lightInk = state === "error" ? "#9F1239" : profile.lightInk;

    const wrapperAnim = reducedMotion
      ? ""
      : state === "error"
        ? "animate-ian-shake"
        : state === "thinking" || state === "working" || state === "speaking"
          ? "animate-ian-float-fast"
          : "animate-ian-float";

    return (
      <div className={wrapperAnim}>
        <svg viewBox="0 0 240 160" className={sizeClass} role="img" aria-label={`${profile.name} (${state})`}>
          <g
            ref={headGroupRef}
            style={
              {
                "--face-dark": fillColor,
                "--face-light": lightInk,
              } as React.CSSProperties
            }
          >
            <path ref={leftEyeRef} className="agent-face-shape transition-colors duration-200" />
            <path ref={rightEyeRef} className="agent-face-shape transition-colors duration-200" />
            <path ref={mouthRef} className="agent-face-shape transition-colors duration-200" />
          </g>
        </svg>
      </div>
    );
  },
);

const ORBIT_COORDS: Array<{ x: number; y: number }> = [
  { x: -215, y: -162 },
  { x: 215, y: -162 },
  { x: -305, y: -55 },
  { x: 305, y: -55 },
  { x: -305, y: 58 },
  { x: 305, y: 58 },
  { x: -215, y: 165 },
  { x: 215, y: 165 },
];

const ORBIT_COORDS_CHAT: Array<{ x: number; y: number }> = [
  { x: -200, y: -125 },
  { x: 200, y: -125 },
  { x: -285, y: -42 },
  { x: 285, y: -42 },
  { x: -285, y: 46 },
  { x: 285, y: 46 },
  { x: -200, y: 128 },
  { x: 200, y: 128 },
];

export const IanFace: React.FC<IanFaceProps> = ({
  state,
  activeAgents,
  activeSubagents = [],
  activeToolLabel,
  steps = [],
  errorMessage,
  voiceLevel = 0,
  voiceEnergyRef,
  auraRef,
  callActive = false,
  paused = false,
  compactStage = false,
  chatOpen = false,
  layoutMode = "stage",
  lifeMode = "subtle",
  detachedRoles = [],
  onInspectAgent,
  onRetry,
  onInterruptVoice,
}) => {
  const [elapsedSec, setElapsedSec] = useState(0);
  const [hoveredOrbitRole, setHoveredOrbitRole] = useState<AvatarRole | null>(null);
  const [isDesktop, setIsDesktop] = useState(() =>
    typeof window !== "undefined" ? window.matchMedia("(min-width: 768px)").matches : true,
  );
  const [docHidden, setDocHidden] = useState(() =>
    typeof document !== "undefined" ? document.hidden : false,
  );
  const systemReducedMotion = useReducedMotion();
  // "off" en Ajustes equivale a reduced-motion para las caras: pose estática, sin rAF.
  const reducedMotion = systemReducedMotion || lifeMode === "off";
  const [celebrating, setCelebrating] = useState<AvatarRole[]>([]);
  const pointerNormRef = useRef<PointerNorm>({ x: 0, y: 0, activeUntil: 0 });
  const railCanvasRef = useRef<HTMLDivElement | null>(null);
  const [stageBox, setStageBox] = useState<{ w: number; h: number }>({ w: 360, h: 640 });
  const orbBtnRefs = useRef<Partial<Record<AvatarRole, HTMLButtonElement | null>>>({});

  useEffect(() => {
    if (layoutMode !== "rail") return;
    const el = railCanvasRef.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const syncSize = () => {
      const rect = el.getBoundingClientRect();
      if (rect.width > 40 && rect.height > 40) {
        setStageBox({ w: rect.width, h: rect.height });
      }
    };
    syncSize();
    const obs = new ResizeObserver(syncSize);
    obs.observe(el);
    return () => obs.disconnect();
  }, [layoutMode, isDesktop]);

  useEffect(() => {
    const mq = window.matchMedia("(min-width: 768px)");
    const update = () => setIsDesktop(mq.matches);
    update();
    mq.addEventListener("change", update);
    return () => mq.removeEventListener("change", update);
  }, []);

  useEffect(() => {
    const onVis = () => setDocHidden(document.hidden);
    document.addEventListener("visibilitychange", onVis);
    return () => document.removeEventListener("visibilitychange", onVis);
  }, []);

  // Track pointer globally on desktop with fine pointer so faces react with natural spring gaze
  useEffect(() => {
    if (reducedMotion || paused) return;
    const finePointer = window.matchMedia("(pointer: fine)").matches;
    if (!finePointer) return;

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

  useEffect(() => {
    if (state !== "thinking" && state !== "working") {
      setElapsedSec(0);
      return;
    }
    const started = Date.now();
    const id = window.setInterval(() => {
      setElapsedSec(Math.floor((Date.now() - started) / 1000));
    }, 500);
    return () => window.clearInterval(id);
  }, [state]);

  const normalizedActive = activeAgents.filter(
    (a): a is AvatarRole => a in ROLE_PROFILES && !detachedRoles.includes(a),
  );
  const centerRoles: AvatarRole[] =
    normalizedActive.length > 0 ? normalizedActive : ["orchestrator"];
  const isBusy = state === "thinking" || state === "working";
  const activity = activityByAgent(steps);
  // Si los especialistas están fuera trabajando, Ian no "piensa": coordina y espera su resultado.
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
  const orbitRoles = ALL_ROLES.filter((r) => !centerRoles.includes(r));
  const primaryRole: AvatarRole = centerRoles[centerRoles.length - 1] || "orchestrator";
  const primaryProfile = ROLE_PROFILES[primaryRole];

  const activeHalo =
    state === "error"
      ? "radial-gradient(circle, rgba(251,113,133,0.34) 0%, rgba(244,63,94,0.12) 48%, var(--halo-edge) 74%)"
      : `radial-gradient(circle, ${primaryProfile.color}47 0%, ${primaryProfile.color}1e 48%, var(--halo-edge) 74%)`;

  const scaleVoice = state === "listening" && callActive && voiceLevel > 0 ? 1 + Math.min(0.14, voiceLevel * 0.25) : 1;
  const stagePaused = paused || docHidden;
  const showDesktopOrbit = isDesktop && !compactStage;
  const orbitCoords = chatOpen ? ORBIT_COORDS_CHAT : ORBIT_COORDS;

  const centerRolesRef = useRef<AvatarRole[]>(centerRoles);
  centerRolesRef.current = centerRoles;
  const hoveredOrbitRef = useRef<AvatarRole | null>(hoveredOrbitRole);
  hoveredOrbitRef.current = hoveredOrbitRole;

  // Organic free-float animation for idle spheres inside the resizable left stage
  useEffect(() => {
    if (layoutMode !== "rail" || !isDesktop) return;
    if (reducedMotion || stagePaused) {
      ALL_ROLES.forEach((r) => {
        const node = orbBtnRefs.current[r];
        if (node) node.style.transform = "translate3d(-50%, -50%, 0)";
      });
      return;
    }

    let rafId = 0;
    const w = stageBox.w;
    const wideStage = w >= 450;
    const ampX = wideStage ? Math.min(18, Math.max(8, w * 0.032)) : Math.min(12, Math.max(4, w * 0.028));
    const ampY = Math.min(13, Math.max(5, stageBox.h * 0.022));

    const tick = (now: number) => {
      const t = now * 0.001;
      const activeList = centerRolesRef.current;
      const hovered = hoveredOrbitRef.current;
      for (let i = 0; i < ALL_ROLES.length; i++) {
        const role = ALL_ROLES[i];
        const node = orbBtnRefs.current[role];
        if (!node) continue;
        if (activeList.includes(role) || hovered === role) {
          node.style.transform = "translate3d(-50%, -50%, 0)";
          continue;
        }
        const phase = i * 1.37;
        const dx = Math.sin(t * 0.55 + phase) * ampX + Math.cos(t * 0.27 + phase * 1.4) * (ampX * 0.35);
        const dy = Math.cos(t * 0.44 + phase * 1.15) * ampY + Math.sin(t * 0.23 + phase) * (ampY * 0.35);
        node.style.transform = `translate3d(calc(-50% + ${dx.toFixed(1)}px), calc(-50% + ${dy.toFixed(1)}px), 0)`;
      }
      rafId = window.requestAnimationFrame(tick);
    };

    rafId = window.requestAnimationFrame(tick);
    return () => window.cancelAnimationFrame(rafId);
  }, [layoutMode, isDesktop, reducedMotion, stagePaused, stageBox.w, stageBox.h]);

  const statusFeedbackBlock = (
    <div aria-live="polite" className="min-h-[28px] mt-1.5 flex flex-col items-center justify-center gap-1.5 px-2 w-full">
      {state === "listening" && (
        <div className="glass-pill px-3 py-1 rounded-full text-[11px] text-amber-200 flex items-center gap-2 border-amber-400/40">
          <span aria-hidden="true" className="w-2 h-2 rounded-full bg-amber-400 animate-pulse shrink-0" />
          <span>{callActive ? "Llamada activa" : "Escuchando…"}</span>
        </div>
      )}

      {state === "speaking" && (
        <div className="glass-pill px-3 py-1 rounded-full text-[11px] text-emerald-200 flex items-center gap-2 border-emerald-400/35">
          <span aria-hidden="true" className="w-2 h-2 rounded-full bg-emerald-400 animate-pulse shrink-0" />
          <span>{primaryProfile.name}</span>
          {onInterruptVoice && (
            <button
              type="button"
              onClick={onInterruptVoice}
              className="pressable px-2 py-0.5 rounded-full bg-rose-500/20 border border-rose-400/40 text-rose-200 text-[10.5px] hover:bg-rose-500/30 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-400/75"
            >
              Cortar voz
            </button>
          )}
        </div>
      )}

      {state === "error" && (
        <div className="glass-pill px-3 py-1 rounded-2xl text-[11px] text-rose-200 flex items-center gap-2 border-rose-500/50 bg-rose-500/10 max-w-full">
          <span aria-hidden="true" className="w-2 h-2 rounded-full bg-rose-400 shrink-0" />
          <span className="truncate">{errorMessage || "Error procesando la petición."}</span>
          {onRetry && (
            <button
              type="button"
              onClick={onRetry}
              className="pressable inline-flex items-center gap-1 px-2 py-0.5 rounded-lg bg-rose-500/25 hover:bg-rose-500/35 border border-rose-400/40 text-rose-100 text-[10.5px] shrink-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-400/75"
            >
              <RotateCcw className="w-3 h-3" aria-hidden="true" />
              Reintentar
            </button>
          )}
        </div>
      )}
    </div>
  );

  if (layoutMode === "rail") {
    if (!isDesktop) {
      const mobileActivity = activity[primaryRole];
      const mobileStateLabel =
        isBusy && mobileActivity?.tool
          ? mobileActivity.label.charAt(0).toUpperCase() + mobileActivity.label.slice(1) + "…"
          : isBusy && activeToolLabel
          ? activeToolLabel
          : state === "working"
          ? "Trabajando…"
          : state === "thinking"
            ? "Pensando…"
            : state === "speaking"
            ? "Hablando"
            : state === "listening"
              ? callActive
                ? "En llamada"
                : "Escuchando"
              : state === "error"
                ? "Error"
                : primaryProfile.profession;

      return (
        <div className="relative flex flex-col select-none w-full gap-1.5 px-3 py-2 border-b border-white/8 bg-white/[0.015]">
          <div className="flex items-center justify-between gap-2.5 w-full min-h-[48px]">
            {/* Focal agent compact button (~48px height, saves ~220px for chat on mobile) */}
            <button
              type="button"
              onClick={() => onInspectAgent(primaryRole)}
              aria-label={`Ver ficha de ${primaryProfile.name} (${primaryProfile.profession})`}
              className="pressable flex items-center gap-2.5 min-w-0 text-left rounded-full pr-2 py-0.5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75"
            >
              <div className="relative shrink-0">
                <div
                  ref={auraRef}
                  aria-hidden="true"
                  className={`${
                    callActive && state === "listening" ? "" : "animate-aura-breathe"
                  } pointer-events-none absolute -inset-2 rounded-full transition-opacity duration-300`}
                  style={{
                    background: activeHalo,
                    transform: callActive && state === "listening" ? `scale(${scaleVoice})` : undefined,
                  }}
                />
                <div
                  className="relative z-10 w-11 h-11 agent-orb-surface rounded-full flex items-center justify-center"
                  style={
                    {
                      border: `2px solid ${state === "idle" ? primaryProfile.ringStyle : primaryProfile.color}`,
                      boxShadow: `0 4px 14px ${primaryProfile.color}36, inset 0 0 10px ${primaryProfile.color}1a`,
                      "--agent-color": primaryProfile.color,
                    } as React.CSSProperties
                  }
                >
                  <OrganicFaceSvg
                    role={primaryRole}
                    state={state}
                    sizeClass="w-8 h-6"
                    phaseOffset={0}
                    paused={stagePaused}
                    reducedMotion={reducedMotion}
                    pointerNormRef={pointerNormRef}
                    voiceEnergyRef={voiceEnergyRef}
                  />
                </div>
              </div>

              <div className="min-w-0 leading-tight">
                <div className="flex items-center gap-1.5">
                  <span className="text-[13px] font-semibold text-white truncate" translate="no">
                    {primaryProfile.name}
                  </span>
                  {state !== "idle" && (
                    <span
                      className="w-1.5 h-1.5 rounded-full animate-pulse shrink-0"
                      style={{ backgroundColor: state === "error" ? "#fb7185" : primaryProfile.color }}
                    />
                  )}
                </div>
                <p className="text-[11px] text-slate-400 truncate max-w-[150px] flex items-center gap-1">
                  {isBusy && mobileActivity?.tool && (
                    <ToolPropBadge activity={mobileActivity} color={primaryProfile.color} compact animate={!reducedMotion} />
                  )}
                  <span className="truncate">{mobileStateLabel}</span>
                </p>
              </div>
            </button>

            {/* Horizontal scrollable specialist dock (tap any specialist orb to inspect/switch focus) */}
            <div
              className="flex-1 min-w-0 flex items-center justify-start gap-1 overflow-x-auto no-scrollbar touch-pan-x pl-1"
              aria-label="Especialistas de la flota"
            >
              {orbitRoles.map((role, idx) => {
                const prof = ROLE_PROFILES[role];
                const isActive = centerRoles.includes(role);
                return (
                  <button
                    key={role}
                    type="button"
                    onClick={() => onInspectAgent(role)}
                    aria-label={`${prof.name} — ${prof.profession}`}
                    title={`${prof.name} · ${prof.profession}`}
                    className="pressable shrink-0 min-w-[40px] min-h-[40px] flex items-center justify-center rounded-full focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75"
                  >
                    <span
                      className="w-8 h-8 rounded-full flex items-center justify-center agent-orb-surface"
                      style={
                        {
                          border: `1.5px solid ${isActive ? prof.color : prof.ringStyle}`,
                          boxShadow: `0 2px 8px ${prof.color}24, inset 0 0 6px ${prof.color}14`,
                          "--agent-color": prof.color,
                        } as React.CSSProperties
                      }
                    >
                      <OrganicFaceSvg
                        role={role}
                        state={isActive ? state : "idle"}
                        sizeClass="w-5.5 h-4"
                        phaseOffset={idx * 0.9}
                        paused={stagePaused}
                        reducedMotion={reducedMotion}
                        isOrbit
                      />
                    </span>
                  </button>
                );
              })}
            </div>
          </div>

          {(state === "speaking" || state === "error" || (callActive && state === "listening")) && statusFeedbackBlock}
        </div>
      );
    }

    // Desktop resizable free-floating spherical stage (NO rectangles, pure smooth glide to spotlight)
    const w = stageBox.w;
    const h = stageBox.h;
    const wideStage = w >= 450 && h >= 430;
    const spotX = w * 0.5;
    const spotY = wideStage ? h * 0.43 : Math.max(106, Math.min(h * 0.24, 156));
    const isMultiCenter = centerRoles.length > 1;
    const spotOrbPx = wideStage ? (isMultiCenter ? 104 : 156) : isMultiCenter ? 92 : 132;
    const floatOrbPx = wideStage ? 64 : 54;

    const getRoleCoords = (role: AvatarRole): { x: number; y: number; isCenter: boolean; cIdx: number } => {
      const cIdx = centerRoles.indexOf(role);
      if (cIdx !== -1) {
        if (centerRoles.length === 1) {
          return { x: spotX, y: spotY, isCenter: true, cIdx };
        }
        const spread = Math.min((w - 80) / Math.max(1, centerRoles.length), spotOrbPx + 18);
        const offset = (cIdx - (centerRoles.length - 1) / 2) * spread;
        return { x: spotX + offset, y: spotY, isCenter: true, cIdx };
      }

      const oIdx = orbitRoles.indexOf(role);
      const count = Math.max(1, orbitRoles.length);
      if (wideStage) {
        // Free organic halo orbiting the focal spotlight when the stage is widened
        const angle = -Math.PI * 0.85 + (oIdx / count) * Math.PI * 2;
        const rx = Math.max(135, Math.min(w * 0.37, w * 0.5 - 56));
        const ry = Math.max(130, Math.min(h * 0.35, h * 0.5 - 64));
        const rawX = spotX + Math.cos(angle) * rx;
        const rawY = spotY + Math.sin(angle) * ry;
        return {
          x: Math.max(52, Math.min(w - 52, rawX)),
          y: Math.max(48, Math.min(h - 54, rawY)),
          isCenter: false,
          cIdx: -1,
        };
      }

      // Organic staggered open field below the spotlight + status dock when rail is narrower
      const padX = Math.max(44, Math.min(62, w * 0.19));
      const innerW = Math.max(60, w - padX * 2);
      const rows = Math.ceil(count / 2);
      const topSafe = Math.min(h - 140, spotY + spotOrbPx * 0.5 + 106);
      const bottomSafe = Math.max(topSafe + 48, h - 46);
      const row = Math.floor(oIdx / 2);
      const col = oIdx % 2;
      const xFactors = row === 1 ? [0.14, 0.86] : row === 2 ? [0.24, 0.76] : [0.2, 0.8];
      const baseX = padX + innerW * xFactors[col];
      const rowT = rows > 1 ? row / (rows - 1) : 0.5;
      const baseY = topSafe + rowT * (bottomSafe - topSafe) + (col === 1 ? 10 : -8);
      return {
        x: Math.max(40, Math.min(w - 40, baseX)),
        y: Math.max(topSafe - 8, Math.min(h - 40, baseY)),
        isCenter: false,
        cIdx: -1,
      };
    };

    const statusTopPx = spotY + spotOrbPx * 0.5 + 42;

    // Haz de delegación: Ian (ya fuera del foco) sostiene un hilo hacia cada especialista activo.
    const ianCoords = getRoleCoords("orchestrator");
    const beamTargets = isBusy && !centerRoles.includes("orchestrator") ? centerRoles : [];

    return (
      <div ref={railCanvasRef} className="relative select-none w-full h-full min-h-[420px] overflow-hidden">
        {/* Ambient spotlight halo synced with active focal speaker */}
        <div
          ref={auraRef}
          className={`${
            callActive && state === "listening" ? "" : "animate-aura-breathe"
          } pointer-events-none absolute -translate-x-1/2 -translate-y-1/2 rounded-full transition-[left,top,width,height,opacity] duration-500`}
          style={{
            left: `${spotX}px`,
            top: `${spotY}px`,
            width: `${spotOrbPx * 1.9}px`,
            height: `${spotOrbPx * 1.9}px`,
            background: activeHalo,
            transform:
              callActive && state === "listening"
                ? `translate(-50%, -50%) scale(${scaleVoice})`
                : undefined,
          }}
        />

        {beamTargets.length > 0 && (
          <svg
            aria-hidden="true"
            className="pointer-events-none absolute inset-0 z-[5]"
            width={w}
            height={h}
            viewBox={`0 0 ${w} ${h}`}
          >
            {beamTargets.map((role) => {
              const prof = ROLE_PROFILES[role];
              const t = getRoleCoords(role);
              // De borde a borde: el hilo no cruza ninguna cara.
              const dx = t.x - ianCoords.x;
              const dy = t.y - ianCoords.y;
              const dist = Math.max(1, Math.hypot(dx, dy));
              const ux = dx / dist;
              const uy = dy / dist;
              const sx = ianCoords.x + ux * (floatOrbPx / 2 + 4);
              const sy = ianCoords.y + uy * (floatOrbPx / 2 + 4);
              const ex = t.x - ux * (spotOrbPx / 2 + 12);
              const ey = t.y - uy * (spotOrbPx / 2 + 12);
              const mx = (sx + ex) / 2 - uy * 30;
              const my = (sy + ey) / 2 + ux * 30;
              const d = `M ${sx.toFixed(1)} ${sy.toFixed(1)} Q ${mx.toFixed(1)} ${my.toFixed(1)} ${ex.toFixed(1)} ${ey.toFixed(1)}`;
              return (
                <g key={role}>
                  <path d={d} fill="none" stroke={prof.color} strokeOpacity={0.5} strokeWidth={1.6} className={reducedMotion ? "" : "agent-beam-dash"} strokeDasharray="5 7" />
                  {!reducedMotion && (
                    <circle r={3.4} fill={prof.color}>
                      <animateMotion dur="1.6s" repeatCount="indefinite" path={d} />
                    </circle>
                  )}
                </g>
              );
            })}
          </svg>
        )}

        {/* Continuous floating spheres: active rises & expands to center, idle wanders freely */}
        {ALL_ROLES.map((role, idx) => {
          const prof = ROLE_PROFILES[role];
          const { x, y, isCenter } = getRoleCoords(role);
          const orbPx = isCenter ? spotOrbPx : floatOrbPx;
          const isHov = hoveredOrbitRole === role;
          const isDetached = detachedRoles.includes(role);
          const isCheering = celebrating.includes(role);
          const roleActivity = isCenter && isBusy ? activity[role] : undefined;
          // Mientras alguien trabaja, el resto del equipo le mira (atención compartida).
          let lookAt: { x: number; y: number } | null = null;
          if (!isCenter && isBusy && !isDetached) {
            const dx = spotX - x;
            const dy = spotY - y;
            const m = Math.max(Math.abs(dx), Math.abs(dy), 1);
            lookAt = { x: dx / m, y: dy / m };
          }
          const borderColor = isCenter
            ? state === "error"
              ? "rgba(251, 113, 133, 0.78)"
              : state === "speaking" || state === "thinking" || state === "working" || state === "listening"
                ? prof.color
                : prof.ringStyle
            : isHov
              ? prof.color
              : prof.ringStyle;

          return (
            <button
              key={role}
              ref={(el) => {
                orbBtnRefs.current[role] = el;
              }}
              data-agent-orb={role}
              type="button"
              onClick={() => onInspectAgent(role)}
              onPointerEnter={() => setHoveredOrbitRole(role)}
              onPointerLeave={() => setHoveredOrbitRole((cur) => (cur === role ? null : cur))}
              aria-label={`Inspeccionar a ${prof.name} — ${prof.profession}${isDetached ? " (trabajando en el chat)" : ""}`}
              title={
                isDetached
                  ? `${prof.name} ha salido a trabajar en el chat (pulsa para ver su ficha)`
                  : `${prof.name} — ${prof.profession} (pulsa para abrir ficha)`
              }
              style={{
                left: `${x}px`,
                top: `${y}px`,
                transform: "translate3d(-50%, -50%, 0)",
                zIndex: isCenter ? 20 : isHov ? 18 : 10,
                opacity: isDetached ? 0.38 : 1,
                transition:
                  "left 560ms cubic-bezier(0.22, 1, 0.36, 1), top 560ms cubic-bezier(0.22, 1, 0.36, 1)",
              }}
              className="group absolute flex flex-col items-center gap-1.5 rounded-full cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75"
            >
              <div
                className={`orb-hover-scale agent-orb-surface rounded-full flex items-center justify-center relative transition-[width,height,box-shadow,border-color] duration-450 ease-out ${
                  isCheering ? "agent-cheer" : ""
                }`}
                style={
                  {
                    width: `${orbPx}px`,
                    height: `${orbPx}px`,
                    border: `${isCenter ? 2 : 1.5}px ${isDetached ? "dashed" : "solid"} ${borderColor}`,
                    boxShadow: isCenter
                      ? state === "listening" && callActive
                        ? `0 8px ${32 + voiceLevel * 36}px ${prof.color}55, inset 0 0 26px ${prof.color}25`
                        : `0 12px 36px ${prof.color}3c, inset 0 0 24px ${prof.color}1e`
                      : isHov
                        ? `0 6px 22px ${prof.color}46, inset 0 0 18px ${prof.color}26`
                        : `0 4px 16px ${prof.color}28, inset 0 0 14px ${prof.color}18`,
                    "--agent-color": prof.color,
                  } as React.CSSProperties
                }
              >
                {isCenter && (
                  <span
                    aria-hidden="true"
                    className="pointer-events-none absolute -inset-2.5 rounded-full border transition-opacity duration-300"
                    style={{
                      borderColor: `${prof.color}3a`,
                      opacity: state === "idle" ? 0.45 : 0.92,
                    }}
                  />
                )}
                {roleActivity && (
                  <span
                    key={`${roleActivity.tool || "think"}`}
                    className="pointer-events-none absolute left-1/2 -translate-x-1/2 -top-5 z-30"
                    aria-hidden="true"
                  >
                    <ToolPropBadge activity={roleActivity} color={prof.color} animate={!reducedMotion} compact={orbPx < 110} />
                  </span>
                )}
                {isCheering && (
                  <span
                    aria-hidden="true"
                    className="agent-cheer-badge pointer-events-none absolute -top-1 -right-1 z-30 w-5 h-5 rounded-full flex items-center justify-center bg-emerald-500 text-white shadow-lg"
                  >
                    <Check className="w-3 h-3" />
                  </span>
                )}
                {/* Animated subagent satellite mini-spheres ("pelotitas") orbiting parent */}
                {activeSubagents
                  .filter((sub) => sub.parent_agent === role)
                  .slice(0, 4)
                  .map((sub, sIdx, arr) => {
                    const deg = Math.round((360 / arr.length) * sIdx);
                    const orbitInset = isCenter ? -16 : -11;
                    return (
                      <span
                        key={sub.job_id}
                        aria-label={`Subagente activo: ${sub.role_name}`}
                        title={`Subagente temporal: ${sub.role_name}`}
                        style={{
                          inset: `${orbitInset}px`,
                          transform: `rotate(${deg}deg)`,
                        }}
                        className="pointer-events-none absolute rounded-full"
                      >
                        <span
                          className={`block w-full h-full rounded-full border border-dashed ${
                            reducedMotion ? "" : "animate-subagent-orbit"
                          }`}
                          style={{ borderColor: `${prof.color}55` }}
                        >
                          <span
                            className={`absolute -top-3 left-1/2 -translate-x-1/2 w-6 h-6 rounded-full flex items-center justify-center shadow-lg ${
                              reducedMotion ? "" : "animate-subagent-counter"
                            }`}
                            style={{
                              background: "var(--orb-bg)",
                              border: `1.5px solid ${prof.color}`,
                              boxShadow: `0 0 12px ${prof.color}66`,
                            }}
                          >
                            <span className="flex items-center gap-0.5" aria-hidden="true">
                              <span
                                className="w-1 h-1.5 rounded-full animate-pulse"
                                style={{ backgroundColor: prof.color }}
                              />
                              <span
                                className="w-1 h-1.5 rounded-full animate-pulse"
                                style={{ backgroundColor: prof.color }}
                              />
                            </span>
                          </span>
                        </span>
                      </span>
                    );
                  })}
                <OrganicFaceSvg
                  role={role}
                  state={isCenter ? state : "idle"}
                  sizeClass="w-[82%] h-[58%]"
                  phaseOffset={idx * 0.85}
                  paused={stagePaused || isDetached}
                  reducedMotion={reducedMotion}
                  isOrbit={!isCenter}
                  hovered={isHov}
                  pointerNormRef={pointerNormRef}
                  voiceEnergyRef={isCenter ? voiceEnergyRef : undefined}
                  lookAt={lookAt}
                />
              </div>

              {isCenter ? (
                <div className="px-3 py-1 rounded-full glass-pill flex items-center gap-2 whitespace-nowrap">
                  <AgentTitle name={prof.name} profession={prof.profession} color={prof.color} compact />
                  {state === "speaking" && (
                    <span className="inline-flex items-end gap-0.5 h-3" aria-hidden="true">
                      <span className="w-0.5 rounded-full animate-voice-bar-1" style={{ backgroundColor: prof.color }} />
                      <span className="w-0.5 rounded-full animate-voice-bar-2" style={{ backgroundColor: prof.color }} />
                      <span className="w-0.5 rounded-full animate-voice-bar-3" style={{ backgroundColor: prof.color }} />
                    </span>
                  )}
                </div>
              ) : (
                <div className="flex flex-col items-center leading-tight pointer-events-none">
                  <span
                    translate="no"
                    className="text-[11px] font-medium text-slate-300 group-hover:text-white transition-colors"
                  >
                    {prof.name}
                  </span>
                  {isHov && (
                    <span className="text-[9.5px] whitespace-nowrap" style={{ color: prof.color }}>
                      {prof.profession}
                    </span>
                  )}
                </div>
              )}
            </button>
          );
        })}

        {/* Live state feedback positioned calmly under the central spotlight */}
        <div
          className="pointer-events-none absolute left-1/2 -translate-x-1/2 w-[92%] max-w-[340px] z-30 flex justify-center [&_*]:pointer-events-auto"
          style={{ top: `${statusTopPx}px` }}
        >
          {statusFeedbackBlock}
        </div>
      </div>
    );
  }

  return (
    <div className="relative flex flex-col items-center justify-center select-none w-full max-w-5xl">
      {/* Main stage: Center active orb(s) + Orbital mini-agents */}
      <div
        className={`relative flex items-center justify-center w-full ${
          compactStage
            ? "min-h-[210px] sm:min-h-[245px]"
            : chatOpen
              ? "min-h-[235px] sm:min-h-[270px]"
              : "min-h-[260px] sm:min-h-[340px]"
        }`}
      >
        {/* Subtle theatrical arc framing the perimeter seats */}
        {showDesktopOrbit && (
          <div
            aria-hidden="true"
            className={`pointer-events-none absolute rounded-full border border-dashed transition-colors duration-300 ${
              chatOpen ? "w-[440px] h-[360px]" : "w-[540px] h-[540px]"
            }`}
            style={{
              borderColor:
                state === "idle" ? "var(--stage-arc)" : `${primaryProfile.color}30`,
            }}
          />
        )}

        {/* Ambient breathing spotlight behind active center */}
        <div
          ref={auraRef}
          className={`${
            callActive && state === "listening" ? "" : "animate-aura-breathe"
          } pointer-events-none absolute ${
            compactStage || chatOpen
              ? "w-[260px] h-[260px] sm:w-[320px] sm:h-[320px]"
              : "w-[340px] h-[340px] sm:w-[480px] sm:h-[480px]"
          } rounded-full transition-opacity duration-300`}
          style={{
            background: activeHalo,
            transform: callActive && state === "listening" ? `scale(${scaleVoice})` : undefined,
          }}
        />

        {/* Orbital mini-avatars kept mounted on desktop even when chat is open */}
        {showDesktopOrbit && (
          <div className="pointer-events-none absolute inset-0">
            {orbitRoles.map((role, idx) => {
              const prof = ROLE_PROFILES[role];
              const pos = orbitCoords[idx % orbitCoords.length];
              // Look gently inward toward the center speaker when idle
              const towardCenter = {
                x: -Math.sign(pos.x),
                y: -Math.sign(pos.y) * 0.5,
              };
              const isHov = hoveredOrbitRole === role;

              return (
                <button
                  key={role}
                  type="button"
                  onClick={() => onInspectAgent(role)}
                  onPointerEnter={() => setHoveredOrbitRole(role)}
                  onPointerLeave={() => setHoveredOrbitRole((cur) => (cur === role ? null : cur))}
                  style={{
                    left: `calc(50% + ${pos.x}px)`,
                    top: `calc(50% + ${pos.y}px)`,
                    transform: "translate(-50%, -50%)",
                  }}
                  aria-label={`Inspeccionar a ${prof.name} — ${prof.profession}`}
                  title={`Inspeccionar a ${prof.name} — ${prof.profession}`}
                  className="pointer-events-auto group absolute flex flex-col items-center gap-1 rounded-2xl p-1 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75"
                >
                  <div
                    className={`animate-orbit-bob orb-hover-scale orb-hover-scale-sm agent-orb-surface ${
                      chatOpen ? "w-[62px] h-[62px]" : "w-[78px] h-[78px]"
                    } rounded-full flex items-center justify-center`}
                    style={
                      {
                        animationDelay: `${idx * 0.45}s`,
                        border: `1.5px solid ${isHov ? prof.color : prof.ringStyle}`,
                        boxShadow: isHov
                          ? `0 6px 26px ${prof.color}44, inset 0 0 22px ${prof.color}28`
                          : `0 4px 20px ${prof.color}28, inset 0 0 18px ${prof.color}18`,
                        "--agent-color": prof.color,
                      } as React.CSSProperties
                    }
                  >
                    <OrganicFaceSvg
                      role={role}
                      state="idle"
                      sizeClass={chatOpen ? "w-12 h-8" : "w-16 h-11"}
                      phaseOffset={idx * 1.1}
                      paused={stagePaused}
                      reducedMotion={reducedMotion}
                      isOrbit
                      homeBias={towardCenter}
                      hovered={isHov}
                      pointerNormRef={pointerNormRef}
                    />
                  </div>
                  <div className="opacity-80 group-hover:opacity-100 transition-opacity duration-150 whitespace-nowrap">
                    <AgentTitle name={prof.name} profession={prof.profession} color={prof.color} compact />
                  </div>
                </button>
              );
            })}
          </div>
        )}

        {/* Center active agent(s) — single OR multiple simultaneously in large */}
        <div className="relative z-10 flex flex-wrap items-center justify-center gap-6 sm:gap-10">
          {centerRoles.map((role, idx) => {
            const prof = ROLE_PROFILES[role];
            const isMulti = centerRoles.length > 1;
            const ringDim = isMulti
              ? chatOpen || compactStage
                ? "w-36 h-36 sm:w-44 sm:h-44"
                : "w-44 h-44 sm:w-52 sm:h-52"
              : chatOpen || compactStage
                ? "w-44 h-44 sm:w-52 sm:h-52"
                : "w-56 h-56 sm:w-68 sm:h-68";
            const svgDim = isMulti
              ? chatOpen || compactStage
                ? "w-32 h-22 sm:w-40 sm:h-28"
                : "w-40 h-28 sm:w-48 sm:h-32"
              : chatOpen || compactStage
                ? "w-40 h-28 sm:w-48 sm:h-32"
                : "w-52 h-36 sm:w-64 sm:h-44";
            const ringBorder =
              state === "error"
                ? "rgba(251, 113, 133, 0.72)"
                : state === "speaking" || state === "thinking" || state === "working" || state === "listening"
                  ? prof.color
                  : prof.ringStyle;

            return (
              <button
                key={role}
                type="button"
                onClick={() => onInspectAgent(role)}
                style={{ animationDelay: `${idx * 55}ms` }}
                aria-label={`Ver ficha técnica, tokens y modelo de ${prof.name}`}
                title={`Ver ficha técnica, tokens y modelo de ${prof.name}`}
                className="animate-specialist-enter group flex flex-col items-center gap-3 rounded-3xl p-1.5 cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75"
              >
                <div
                  className={`${ringDim} orb-hover-scale orb-hover-scale-lg agent-orb-surface rounded-full flex items-center justify-center relative`}
                  style={
                    {
                      border: `2px solid ${ringBorder}`,
                      boxShadow:
                        state === "listening" && callActive
                          ? `0 8px ${34 + voiceLevel * 40}px ${prof.color}55, inset 0 0 30px ${prof.color}25`
                          : `0 12px 38px ${prof.color}38, inset 0 0 28px ${prof.color}1a`,
                      "--agent-color": prof.color,
                    } as React.CSSProperties
                  }
                >
                  {/* Concentric outer halo ring */}
                  <span
                    aria-hidden="true"
                    className="pointer-events-none absolute -inset-2.5 rounded-full border transition-opacity duration-300"
                    style={{
                      borderColor: `${prof.color}3a`,
                      opacity: state === "idle" ? 0.45 : 0.92,
                    }}
                  />
                  <OrganicFaceSvg
                    role={role}
                    state={state}
                    sizeClass={svgDim}
                    phaseOffset={idx * 0.7}
                    paused={stagePaused}
                    reducedMotion={reducedMotion}
                    pointerNormRef={pointerNormRef}
                    voiceEnergyRef={voiceEnergyRef}
                  />
                </div>

                <div className="px-3.5 py-1 rounded-full glass-pill flex items-center gap-2">
                  <AgentTitle name={prof.name} profession={prof.profession} color={prof.color} />
                  {state === "speaking" && (
                    <span className="inline-flex items-end gap-0.5 h-3" aria-hidden="true">
                      <span className="w-0.5 rounded-full animate-voice-bar-1" style={{ backgroundColor: prof.color }} />
                      <span className="w-0.5 rounded-full animate-voice-bar-2" style={{ backgroundColor: prof.color }} />
                      <span className="w-0.5 rounded-full animate-voice-bar-3" style={{ backgroundColor: prof.color }} />
                    </span>
                  )}
                </div>
              </button>
            );
          })}
        </div>
      </div>

      {/* Compact mini-face strip of orbiting specialists (mobile or split artifact mode only) */}
      <div className={`${compactStage ? "flex" : "flex md:hidden"} flex-wrap items-center justify-center gap-2 mt-2 px-3`}>
        {orbitRoles.map((role, idx) => {
          const prof = ROLE_PROFILES[role];
          return (
            <button
              key={role}
              type="button"
              onClick={() => onInspectAgent(role)}
              className="pressable glass-pill pl-1.5 pr-3 py-1 rounded-full flex items-center gap-1.5 text-[11px] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75"
              style={{ borderColor: `${prof.color}45` }}
            >
              <span
                className="w-7 h-7 rounded-full flex items-center justify-center shrink-0 agent-orb-surface"
                style={
                  {
                    border: `1px solid ${prof.ringStyle}`,
                    "--agent-color": prof.color,
                  } as React.CSSProperties
                }
              >
                <OrganicFaceSvg
                  role={role}
                  state="idle"
                  sizeClass="w-5 h-3.5"
                  phaseOffset={idx * 0.9}
                  paused={stagePaused}
                  reducedMotion={reducedMotion}
                  isOrbit
                />
              </span>
              <AgentTitle name={prof.name} profession={prof.profession} color={prof.color} compact />
            </button>
          );
        })}
      </div>

      {/* Live state feedback / progress steps / persistent error */}
      {statusFeedbackBlock}
    </div>
  );
};
