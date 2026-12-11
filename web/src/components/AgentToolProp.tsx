import React from "react";
import {
  AlarmClock,
  BookOpen,
  Brain,
  CalendarDays,
  ChartColumn,
  CloudSun,
  Code2,
  Dumbbell,
  GitBranch,
  Globe,
  Hammer,
  Languages,
  Mail,
  MapPin,
  Music2,
  Search,
  ScanSearch,
  Send,
  Sparkles,
  Wallet,
  Wrench,
  type LucideIcon,
} from "lucide-react";
import type { LiveStepItem } from "../types";
import { humanToolLabel } from "../utils/toolLabels";

/** Reglas por palabra clave: el primer patrón que encaja decide el "prop" que sujeta el agente. */
const TOOL_ICON_RULES: Array<[RegExp, LucideIcon]> = [
  [/^delegate_to_|spawn_.*subagent/, Send],
  [/^browser_|handoff_to_user|traveler_profile/, ScanSearch],
  [/schedule/, AlarmClock],
  [/engineering_task/, Hammer],
  [/flashcard|deck|due_cards|review_card|lesson|student_level/, Languages],
  [/weather|outdoor/, CloudSun],
  [/event|availability|free_slots|reschedule|reminder/, CalendarDays],
  [/email/, Mail],
  [/geocode|place|route|location/, MapPin],
  [/expense|sheet|forecast_month|anomal|compare_periods/, Wallet],
  [/visual_artifact|chart/, ChartColumn],
  [/web_search|web_page|news/, Globe],
  [/memor|preference|fact/, Brain],
  [/spotify|playback|playlist|tracks|recently_played/, Music2],
  [/garmin|activit|training|gym/, Dumbbell],
  [/git|branch|commit|merge|_pr$/, GitBranch],
  [/code|repo|tests|build|diff/, Code2],
  [/note|vault|tag|daily|media/, BookOpen],
  [/search/, Search],
];

export function toolIcon(tool: string | undefined | null): LucideIcon {
  const t = (tool || "").toLowerCase();
  if (!t) return Sparkles;
  for (const [re, Icon] of TOOL_ICON_RULES) {
    if (re.test(t)) return Icon;
  }
  return Wrench;
}

export interface AgentActivity {
  tool: string | null;
  label: string;
  status: "active" | "done" | "error";
}

/**
 * Última actividad visible de cada agente según los pasos SSE en vivo
 * (`tool_start` / `tool_end` / `agent_start`). Permite que cada cara "sujete" su herramienta.
 */
export function activityByAgent(steps: LiveStepItem[]): Record<string, AgentActivity> {
  const out: Record<string, AgentActivity> = {};
  for (const st of steps) {
    if (!st.agent) continue;
    const prev = out[st.agent];
    // Un paso activo nunca se sobrescribe con uno terminado anterior.
    if (prev && prev.status === "active" && st.status !== "active") continue;
    out[st.agent] = {
      tool: st.tool || null,
      label: st.tool ? humanToolLabel(st.tool) : "pensando",
      status: st.status,
    };
  }
  return out;
}

interface ToolPropBadgeProps {
  activity: AgentActivity;
  color: string;
  compact?: boolean;
  animate?: boolean;
}

/** Bocadillo con el icono + verbo de lo que el agente hace ahora mismo. */
export const ToolPropBadge: React.FC<ToolPropBadgeProps> = ({ activity, color, compact = false, animate = true }) => {
  const Icon = toolIcon(activity.tool);
  const isError = activity.status === "error";
  return (
    <span
      className={`agent-tool-bubble ${animate ? "agent-tool-bubble-pop" : ""} inline-flex items-center gap-1.5 rounded-full glass-pill whitespace-nowrap ${
        compact ? "px-1.5 py-0.5 text-[10px]" : "px-2.5 py-1 text-[11px]"
      }`}
      style={{ borderColor: isError ? "rgba(251,113,133,0.6)" : `${color}66` }}
    >
      <Icon
        aria-hidden="true"
        className={`${compact ? "w-3 h-3" : "w-3.5 h-3.5"} shrink-0 ${
          activity.status === "active" && animate ? "agent-tool-icon-busy" : ""
        }`}
        style={{ color: isError ? "#fb7185" : color }}
      />
      {!compact && <span className="text-slate-200 max-w-[180px] truncate">{activity.label}</span>}
    </span>
  );
};
