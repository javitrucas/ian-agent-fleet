/**
 * One source of truth for how an agent looks and is named in the UI (colour, profile, state words,
 * reasoning levels). The palette is the chat stage's (ROLE_PROFILES): Ian is amber everywhere.
 */
import { ROLE_PROFILES, type AvatarRole } from "../components/IanFace";

/** Known avatar role for an agent id (unknown ids fall back to Ian's face). */
export function agentRole(id: string | null | undefined): AvatarRole {
  return (id && id in ROLE_PROFILES ? id : "orchestrator") as AvatarRole;
}

export function agentProfile(id: string | null | undefined) {
  return ROLE_PROFILES[agentRole(id)];
}

/** The agent's colour: the stage palette first, the API colour only for agents the stage doesn't know. */
export function agentColor(id: string | null | undefined, apiColor?: string | null): string {
  if (id && id in ROLE_PROFILES) return ROLE_PROFILES[id as AvatarRole].color;
  return apiColor || ROLE_PROFILES.orchestrator.color;
}

/** The one vocabulary for an agent's state, on every screen. */
export type AgentState = "calm" | "working" | "thinking" | "speaking" | "listening";
export const AGENT_STATE_LABEL: Record<AgentState, string> = {
  calm: "En calma",
  working: "Trabajando",
  thinking: "Pensando",
  speaking: "Hablando",
  listening: "Escuchando",
};

/** Reasoning ("thinking") levels, in plain Spanish. */
export const THINKING_LABEL: Record<string, string> = {
  auto: "Automático",
  none: "Apagado",
  low: "Bajo",
  medium: "Medio",
  high: "Alto",
  xhigh: "Muy alto",
  max: "Máximo",
};

export const DEFAULT_THINKING_IDS = ["auto", "none", "low", "medium", "high", "xhigh", "max"] as const;

export function thinkingLabel(id: string, fallback?: string): string {
  return THINKING_LABEL[id] || fallback || id;
}

/** Quick things to ask each agent (used by the quick peek). */
export const AGENT_PERSONA: Record<AvatarRole, { bio: string; prompts: string[] }> = {
  orchestrator: {
    bio: "Llevo yo mismo tu agenda y correo, notas, finanzas, memoria, música y entrenos. Para trabajos largos tiro de Natalia, Elias o Valencia, o lanzo subagentes en paralelo.",
    prompts: ["¿Cómo llevo hoy la agenda y las notas?", "Hazme un resumen rápido de cómo va mi mes", "¿Qué sabes ya sobre mis preferencias?"],
  },
  engineer: {
    bio: "Conozco la arquitectura del proyecto, los modelos de cada compañero, ramas Git y cambios del repositorio.",
    prompts: [
      "¿Qué últimos cambios se hicieron en la app?",
      "Pide a Valencia que muestre en el chat el diff visual de los últimos cambios",
      "Pide a Valencia que revise tests y ramas y proponga un PR si procede",
    ],
  },
  graphics: {
    bio: "Analizo tus datos: patrones, correlaciones, segmentos, tendencias y anomalías, con gráficas claras y sin código en el chat. Súbeme un CSV o Excel y lo exploro.",
    prompts: ["¿Qué se correlaciona con mis gastos este año?", "Analiza la tendencia y las anomalías de mis pasos diarios", "Agrupa este CSV en segmentos"],
  },
  browser: {
    bio: "Navego webs reales por ti: busco y comparo vuelos, hoteles y productos, relleno formularios y me paro justo antes de pagar.",
    prompts: [
      "Busca vuelos Madrid–París del 14 al 17 de marzo por menos de 150 €",
      "Hotel en Lisboa cerca del centro para 2 noches, nota > 8,5",
      "Compara precios de unos AirPods Pro en Amazon y PcComponentes",
    ],
  },
};

/** "#/agentes/<id>" — the agent's full page. */
export function agentHref(id: string): string {
  return `#/agentes/${encodeURIComponent(id)}`;
}
