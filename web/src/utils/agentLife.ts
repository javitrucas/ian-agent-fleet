import { useCallback, useEffect, useState } from "react";
import { useReducedMotion } from "../components/uiMotion";

/**
 * Nivel de "vida" de los agentes. Preferencia puramente de cliente (localStorage):
 * - off: caras quietas, sin capa flotante.
 * - subtle: escenario animado + bocadillos de herramienta + haz de delegación.
 * - free: además, los especialistas activos salen a volar por los márgenes del chat.
 */
export type AgentLifeMode = "off" | "subtle" | "free";

const STORAGE_KEY = "ian_agent_life_mode";
const CHANGE_EVENT = "ian-agent-life-change";

function readStored(): AgentLifeMode {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (raw === "off" || raw === "subtle" || raw === "free") return raw;
  } catch {
    /* localStorage bloqueado: usamos el valor por defecto */
  }
  return "free";
}

export function setAgentLifeMode(mode: AgentLifeMode): void {
  try {
    window.localStorage.setItem(STORAGE_KEY, mode);
  } catch {
    /* ignore */
  }
  window.dispatchEvent(new CustomEvent(CHANGE_EVENT, { detail: mode }));
}

/**
 * Devuelve el modo elegido por el usuario y el modo efectivo (prefers-reduced-motion
 * fuerza "off" sin pisar la preferencia guardada).
 */
export function useAgentLife(): {
  mode: AgentLifeMode;
  effective: AgentLifeMode;
  reducedMotion: boolean;
  setMode: (mode: AgentLifeMode) => void;
} {
  const reducedMotion = useReducedMotion();
  const [mode, setModeState] = useState<AgentLifeMode>(() =>
    typeof window !== "undefined" ? readStored() : "free",
  );

  useEffect(() => {
    const sync = () => setModeState(readStored());
    window.addEventListener(CHANGE_EVENT, sync);
    window.addEventListener("storage", sync);
    return () => {
      window.removeEventListener(CHANGE_EVENT, sync);
      window.removeEventListener("storage", sync);
    };
  }, []);

  const setMode = useCallback((next: AgentLifeMode) => setAgentLifeMode(next), []);

  return { mode, effective: reducedMotion ? "off" : mode, reducedMotion, setMode };
}
