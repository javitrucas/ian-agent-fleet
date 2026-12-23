import React, { useCallback, useEffect, useRef, useState } from "react";
import { Hand, Megaphone, Music, PartyPopper } from "lucide-react";
import { DANCE_SECONDS, playSound, stopSound, type ShowSound } from "../../utils/showSounds";

interface ShowRemoteProps {
  /** Sin animación: el mando suena, pero nadie baila ni cae confeti. */
  calm: boolean;
}

const BUTTONS: Array<{ id: ShowSound; label: string; Icon: typeof Hand }> = [
  { id: "dance", label: "Baile", Icon: Music },
  { id: "clap", label: "Aplausos", Icon: Hand },
  { id: "tada", label: "Tachán", Icon: PartyPopper },
  { id: "horn", label: "Bocina", Icon: Megaphone },
];
const PAPERS = ["#ff4fa3", "#ffd21f", "#8be11f", "#2fb4ff", "#ff7a1a", "#ffffff"];
type Paper = { id: number; style: React.CSSProperties };

/** El mando a distancia de los temas Aero: efectos de programa casero en directo. Solo en escritorio. */
export const ShowRemote: React.FC<ShowRemoteProps> = ({ calm }) => {
  const [dancing, setDancing] = useState(false);
  const [paper, setPaper] = useState<Paper[]>([]);
  const danceTimer = useRef(0);
  const paperTimer = useRef(0);
  const paperId = useRef(0);

  const stopDance = useCallback(() => {
    window.clearTimeout(danceTimer.current);
    delete document.documentElement.dataset.dance;
    setDancing(false);
  }, []);
  // Al salir del chat o cambiar de piel, se acaba la fiesta.
  useEffect(
    () => () => {
      stopDance();
      stopSound();
      window.clearTimeout(paperTimer.current);
    },
    [stopDance],
  );
  useEffect(() => {
    if (calm) delete document.documentElement.dataset.dance;
  }, [calm]);

  const press = (id: ShowSound) => {
    const wasDancing = dancing;
    if (wasDancing) stopDance();
    if (id === "dance" && wasDancing) return stopSound();
    playSound(id);
    if (id === "dance") {
      setDancing(true);
      if (!calm) document.documentElement.dataset.dance = "";
      danceTimer.current = window.setTimeout(stopDance, DANCE_SECONDS * 1000);
    }
    if (id === "tada" && !calm) {
      window.clearTimeout(paperTimer.current);
      setPaper(
        Array.from({ length: 54 }, (_, i) => ({
          id: ++paperId.current,
          style: {
            left: `${Math.random() * 100}%`,
            background: PAPERS[i % PAPERS.length],
            "--t": `${1.9 + Math.random() * 1.6}s`,
            "--d": `${Math.random() * 0.5}s`,
            "--x": `${(Math.random() - 0.5) * 160}px`,
            "--r": `${(Math.random() - 0.5) * 1400}deg`,
          } as React.CSSProperties,
        })),
      );
      paperTimer.current = window.setTimeout(() => setPaper([]), 4200);
    }
  };

  return (
    <>
      <div className="show-remote" role="group" aria-label="Mando de efectos">
        {BUTTONS.map(({ id, label, Icon }) => (
          <button key={id} type="button" className={`show-remote__btn show-remote__btn--${id}`} aria-pressed={id === "dance" ? dancing : undefined} onClick={() => press(id)}>
            <i aria-hidden="true">
              <Icon className="w-[18px] h-[18px]" />
            </i>
            <span>{label}</span>
          </button>
        ))}
      </div>
      <div className="show-lights" aria-hidden="true" />
      <div className="show-paper" aria-hidden="true">
        {paper.map((p) => (
          <i key={p.id} style={p.style} />
        ))}
      </div>
    </>
  );
};
