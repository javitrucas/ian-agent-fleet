import React, { useEffect, useRef, useState } from "react";
import { RotateCcw } from "lucide-react";
import type { AgentId, AvatarState } from "../types";
import { AgentTitle } from "./AgentTitle";

export interface ProcessStep {
  id: string;
  label: string;
  agent?: string;
  status: "active" | "done" | "error";
}

interface IanFaceProps {
  state: AvatarState;
  activeAgents: string[];
  activeToolLabel?: string | null;
  steps?: ProcessStep[];
  errorMessage?: string | null;
  voiceLevel?: number;
  callActive?: boolean;
  onInspectAgent: (agentId: string) => void;
  onRetry?: () => void;
  onInterruptVoice?: () => void;
}

type AvatarRole = Exclude<AgentId, "stt">;

interface RoleProfile {
  id: AvatarRole;
  name: string;
  profession: string;
  color: string;
  fill: string;
  listeningFill: string;
  speakingFill: string;
  ringStyle: string;
  haloGradient: string;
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
    color: "#38BDF8",
    fill: "#F1F5F9",
    listeningFill: "#A5F3FC",
    speakingFill: "#E0F2FE",
    ringStyle: "rgba(56, 189, 248, 0.45)",
    haloGradient: "radial-gradient(circle, rgba(56,189,248,0.28) 0%, rgba(99,102,241,0.12) 48%, rgba(6,8,13,0) 74%)",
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
    listeningFill: "#EFF6FF",
    speakingFill: "#F0F9FF",
    ringStyle: "rgba(96, 165, 250, 0.50)",
    haloGradient: "radial-gradient(circle, rgba(96,165,250,0.30) 0%, rgba(59,130,246,0.12) 48%, rgba(6,8,13,0) 74%)",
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
    listeningFill: "#FEF3C7",
    speakingFill: "#FFFBEB",
    ringStyle: "rgba(251, 191, 36, 0.50)",
    haloGradient: "radial-gradient(circle, rgba(251,191,36,0.28) 0%, rgba(245,158,11,0.11) 48%, rgba(6,8,13,0) 74%)",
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
    listeningFill: "#D1FAE5",
    speakingFill: "#ECFDF5",
    ringStyle: "rgba(52, 211, 153, 0.50)",
    haloGradient: "radial-gradient(circle, rgba(52,211,153,0.28) 0%, rgba(16,185,129,0.11) 48%, rgba(6,8,13,0) 74%)",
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
    listeningFill: "#EDE9FE",
    speakingFill: "#F5F3FF",
    ringStyle: "rgba(167, 139, 250, 0.50)",
    haloGradient: "radial-gradient(circle, rgba(167,139,250,0.30) 0%, rgba(139,92,246,0.12) 48%, rgba(6,8,13,0) 74%)",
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
    profession: "Grafista",
    color: "#FB7185",
    fill: "#FECDD3",
    listeningFill: "#FFE4E6",
    speakingFill: "#FFF1F2",
    ringStyle: "rgba(251, 113, 133, 0.52)",
    haloGradient: "radial-gradient(circle, rgba(251,113,133,0.30) 0%, rgba(244,63,94,0.12) 48%, rgba(6,8,13,0) 74%)",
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
    listeningFill: "#FCE7F3",
    speakingFill: "#FDF2F8",
    ringStyle: "rgba(244, 114, 182, 0.50)",
    haloGradient: "radial-gradient(circle, rgba(244,114,182,0.28) 0%, rgba(236,72,153,0.11) 48%, rgba(6,8,13,0) 74%)",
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
};

