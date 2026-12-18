import React from "react";
import { OrganicFaceSvg, type AvatarRole } from "../../components/IanFace";
import { useDesignId } from "./useDesignId";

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

/** Clave corta de los tokens `--mola-*` de cada rol. */
export const MOLA_KEY: Record<AvatarRole, "ian" | "val" | "nat" | "eli"> = {
  orchestrator: "ian",
  engineer: "val",
  graphics: "nat",
  browser: "eli",
};

/**
 * La misma esfera + cara que usa el escenario del chat (`agent-orb-surface` + `OrganicFaceSvg`), más grande.
 * En Teatro conserva borde y sombra del color del agente; en Visión y Juguete el cuerpo sale de los
 * tokens `--mola-*` (estilos en styles/area.agents.css, clase `.ag-orb`).
 */
export const AgentOrb: React.FC<AgentOrbProps> = ({ role, color, ring, working, orbSize, faceSize, reducedMotion }) => {
  const design = useDesignId();
  const themed = design !== "teatro";
  return (
    <span
      className={`relative ${orbSize} rounded-full flex items-center justify-center agent-orb-surface ag-orb transition-transform duration-300 group-hover:scale-105`}
      data-mola={MOLA_KEY[role]}
      data-working={working ? "true" : "false"}
      style={
        {
          ...(themed
            ? {}
            : {
                border: `2px solid ${working ? color : ring}`,
                boxShadow: working
                  ? `0 0 28px ${color}66, 0 4px 18px ${color}33, inset 0 0 14px ${color}26`
                  : `0 4px 16px ${color}24, inset 0 0 10px ${color}14`,
              }),
          "--agent-color": color,
        } as React.CSSProperties
      }
    >
      <OrganicFaceSvg role={role} state={working ? "working" : "idle"} sizeClass={faceSize} reducedMotion={reducedMotion} isOrbit />
    </span>
  );
};

export default AgentOrb;
