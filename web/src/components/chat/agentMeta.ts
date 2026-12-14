import { ROLE_PROFILES } from "../IanFace";

export type RoleProfileLite = { id: string; name: string; profession: string; color: string };

export function profileFor(agentId: string | undefined | null): RoleProfileLite {
  const key = (agentId || "orchestrator") as keyof typeof ROLE_PROFILES;
  const p = ROLE_PROFILES[key] || ROLE_PROFILES.orchestrator;
  return { id: p.id, name: p.name, profession: p.profession, color: p.color };
}

/** Specialists you can address with "@Nombre" (the backend maps names → agent ids). */
export const MENTIONABLE_AGENTS: RoleProfileLite[] = (
  ["calendar", "finance", "librarian", "engineer", "graphics", "memory", "music", "trainer", "teacher", "browser"] as const
)
  .filter((id) => id in ROLE_PROFILES)
  .map((id) => profileFor(id));

/** Plain-text handle inserted in the composer (e.g. "Mr. Che" → "MrChe"). */
export function mentionHandle(name: string): string {
  return name.replace(/[^\p{L}\p{N}]/gu, "");
}

export function fold(text: string): string {
  return text.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
}

export function fmtMs(ms: number): string {
  if (!Number.isFinite(ms) || ms <= 0) return "0 ms";
  if (ms >= 1000) return `${(ms / 1000).toFixed(ms >= 10000 ? 0 : 1)} s`;
  return `${Math.round(ms)} ms`;
}

export function fmtCost(usd: number): string {
  if (!usd) return "gratis";
  if (usd < 0.01) return `$${usd.toFixed(4)}`;
  return `$${usd.toFixed(3)}`;
}

/** Agent addressed with a leading "@Nombre" in a user message (direct turn), or null. */
export function mentionedAgent(text: string | undefined | null): string | null {
  const m = /^\s*@([\p{L}\p{N}.]+)/u.exec(text || "");
  if (!m) return null;
  const handle = fold(m[1].replace(/\./g, ""));
  const hit = MENTIONABLE_AGENTS.find((a) => fold(mentionHandle(a.name)) === handle || fold(a.id) === handle);
  return hit ? hit.id : null;
}