const ALL_ROLES: AvatarRole[] = [
  "orchestrator",
  "calendar",
  "librarian",
  "finance",
  "engineer",
  "graphics",
  "memory",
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
    `M ${c[0].toFixed(2)} ${c[1].toFixed(2)} ` +
    `C ${c[2].toFixed(2)} ${c[3].toFixed(2)}, ${c[4].toFixed(2)} ${c[5].toFixed(2)}, ${c[6].toFixed(2)} ${c[7].toFixed(2)} ` +
    `C ${c[8].toFixed(2)} ${c[9].toFixed(2)}, ${c[10].toFixed(2)} ${c[11].toFixed(2)}, ${c[12].toFixed(2)} ${c[13].toFixed(2)} ` +
    `C ${c[14].toFixed(2)} ${c[15].toFixed(2)}, ${c[16].toFixed(2)} ${c[17].toFixed(2)}, ${c[18].toFixed(2)} ${c[19].toFixed(2)} ` +
    `C ${c[20].toFixed(2)} ${c[21].toFixed(2)}, ${c[22].toFixed(2)} ${c[23].toFixed(2)}, ${c[24].toFixed(2)} ${c[25].toFixed(2)} Z`
  );
}

function lerpCoords(cur: number[], target: number[], alpha: number): number[] {
  return cur.map((v, idx) => v + (target[idx] - v) * alpha);
}

interface OrganicFaceSvgProps {
  role: AvatarRole;
  state: AvatarState;
  sizeClass: string;
  phaseOffset?: number;
}

