import React, { useMemo } from "react";
import { BookOpen, Calendar, GitPullRequest } from "lucide-react";
import type { ChatMessageRecord } from "../../types";

const PR_RE = /https:\/\/github\.com\/[\w.-]+\/[\w.-]+\/pull\/\d+/g;
// Vault paths: `Carpeta/Nota con espacios.md` inside backticks, or bare `Carpeta/Nota.md` without spaces.
const NOTE_TICK_RE = /`([^`\n]{1,160}?\.md)`/g;
const NOTE_BARE_RE = /(?:^|[\s("'«[])((?:[\w\-.áéíóúüñÁÉÍÓÚÜÑ]+\/)*[\w\-.áéíóúüñÁÉÍÓÚÜÑ]+\.md)(?=$|[\s"'),;:»\]]|\.(?:\s|$))/g;

const CALENDAR_TOOLS = new Set([
  "list_events",
  "create_event",
  "update_event",
  "delete_event",
  "quick_reschedule",
  "move_events_to_calendar",
  "find_free_slots",
  "check_availability",
]);

export interface QuickAction {
  kind: "note" | "calendar" | "pr";
  label: string;
  target: string;
}

export function deriveQuickActions(m: ChatMessageRecord): QuickAction[] {
  if (m.role !== "assistant") return [];
  const text = m.content || "";
  const out: QuickAction[] = [];

  const prs = Array.from(new Set(text.match(PR_RE) || [])).slice(0, 3);
  for (const url of prs) {
    const num = url.split("/").pop();
    out.push({ kind: "pr", label: prs.length > 1 ? `Abrir PR #${num}` : "Abrir PR", target: url });
  }

  const notes = new Set<string>();
  for (const match of [...text.matchAll(NOTE_TICK_RE), ...text.matchAll(NOTE_BARE_RE)]) {
    const path = match[1].trim().replace(/^\.\//, "");
    if (path && !path.startsWith("http") && !path.includes("..")) notes.add(path);
    if (notes.size >= 3) break;
  }
  for (const path of notes) {
    const name = path.split("/").pop()?.replace(/\.md$/, "") || path;
    out.push({ kind: "note", label: notes.size > 1 ? `Abrir «${name}»` : "Abrir nota", target: path });
  }

  const agents = new Set<string>([
    ...(m.agents_used || []),
    ...(m.turn_summary?.agents || []),
    ...(m.tools_executed || []).map((t) => t.agent),
    m.agent_id || "",
  ]);
  // Ian runs the agenda tools itself now; old messages were signed by "calendar" (Claudia).
  const usedCalendar = (m.tools_executed || []).some((t) => CALENDAR_TOOLS.has(t.tool));
  if (agents.has("calendar") || usedCalendar) out.push({ kind: "calendar", label: "Ver en calendario", target: "" });
  return out;
}

interface QuickActionsProps {
  message: ChatMessageRecord;
  onOpenNote: (path: string) => void;
  onOpenCalendar: () => void;
}

const ICONS = { note: BookOpen, calendar: Calendar, pr: GitPullRequest } as const;

export const QuickActions: React.FC<QuickActionsProps> = ({ message, onOpenNote, onOpenCalendar }) => {
  const actions = useMemo(() => deriveQuickActions(message), [message]);
  if (!actions.length) return null;
  const cls =
    "pressable inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[11px] bg-white/[0.04] hover:bg-white/[0.08] border border-white/10 text-slate-300 hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/60";
  return (
    <div className="flex flex-wrap gap-1.5 mt-2.5">
      {actions.map((a) => {
        const Icon = ICONS[a.kind];
        if (a.kind === "pr") {
          return (
            <a key={a.target} href={a.target} target="_blank" rel="noreferrer noopener" className={cls}>
              <Icon className="w-3 h-3 text-violet-300" aria-hidden="true" />
              {a.label}
            </a>
          );
        }
        return (
          <button
            key={`${a.kind}-${a.target}`}
            type="button"
            title={a.kind === "note" ? a.target : undefined}
            onClick={() => (a.kind === "note" ? onOpenNote(a.target) : onOpenCalendar())}
            className={cls}
          >
            <Icon className={`w-3 h-3 ${a.kind === "note" ? "text-amber-300" : "text-sky-300"}`} aria-hidden="true" />
            {a.label}
          </button>
        );
      })}
    </div>
  );
};
