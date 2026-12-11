import type { VisualArtifactItem } from "../types";

const AGENT_DISPLAY: Record<string, string> = {
  graphics: "Natalia",
  finance: "Jaime",
  calendar: "Claudia",
  maps: "Claudia",
  engineer: "Valencia",
  librarian: "Aitor",
  memory: "Maia",
  music: "Sofía",
  trainer: "Matías",
  teacher: "Mr. Che",
  browser: "Elias",
  orchestrator: "Ian",
};

/** Quién firma el artefacto: el agente del spec, o se deduce del tipo (código → Valencia, mapa → Claudia). */
export function artifactAuthor(artifact: VisualArtifactItem): string {
  const fromSpec = AGENT_DISPLAY[(artifact.spec?.agent || "").toLowerCase()];
  if (fromSpec) return fromSpec;
  if (artifact.kind === "code" || artifact.spec?.type === "code_diff") return "Valencia";
  if (artifact.spec?.type === "map") return "Claudia";
  if (artifact.kind === "screenshot") return "Elias";
  return "Natalia";
}

const ROLE: Record<string, string> = {
  Natalia: "Analista de datos",
  Jaime: "Economista",
  Claudia: "Secretaria",
  Valencia: "Ingeniero",
  Aitor: "Bibliotecario",
  Maia: "Memoria",
  "Sofía": "Músico",
  "Matías": "Entrenador",
  "Mr. Che": "Profesor",
  Elias: "Navegante",
  Ian: "Orquestador",
};

export function artifactAuthorWithRole(artifact: VisualArtifactItem): string {
  const name = artifactAuthor(artifact);
  return `${name} · ${ROLE[name] ?? ""}`.replace(/ · $/, "");
}