const OrganicFaceSvg: React.FC<OrganicFaceSvgProps> = ({
  role,
  state,
  sizeClass,
  phaseOffset = 0,
}) => {
  const profile = ROLE_PROFILES[role];
  const leftEyeRef = useRef<SVGPathElement>(null);
  const rightEyeRef = useRef<SVGPathElement>(null);
  const mouthRef = useRef<SVGPathElement>(null);
  const headGroupRef = useRef<SVGGElement>(null);

  const [blinkLeft, setBlinkLeft] = useState(false);
  const [blinkRight, setBlinkRight] = useState(false);
  const [speakFrame, setSpeakFrame] = useState(0);

  const stateRef = useRef(state);
  stateRef.current = state;
  const profileRef = useRef(profile);
  profileRef.current = profile;
  const blinkRef = useRef({ left: false, right: false });
  blinkRef.current = { left: blinkLeft, right: blinkRight };
  const speakFrameRef = useRef(0);
  speakFrameRef.current = speakFrame;

  useEffect(() => {
    let cancelled = false;
    let timerId: number;

    const singleBlink = (done?: () => void) => {
      if (cancelled || stateRef.current === "error") {
        done?.();
        return;
      }
      setBlinkLeft(true);
      window.setTimeout(() => !cancelled && setBlinkRight(true), 36);
      window.setTimeout(() => !cancelled && setBlinkLeft(false), 148);
      window.setTimeout(() => {
        if (!cancelled) {
          setBlinkRight(false);
          done?.();
        }
      }, 190);
    };

    const scheduleBlink = () => {
      const delay = 2400 + Math.random() * 2400;
      timerId = window.setTimeout(() => {
        if (cancelled) return;
        const doDouble = Math.random() < 0.28;
        singleBlink(() => {
          if (doDouble && !cancelled) {
            window.setTimeout(() => singleBlink(), 140);
          }
        });
        scheduleBlink();
      }, delay);
    };

    scheduleBlink();
    return () => {
      cancelled = true;
      window.clearTimeout(timerId);
    };
  }, []);

  useEffect(() => {
    if (state !== "speaking") {
      setSpeakFrame(0);
      return;
    }
    const id = window.setInterval(() => {
      setSpeakFrame((prev) => (prev + 1) % 6);
    }, 125);
    return () => window.clearInterval(id);
  }, [state]);

  useEffect(() => {
    let rafId = 0;
    const p0 = profileRef.current;
    let curLeft = buildOrganicBlobCoords(120 - p0.eyeSpacing, p0.eyeY, p0.lRx, p0.lRy, p0.lSkewX, p0.lSkewY);
    let curRight = buildOrganicBlobCoords(120 + p0.eyeSpacing, p0.eyeY, p0.rRx, p0.rRy, p0.rSkewX, p0.rSkewY);
    let curMouth = buildOrganicBlobCoords(120, p0.mouthY, p0.mouthRx, p0.mouthRy, 1.2, 0.5);

    let gazeTargetX = 0;
    let gazeTargetY = 0;
    let curGazeX = 0;
    let curGazeY = 0;
    let nextGazeSwitchMs = performance.now() + 900 + phaseOffset * 400;
    let curTilt = 0;

    const tick = (nowMs: number) => {
      const t = nowMs * 0.001 + phaseOffset;
      const p = profileRef.current;
      const curState = stateRef.current;
      const { left: isBlinkL, right: isBlinkR } = blinkRef.current;

      if (nowMs >= nextGazeSwitchMs) {
        const rangeX = curState === "idle" ? 11.5 : 5.5;
        const rangeY = curState === "idle" ? 6.5 : 3.2;
        gazeTargetX = (Math.random() * 2 - 1) * rangeX;
        gazeTargetY = (Math.random() * 2 - 1) * rangeY;
        nextGazeSwitchMs = nowMs + (1400 + Math.random() * 2100);
      }

      curGazeX += (gazeTargetX - curGazeX) * 0.085;
      curGazeY += (gazeTargetY - curGazeY) * 0.085;

      const breath = Math.sin(t * 2.15) * 1.45;
      const breathAlt = Math.cos(t * 1.65) * 1.15;
      const microMood = Math.sin(t * 0.72);
      const organicRipple = Math.sin(t * 2.9) * 0.055;

      let lCx = 120 - p.eyeSpacing + curGazeX * 0.75;
      let lCy = p.eyeY + curGazeY * 0.6;
      let lRx = p.lRx + breath * 0.75 + microMood * 0.9;
      let lRy = p.lRy - breath * 0.55 + (microMood > 0.35 ? 1.8 : 0);

      let rCx = 120 + p.eyeSpacing + curGazeX * 0.75;
      let rCy = p.eyeY + curGazeY * 0.6 - (microMood > 0.45 ? 1.6 : 0);
      let rRx = p.rRx - breathAlt * 0.65;
      let rRy = p.rRy + breathAlt * 0.75 - (microMood < -0.4 ? 1.5 : 0);

      let mCx = 120 + curGazeX * 0.3;
      let mCy = p.mouthY + curGazeY * 0.28 + Math.sin(t * 1.9) * 1.1;
      let mRx = p.mouthRx + breath * 1.2 + Math.sin(t * 1.1) * 2.2;
      let mRy = p.mouthRy + breathAlt * 0.8 + (microMood > 0.3 ? 1.4 : -0.6);
      let mSkewX = 1.5 + Math.sin(t * 1.4) * 1.6;
      let mSkewY = 0.7 + Math.cos(t * 1.2) * 1.1;
      let targetTilt = curGazeX * 0.28 + Math.sin(t * 0.95) * 1.6;

      if (curState === "listening") {
        const pulse = Math.sin(t * 4.4) * 1.2;
        lCx = 120 - p.eyeSpacing + curGazeX * 0.25;
        rCx = 120 + p.eyeSpacing + curGazeX * 0.25;
        lCy = p.eyeY + 5 + Math.sin(t * 2.6) * 1.5;
        rCy = p.eyeY + 5 + Math.cos(t * 2.6) * 1.5;
        lRx = p.lRx * 1.12 + pulse * 0.7;
        lRy = p.lRy * 1.12 - pulse * 0.4;
        rRx = p.rRx * 1.12 - pulse * 0.5;
        rRy = p.rRy * 1.12 + pulse * 0.6;
        mCx = 120;
        mCy = p.mouthY + 1.5;
        mRx = 13.5 + Math.sin(t * 5.2) * 1.9;
        mRy = 10.5 + Math.cos(t * 5.2) * 1.5;
        mSkewX = Math.sin(t * 3.1) * 1.4;
        targetTilt = Math.sin(t * 2.2) * 2.4;
      } else if (curState === "thinking") {
        let driftX = Math.sin(t * 2.9) * 10.5;
        let driftY = Math.cos(t * 2.1) * 4.5 - 5.5;
        let squash = Math.sin(t * 4.2) * 2.4;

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

        const mouthKeyframes = [
          { rx: 25, ry: 15.5, sx: 2.2, sy: 1.0 },
          { rx: 15, ry: 18.0, sx: -1.6, sy: -0.9 },
          { rx: 29, ry: 10.5, sx: 2.4, sy: 0.6 },
          { rx: 19, ry: 16.5, sx: -1.3, sy: 1.2 },
          { rx: 27, ry: 13.5, sx: 1.4, sy: -0.7 },
          { rx: 14, ry: 12.0, sx: -0.8, sy: 0.5 },
        ];
        const kf = mouthKeyframes[speakFrameRef.current % mouthKeyframes.length];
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

      const alpha = curState === "speaking" ? 0.34 : isBlinkL || isBlinkR ? 0.46 : 0.17;
      curLeft = lerpCoords(curLeft, targetLeft, alpha);
      curRight = lerpCoords(curRight, targetRight, alpha);
      curMouth = lerpCoords(curMouth, targetMouth, alpha);
      curTilt += (targetTilt - curTilt) * 0.12;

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
  }, [phaseOffset]);

  const fillColor =
    state === "error"
      ? "#FDA4AF"
      : state === "listening"
        ? profile.listeningFill
        : state === "speaking"
          ? profile.speakingFill
          : profile.fill;

  const wrapperAnim =
    state === "error"
      ? "animate-ian-shake"
      : state === "thinking" || state === "speaking"
        ? "animate-ian-float-fast"
        : "animate-ian-float";

  return (
    <div className={wrapperAnim}>
      <svg viewBox="0 0 240 160" className={sizeClass} role="img" aria-label={`${profile.name} (${state})`}>
        <g ref={headGroupRef}>
          <path ref={leftEyeRef} fill={fillColor} className="transition-colors duration-300" />
          <path ref={rightEyeRef} fill={fillColor} className="transition-colors duration-300" />
          <path ref={mouthRef} fill={fillColor} className="transition-colors duration-300" />
        </g>
      </svg>
    </div>
  );
};

// Orbital perimeter positions (angles around the central stage)
const ORBIT_COORDS: Array<{ x: number; y: number }> = [
  { x: -245, y: -118 },
  { x: 245, y: -118 },
  { x: -290, y: 12 },
  { x: 290, y: 12 },
  { x: -225, y: 140 },
  { x: 225, y: 140 },
];

export const IanFace: React.FC<IanFaceProps> = ({
  state,
  activeAgents,
  activeToolLabel,
  steps = [],
  errorMessage,
  voiceLevel = 0,
  callActive = false,
  onInspectAgent,
  onRetry,
  onInterruptVoice,
}) => {
  const [elapsedSec, setElapsedSec] = useState(0);

  useEffect(() => {
    if (state !== "thinking") {
      setElapsedSec(0);
      return;
    }
    const started = Date.now();
    const id = window.setInterval(() => {
      setElapsedSec(Math.floor((Date.now() - started) / 1000));
    }, 500);
    return () => window.clearInterval(id);
  }, [state]);

  const normalizedActive = activeAgents.filter((a): a is AvatarRole => a in ROLE_PROFILES);
  const centerRoles: AvatarRole[] =
    normalizedActive.length > 0 ? normalizedActive : ["orchestrator"];
  const orbitRoles = ALL_ROLES.filter((r) => !centerRoles.includes(r));
  const primaryProfile = ROLE_PROFILES[centerRoles[centerRoles.length - 1] || "orchestrator"];

  const activeHalo =
    state === "error"
      ? "radial-gradient(circle, rgba(251,113,133,0.34) 0%, rgba(244,63,94,0.12) 48%, rgba(6,8,13,0) 74%)"
      : primaryProfile.haloGradient;

  const scaleVoice = state === "listening" && callActive ? 1 + Math.min(0.14, voiceLevel * 0.25) : 1;

  return (
    <div className="relative flex flex-col items-center justify-center select-none w-full max-w-5xl">
      {/* Main stage: Center active orb(s) + Orbital mini-agents */}
      <div className="relative flex items-center justify-center min-h-[290px] sm:min-h-[340px] w-full">
        {/* Ambient breathing aura behind active center */}
        <div
          className="animate-aura-breathe pointer-events-none absolute w-[360px] h-[360px] sm:w-[460px] sm:h-[460px] rounded-full transition-all duration-700"
          style={{ background: activeHalo, transform: `scale(${scaleVoice})` }}
        />

        {/* Orbital mini-avatars floating around the active center */}
        <div className="hidden md:block pointer-events-none absolute inset-0">
          {orbitRoles.map((role, idx) => {
            const prof = ROLE_PROFILES[role];
            const pos = ORBIT_COORDS[idx % ORBIT_COORDS.length];
            return (
              <button
                key={role}
                type="button"
                onClick={() => onInspectAgent(role)}
                style={{
                  left: `calc(50% + ${pos.x}px)`,
                  top: `calc(50% + ${pos.y}px)`,
                  transform: "translate(-50%, -50%)",
                }}
                className="pointer-events-auto group absolute flex flex-col items-center gap-1 focus:outline-none"
                title={`Inspeccionar a ${prof.name} - ${prof.profession}`}
              >
                <div
                  className="animate-orbit-bob w-[78px] h-[78px] rounded-full flex items-center justify-center transition-all duration-300 group-hover:scale-110"
                  style={{
                    animationDelay: `${idx * 0.45}s`,
                    border: `1.5px solid ${prof.ringStyle}`,
                    boxShadow: `0 0 22px ${prof.color}28, inset 0 0 18px ${prof.color}18`,
                    background: `radial-gradient(circle, ${prof.color}14 0%, rgba(6,8,13,0.45) 75%)`,
                  }}
                >
                  <OrganicFaceSvg role={role} state="idle" sizeClass="w-16 h-11" phaseOffset={idx * 1.1} />
                </div>
                <div className="opacity-75 group-hover:opacity-100 transition-opacity whitespace-nowrap">
                  <AgentTitle name={prof.name} profession={prof.profession} color={prof.color} compact />
                </div>
              </button>
            );
          })}
        </div>

        {/* Center active agent(s) — single OR multiple simultaneously in large */}
        <div className="relative z-10 flex flex-wrap items-center justify-center gap-6 sm:gap-10">
          {centerRoles.map((role, idx) => {
            const prof = ROLE_PROFILES[role];
            const isMulti = centerRoles.length > 1;
            const ringDim = isMulti
              ? "w-44 h-44 sm:w-52 sm:h-52"
              : "w-56 h-56 sm:w-68 sm:h-68";
            const svgDim = isMulti
              ? "w-40 h-28 sm:w-48 sm:h-32"
              : "w-52 h-36 sm:w-64 sm:h-44";
            const ringBorder =
              state === "error"
                ? "rgba(251, 113, 133, 0.72)"
                : state === "speaking" || state === "thinking" || state === "listening"
                  ? prof.color
                  : prof.ringStyle;

            return (
              <button
                key={role}
                type="button"
                onClick={() => onInspectAgent(role)}
                className="animate-specialist-enter group flex flex-col items-center gap-3 focus:outline-none cursor-pointer"
                title={`Ver ficha técnica, tokens y modelo de ${prof.name}`}
              >
                <div
                  className={`${ringDim} rounded-full flex items-center justify-center relative transition-all duration-500 group-hover:scale-[1.03]`}
                  style={{
                    border: `2px solid ${ringBorder}`,
                    boxShadow:
                      state === "listening" && callActive
                        ? `0 0 ${32 + voiceLevel * 48}px ${prof.color}55, inset 0 0 32px ${prof.color}25`
                        : `0 0 38px ${prof.color}36, inset 0 0 28px ${prof.color}1a`,
                    background: `radial-gradient(circle, ${prof.color}18 0%, rgba(6,8,13,0.42) 72%)`,
                  }}
                >
                  {/* Subtle concentric outer halo ring */}
                  <span
                    className="pointer-events-none absolute -inset-2.5 rounded-full border transition-opacity duration-500"
                    style={{
                      borderColor: `${prof.color}33`,
                      opacity: state === "idle" ? 0.45 : 0.9,
                    }}
                  />
                  <OrganicFaceSvg role={role} state={state} sizeClass={svgDim} phaseOffset={idx * 0.7} />
                </div>

                <div className="px-3 py-1 rounded-full glass-pill">
                  <AgentTitle name={prof.name} profession={prof.profession} color={prof.color} />
                </div>
              </button>
            );
          })}
        </div>
      </div>

      {/* Mobile compact strip of orbiting specialists (clickable to inspect) */}
      <div className="flex md:hidden flex-wrap items-center justify-center gap-2 mt-2 px-3">
        {orbitRoles.map((role) => {
          const prof = ROLE_PROFILES[role];
          return (
            <button
              key={role}
              type="button"
              onClick={() => onInspectAgent(role)}
              className="glass-pill px-2.5 py-1 rounded-full flex items-center gap-1.5 text-[11px]"
              style={{ borderColor: `${prof.color}40` }}
            >
              <span className="w-1.5 h-1.5 rounded-full" style={{ backgroundColor: prof.color }} />
              <AgentTitle name={prof.name} profession={prof.profession} color={prof.color} compact />
            </button>
          );
        })}
      </div>

      {/* Live state feedback / progress steps / persistent error */}
      <div className="min-h-[44px] mt-3 flex flex-col items-center justify-center gap-2 px-4">
        {state === "thinking" && (
          <div className="glass-pill px-4 py-1.5 rounded-full text-xs text-slate-200 flex items-center gap-2.5 border-cyan-400/30">
            <span
              className="w-2 h-2 rounded-full animate-ping"
              style={{ backgroundColor: primaryProfile.color }}
            />
            <span>
              {activeToolLabel || `${primaryProfile.name} (${primaryProfile.profession}) procesando...`}
            </span>
            <span className="font-mono-tabular text-[11px] text-slate-400">{elapsedSec}s</span>
          </div>
        )}

        {state === "listening" && (
          <div className="glass-pill px-4 py-1.5 rounded-full text-xs text-cyan-200 flex items-center gap-2.5 border-cyan-400/40">
            <span className="w-2 h-2 rounded-full bg-cyan-400 animate-pulse" />
            <span>{callActive ? "Llamada activa — hablando..." : "Escuchando entrada..."}</span>
          </div>
        )}

        {state === "speaking" && (
          <div className="glass-pill px-4 py-1.5 rounded-full text-xs text-emerald-200 flex items-center gap-3 border-emerald-400/35">
            <span className="w-2 h-2 rounded-full bg-emerald-400 animate-pulse" />
            <span>{primaryProfile.name} hablando</span>
            {onInterruptVoice && (
              <button
                type="button"
                onClick={onInterruptVoice}
                className="px-2 py-0.5 rounded-full bg-rose-500/20 border border-rose-400/40 text-rose-200 text-[11px] hover:bg-rose-500/30 transition"
              >
                Cortar voz
              </button>
            )}
          </div>
        )}

        {state === "error" && (
          <div className="glass-pill px-4 py-2 rounded-2xl text-xs text-rose-200 flex items-center gap-3 border-rose-500/50 bg-rose-500/10">
            <span className="w-2 h-2 rounded-full bg-rose-400 shrink-0" />
            <span className="max-w-md truncate">{errorMessage || "Error procesando la petición."}</span>
            {onRetry && (
              <button
                type="button"
                onClick={onRetry}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-rose-500/25 hover:bg-rose-500/35 border border-rose-400/40 text-rose-100 text-[11px] shrink-0 transition"
              >
                <RotateCcw className="w-3 h-3" />
                Reintentar
              </button>
            )}
          </div>
        )}

        {state === "thinking" && steps.length > 0 && (
          <div className="flex flex-wrap items-center justify-center gap-1.5 max-w-xl">
            {steps.slice(-4).map((st) => (
              <span
                key={st.id}
                className={`px-2.5 py-0.5 rounded-full text-[11px] border ${
                  st.status === "active"
                    ? "border-cyan-400/40 bg-cyan-500/10 text-cyan-200"
                    : st.status === "error"
                      ? "border-rose-400/40 bg-rose-500/10 text-rose-200"
                      : "border-white/10 bg-white/5 text-slate-400"
                }`}
              >
                {st.label}
              </span>
            ))}
          </div>
        )}
      </div>
    </div>
  );
};
