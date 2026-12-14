import React from "react";
import { OrganicFaceSvg, ROLE_PROFILES, type AvatarRole } from "../IanFace";

/** Small, static agent face for message headers and lists. */
export const MiniOrb: React.FC<{ agentId?: string | null; size?: number; title?: string }> = React.memo(
  ({ agentId, size = 28, title }) => {
    const role = (agentId && agentId in ROLE_PROFILES ? agentId : "orchestrator") as AvatarRole;
    const prof = ROLE_PROFILES[role];
    return (
      <span
        title={title ?? prof.name}
        className="relative inline-flex shrink-0 items-center justify-center rounded-full agent-orb-surface"
        style={
          {
            width: size,
            height: size,
            border: `1.5px solid ${prof.color}`,
            boxShadow: `0 0 10px ${prof.color}33`,
            "--agent-color": prof.color,
          } as React.CSSProperties
        }
      >
        <OrganicFaceSvg role={role} state="idle" sizeClass="w-[70%] h-[50%]" reducedMotion paused isOrbit />
      </span>
    );
  },
);

export default MiniOrb;
