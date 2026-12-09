import React from "react";

interface AgentTitleProps {
  name: string;
  profession: string;
  color: string;
  compact?: boolean;
}

/**
 * Renders `<Name> — <Profession>` with warm editorial typography on stage
 * and crisp compact pairing inside badges and drawers.
 */
export const AgentTitle: React.FC<AgentTitleProps> = ({ name, profession, color, compact = false }) => {
  return (
    <span
      translate="no"
      className={`inline-flex items-baseline gap-1.5 tracking-wide ${compact ? "text-[11px]" : "text-xs sm:text-sm"}`}
    >
      <span
        className={compact ? "font-semibold text-slate-100" : "font-display font-semibold text-base text-slate-100"}
        style={!compact ? { textShadow: `0 0 18px ${color}33` } : undefined}
      >
        {name}
      </span>
      <span className="text-slate-500" aria-hidden="true">
        ·
      </span>
      <span className="text-slate-400 font-normal">{profession}</span>
    </span>
  );
};
