import type { VisualArtifactItem } from "../types";

// Retired agents (Claudia, Jaime, Aitor…) are now Ian's own tool packages: they sign as Ian.
const AGENT_DISPLAY: Record<string, string> = {
  graphics: "Natalia",
  engineer: "Valencia",
  browser: "Elias",
  orchestrator: "Ian",
  finance: "Ian",
  calendar: "Ian",
  maps: "Ian",
  librarian: "Ian",
  memory: "Ian",
  music: "Ian",
  trainer: "Ian",
};

/** Quién firma el artefacto: el agente del spec, o se deduce del tipo (código → Valencia, mapa → Ian). */
export function artifactAuthor(artifact: VisualArtifactItem): string {
  const fromSpec = AGENT_DISPLAY[(artifact.spec?.agent || "").toLowerCase()];
  if (fromSpec) return fromSpec;
  if (artifact.kind === "code" || artifact.spec?.type === "code_diff") return "Valencia";
  if (artifact.spec?.type === "map") return "Ian";
  if (artifact.kind === "screenshot") return "Elias";
  return "Natalia";
}

const ROLE: Record<string, string> = {
  Natalia: "Analista de datos",
  Valencia: "Ingeniero",
  Elias: "Navegante",
  Ian: "Asistente",
};

export function artifactAuthorWithRole(artifact: VisualArtifactItem): string {
  const name = artifactAuthor(artifact);
  return `${name} · ${ROLE[name] ?? ""}`.replace(/ · $/, "");
}

/** Clave de color del agente que firma (`nat` · `val` · `eli` · `ian`): enlaza con los tokens `--mola-*`. */
export function artifactAgentKey(artifact: VisualArtifactItem): "nat" | "val" | "eli" | "ian" {
  const name = artifactAuthor(artifact);
  return name === "Valencia" ? "val" : name === "Elias" ? "eli" : name === "Ian" ? "ian" : "nat";
}
