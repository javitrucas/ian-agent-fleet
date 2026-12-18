import React from "react";

/** The one selectable option card used across Settings (theme, animation, tone, voice…). */
export const OptionCard: React.FC<{
  selected: boolean;
  label: string;
  hint?: string;
  icon?: React.ComponentType<{ className?: string }>;
  onSelect: () => void;
}> = ({ selected, label, hint, icon: Icon, onSelect }) => (
  <button
    type="button"
    role="radio"
    aria-checked={selected}
    onClick={onSelect}
    className={`pressable ui-option w-full min-h-[56px] text-left p-3 rounded-xl border flex items-start gap-2.5 transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70 ${
      selected ? "border-accent/45 bg-accent/15 text-fg" : "border-line bg-surface text-fg-2 hover:text-fg hover:border-line-strong"
    }`}
  >
    {Icon && <Icon className={`w-4 h-4 mt-0.5 shrink-0 ${selected ? "text-accent" : ""}`} aria-hidden="true" />}
    <span className="min-w-0 flex-1">
      <span className="block text-[13px] font-medium">{label}</span>
      {hint && <span className="block text-[11.5px] text-fg-2 mt-0.5 leading-snug">{hint}</span>}
    </span>
    <span
      aria-hidden="true"
      className={`mt-1 w-3 h-3 rounded-full border shrink-0 ${selected ? "bg-accent border-accent" : "border-fg/25"}`}
    />
  </button>
);

/** Section heading inside Settings: label + one-line explanation. */
export const SettingsSection: React.FC<{
  title: React.ReactNode;
  hint?: React.ReactNode;
  right?: React.ReactNode;
  children: React.ReactNode;
  className?: string;
  /** Color de la sección (amber, sky, emerald, rose, indigo): lo usa Juguete para teñir la tesela. */
  tone?: string;
}> = ({ title, hint, right, children, className = "", tone }) => (
  <section data-tone={tone} className={`cfg-section pt-5 border-t border-line space-y-3 first:pt-0 first:border-t-0 ${className}`}>
    <div className="space-y-1">
      <div className="flex items-center justify-between gap-2">
        <h3 className="min-w-0 flex-1">{title}</h3>
        {right}
      </div>
      {hint && <p className="text-xs text-fg-2 leading-relaxed">{hint}</p>}
    </div>
    {children}
  </section>
);
