import React from "react";

interface AgentTitleProps {
  name: string;
  profession: string;
  color: string;
  compact?: boolean;
}

/**
 * Renders `<Name> - <Profession>` highlighting every `ia` or `ai` syllable
 * inside the agent's name in that agent's signature color.
 */
export const AgentTitle: React.FC<AgentTitleProps> = ({ name, profession, color, compact = false }) => {
  const match = name.match(/(ia|ai)/i);

  let renderedName: React.ReactNode = name;
  if (match && match.index !== undefined) {
    const start = match.index;
    const end = start + match[0].length;
    renderedName = (
      <>
        {name.slice(0, start)}
        <span style={{ color, textShadow: `0 0 12px ${color}55` }} className="font-bold">
          {name.slice(start, end)}
        </span>
        {name.slice(end)}
      </>
    );
  }

  return (
    <span
      translate="no"
      className={`inline-flex items-baseline gap-1.5 tracking-wide ${compact ? "text-[11px]" : "text-xs sm:text-sm"}`}
    >
      <span className="font-semibold text-slate-100">{renderedName}</span>
      <span className="text-slate-500" aria-hidden="true">
        -
      </span>
      <span className="text-slate-400 font-normal">{profession}</span>
    </span>
  );
};
