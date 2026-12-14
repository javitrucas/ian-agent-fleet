import React from "react";
import { OrganicFaceSvg, type AvatarRole } from "../../components/IanFace";

interface AgentOrbProps {
  role: AvatarRole;
  color: string;
  ring: string;
  working: boolean;
  /** Tailwind size of the sphere, e.g. "w-20 h-20". */
  orbSize: string;
  /** Tailwind size of the face inside (≈ 70 % × 50 % of the sphere). */
  faceSize: string;
  reducedMotion: boolean;
}

/** The same sphere + face the chat stage uses (`agent-orb-surface` + `OrganicFaceSvg`), larger. */
export const AgentOrb: React.FC<AgentOrbProps> = ({ role, color, ring, working, orbSize, faceSize, reducedMotion }) => (
  <span
    className={`relative ${orbSize} rounded-full flex items-center justify-center agent-orb-surface transition-transform duration-300 group-hover:scale-105`}
    style={
      {
        border: `2px solid ${working ? color : ring}`,
        boxShadow: working
          ? `0 0 28px ${color}66, 0 4px 18px ${color}33, inset 0 0 14px ${color}26`
          : `0 4px 16px ${color}24, inset 0 0 10px ${color}14`,
        "--agent-color": color,
      } as React.CSSProperties
    }
  >
    <OrganicFaceSvg role={role} state={working ? "working" : "idle"} sizeClass={faceSize} reducedMotion={reducedMotion} isOrbit />
  </span>
);

export default AgentOrb;
