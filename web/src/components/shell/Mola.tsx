import React from "react";
import type { AvatarState } from "../../types";
import { OrganicFaceSvg, type AvatarRole } from "../IanFace";
import { useDesign } from "./useDesign";

interface PointerNorm {
  x: number;
  y: number;
  activeUntil: number;
}

export interface MolaProps {
  role: AvatarRole;
  state?: AvatarState;
  /** Diámetro del cuerpo en px (el halo y la sombra salen por fuera). */
  size: number;
  phaseOffset?: number;
  paused?: boolean;
  reducedMotion?: boolean;
  isOrbit?: boolean;
  hovered?: boolean;
  /** Pequeña (mensajes, listas, chips): sin halo, anillo ni sombra de suelo. */
  mini?: boolean;
  cheering?: boolean;
  lookAt?: { x: number; y: number } | null;
  pointerNormRef?: React.MutableRefObject<PointerNorm>;
  voiceEnergyRef?: React.MutableRefObject<number>;
  /** Referencia al halo (la llamada lo escala con la voz). */
  haloRef?: React.Ref<HTMLSpanElement>;
  /** El halo lo mueve la voz en vez de la animación de respirar. */
  haloVoice?: boolean;
  className?: string;
  style?: React.CSSProperties;
}

/**
 * Mola de los diseños Visión y Juguete: un cuerpo (volumen mate con luz suave / color pleno) con SOLO
 * ojos y boca con luz encima. El color sale de los tokens `--mola-*` del tema (ver area.stage.css);
 * el rostro es el mismo `OrganicFaceSvg` de siempre (parpadeo, mirada, estados). Teatro no la usa.
 */
export const Mola: React.FC<MolaProps> = React.memo(
  ({
    role,
    state = "idle",
    size,
    phaseOffset = 0,
    paused = false,
    reducedMotion = false,
    isOrbit = false,
    hovered = false,
    mini = false,
    cheering = false,
    lookAt = null,
    pointerNormRef,
    voiceEnergyRef,
    haloRef,
    haloVoice = false,
    className = "",
    style,
  }) => {
    const design = useDesign();
    return (
      <span
        className={`mola-orb ${mini ? "mola-orb--mini" : ""} ${cheering ? "agent-cheer" : ""} ${className}`}
        data-role={role}
        data-state={state}
        data-calm={reducedMotion || paused ? "" : undefined}
        style={{ "--sz": `${size}px`, ...style } as React.CSSProperties}
      >
        {!mini && <span ref={haloRef} aria-hidden="true" className={`mola-orb__halo ${haloVoice ? "is-voice" : ""}`} />}
        {!mini && <span aria-hidden="true" className="mola-orb__ring" />}
        {!mini && <span aria-hidden="true" className="mola-orb__spin" />}
        <span className="mola-orb__float">
          <span aria-hidden="true" className="mola-orb__body" />
          <OrganicFaceSvg
            role={role}
            state={state}
            sizeClass="mola-orb__face"
            phaseOffset={phaseOffset}
            paused={paused || mini}
            reducedMotion={reducedMotion || mini}
            isOrbit={isOrbit}
            hovered={hovered}
            pointerNormRef={pointerNormRef}
            voiceEnergyRef={voiceEnergyRef}
            lookAt={lookAt}
            float={false}
            turn={design === "vision"}
          />
        </span>
      </span>
    );
  },
);

export default Mola;
