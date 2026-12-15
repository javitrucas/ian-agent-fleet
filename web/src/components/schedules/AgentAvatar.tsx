import React from "react";

/** Agentes que pueden ejecutar tareas: nombre, papel y color de marca (variables del tema). */
export const SCHEDULE_AGENTS: Array<{ id: string; name: string; role: string; color: string }> = [
  { id: "orchestrator", name: "Ian", role: "Asistente", color: "var(--accent-amber)" },
  { id: "graphics", name: "Natalia", role: "Analista de datos", color: "var(--ink-rose)" },
  { id: "browser", name: "Elias", role: "Navegante", color: "var(--ink-sky)" },
  { id: "engineer", name: "Valencia", role: "Ingeniero", color: "var(--ink-indigo)" },
];

export const SCHEDULE_AGENT_BY_ID: Record<string, (typeof SCHEDULE_AGENTS)[number]> = Object.fromEntries(
  SCHEDULE_AGENTS.map((a) => [a.id, a]),
);

/** Avatar redondo: inicial del agente sobre un tinte de su color. */
export const AgentAvatar: React.FC<{ agent: string; name?: string; size?: number }> = ({ agent, name, size = 32 }) => {
  const meta = SCHEDULE_AGENT_BY_ID[agent];
  const color = meta?.color || "var(--text-muted)";
  const label = meta?.name || name || agent || "?";
  return (
    <span
      className="rounded-full flex items-center justify-center font-semibold shrink-0 border"
      style={{
        width: size,
        height: size,
        fontSize: Math.round(size * 0.42),
        color,
        background: `color-mix(in srgb, ${color} 16%, transparent)`,
        borderColor: `color-mix(in srgb, ${color} 40%, transparent)`,
      }}
      aria-hidden="true"
    >
      {label.slice(0, 1).toUpperCase()}
    </span>
  );
};
