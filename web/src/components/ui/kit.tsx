/**
 * Shared building blocks so every drawer, page and panel looks the same.
 *
 * Colours come only from theme tokens (text-fg, bg-surface, border-line, accent…), so these work in
 * dark and light without overrides. Per-section colour lives only on the header icon tile; buttons,
 * tabs and selection always use the app accent.
 *
 * Los `ui-*` son ganchos semánticos para que cada diseño (styles/design.*.css) restile botones,
 * segmentados y tarjetas sin tocar los componentes. En Teatro no tienen estilo propio.
 */
import React from "react";
import { RefreshCw, X } from "lucide-react";
import { PopoutButton, type PopOutId } from "./../windows/popout";

const FOCUS = "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70";

/** Tint for a section's icon tile (the only place a section keeps its own colour). */
export type SectionTint = "amber" | "sky" | "emerald" | "rose" | "indigo" | "cyan";
const TILE: Record<SectionTint, string> = {
  amber: "bg-amber-500/15 border-amber-400/30 text-ink-amber",
  sky: "bg-sky-500/15 border-sky-400/30 text-ink-sky",
  emerald: "bg-emerald-500/15 border-emerald-400/30 text-ink-emerald",
  rose: "bg-rose-500/15 border-rose-400/30 text-ink-rose",
  indigo: "bg-ian/15 border-ian/30 text-ink-indigo",
  cyan: "bg-accent/15 border-accent/30 text-ink-sky",
};

export const IconTile: React.FC<{ icon: React.ComponentType<{ className?: string }>; tint?: SectionTint; size?: "sm" | "md" }> = ({
  icon: Icon,
  tint = "amber",
  size = "md",
}) => (
  <div data-tint={tint} className={`ui-icon-tile ${size === "sm" ? "w-7 h-7 rounded-lg" : "w-9 h-9 rounded-xl"} border flex items-center justify-center shrink-0 ${TILE[tint]}`}>
    <Icon className={size === "sm" ? "w-3.5 h-3.5" : "w-4 h-4"} aria-hidden="true" />
  </div>
);

interface DrawerHeaderProps {
  id: string;
  icon: React.ComponentType<{ className?: string }>;
  tint?: SectionTint;
  title: string;
  subtitle?: React.ReactNode;
  /** Extra actions (left of refresh/close). */
  actions?: React.ReactNode;
  onRefresh?: () => void;
  refreshing?: boolean;
  /** Sin `onClose` no se pinta la X (contenido embebido en una ventana con su propio marco). */
  onClose?: () => void;
  /** Si se da, aparece «Sacar a ventana» (solo escritorio y fuera de una ventana). */
  popout?: PopOutId;
  /** Content under the title row (tabs, filters…). */
  children?: React.ReactNode;
}

/** The one header every drawer uses: icon tile · title · subtitle · actions · refresh · close. */
export const DrawerHeader: React.FC<DrawerHeaderProps> = ({ id, icon, tint, title, subtitle, actions, onRefresh, refreshing, onClose, popout, children }) => (
  <div className="ui-drawer-header px-4 sm:px-6 py-3.5 sm:py-4 border-b border-line space-y-3 shrink-0">
    <div className="flex items-center justify-between gap-2">
      <div className="flex items-center gap-3 min-w-0">
        <IconTile icon={icon} tint={tint} />
        <div className="min-w-0">
          <h2 id={id} className="font-display text-lg font-semibold text-fg truncate leading-tight">
            {title}
          </h2>
          {subtitle && <p className="text-xs text-fg-2 truncate">{subtitle}</p>}
        </div>
      </div>
      <div className="flex items-center gap-1 shrink-0">
        {actions}
        {popout && <PopoutButton id={popout} />}
        {onRefresh && (
          <IconButton label="Actualizar" onClick={onRefresh}>
            <RefreshCw className={`w-4 h-4 ${refreshing ? "animate-spin" : ""}`} aria-hidden="true" />
          </IconButton>
        )}
        {onClose && (
          <IconButton label={`Cerrar ${title.toLowerCase()} (Esc)`} onClick={onClose}>
            <X className="w-4 h-4" aria-hidden="true" />
          </IconButton>
        )}
      </div>
    </div>
    {children}
  </div>
);

export const IconButton: React.FC<
  React.ButtonHTMLAttributes<HTMLButtonElement> & { label: string; active?: boolean; size?: "sm" | "md" }
> = ({ label, active, size = "md", className = "", children, ...rest }) => (
  <button
    type="button"
    aria-label={label}
    title={label}
    {...rest}
    className={`pressable ui-icon-btn ${size === "sm" ? "w-8 h-8" : "min-w-[40px] min-h-[40px]"} inline-flex items-center justify-center rounded-xl transition-colors disabled:opacity-40 ${
      active ? "bg-accent/15 text-accent" : "text-fg-2 hover:text-fg hover:bg-fg/[0.06]"
    } ${FOCUS} ${className}`}
  >
    {children}
  </button>
);

type ButtonVariant = "primary" | "secondary" | "ghost" | "danger";
const BTN: Record<ButtonVariant, string> = {
  primary: "bg-accent/20 border-accent/40 text-fg hover:bg-accent/30",
  secondary: "bg-surface border-line text-fg hover:bg-fg/[0.07] hover:border-line-strong",
  ghost: "border-transparent text-fg-2 hover:text-fg hover:bg-fg/[0.06]",
  danger: "bg-rose-500/10 border-rose-400/30 text-ink-rose hover:bg-rose-500/20",
};

export const Button: React.FC<
  React.ButtonHTMLAttributes<HTMLButtonElement> & { variant?: ButtonVariant; icon?: React.ComponentType<{ className?: string }>; size?: "sm" | "md" }
> = ({ variant = "secondary", icon: Icon, size = "md", className = "", children, ...rest }) => (
  <button
    type="button"
    {...rest}
    className={`pressable ui-btn ui-btn--${variant} inline-flex items-center justify-center gap-1.5 rounded-xl border font-medium transition-colors disabled:opacity-45 disabled:pointer-events-none ${
      size === "sm" ? "min-h-[32px] px-2.5 text-xs" : "min-h-[38px] px-3.5 text-[13px]"
    } ${BTN[variant]} ${FOCUS} ${className}`}
  >
    {Icon && <Icon className={size === "sm" ? "w-3.5 h-3.5" : "w-4 h-4"} aria-hidden="true" />}
    {children}
  </button>
);

/** Segmented control (views, filters). Same look everywhere. */
export function Segmented<T extends string>({
  value,
  options,
  onChange,
  label,
  size = "md",
}: {
  value: T;
  options: ReadonlyArray<{ id: T; label: string; icon?: React.ComponentType<{ className?: string }>; count?: number }>;
  onChange: (v: T) => void;
  label: string;
  size?: "sm" | "md";
}) {
  return (
    <div role="tablist" aria-label={label} className="ui-seg inline-flex items-center gap-0.5 rounded-xl border border-line bg-surface p-0.5">
      {options.map((o) => {
        const Icon = o.icon;
        const on = o.id === value;
        return (
          <button
            key={o.id}
            type="button"
            role="tab"
            aria-selected={on}
            onClick={() => onChange(o.id)}
            className={`pressable ui-seg__opt inline-flex items-center gap-1.5 rounded-[10px] font-medium transition-colors ${
              size === "sm" ? "min-h-[28px] px-2.5 text-[11.5px]" : "min-h-[32px] px-3 text-xs"
            } ${on ? "bg-accent/18 text-fg shadow-sm border border-accent/35" : "text-fg-2 hover:text-fg border border-transparent"} ${FOCUS}`}
          >
            {Icon && <Icon className="w-3.5 h-3.5" aria-hidden="true" />}
            {o.label}
            {typeof o.count === "number" && <span className="font-mono-tabular text-[10.5px] text-fg-3">{o.count}</span>}
          </button>
        );
      })}
    </div>
  );
}

/** Small uppercase section label, the one style for section titles inside panels. */
export const SectionLabel: React.FC<{ children: React.ReactNode; icon?: React.ComponentType<{ className?: string }>; right?: React.ReactNode }> = ({
  children,
  icon: Icon,
  right,
}) => (
  <div className="ui-section-label flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-[0.12em] text-fg-3">
    {Icon && <Icon className="w-3.5 h-3.5" aria-hidden="true" />}
    <span className="truncate">{children}</span>
    {right && <span className="ml-auto normal-case tracking-normal font-normal">{right}</span>}
  </div>
);

export const Card: React.FC<React.HTMLAttributes<HTMLDivElement>> = ({ className = "", ...rest }) => (
  <div {...rest} className={`ui-card rounded-2xl border border-line bg-surface ${className}`} />
);

export const EmptyState: React.FC<{ icon?: React.ComponentType<{ className?: string }>; title: string; hint?: string; action?: React.ReactNode }> = ({
  icon: Icon,
  title,
  hint,
  action,
}) => (
  <div className="flex flex-col items-center justify-center text-center gap-2 py-10 px-6">
    {Icon && <Icon className="w-6 h-6 text-fg-3" aria-hidden="true" />}
    <p className="text-sm font-medium text-fg-2">{title}</p>
    {hint && <p className="text-xs text-fg-3 max-w-xs leading-relaxed">{hint}</p>}
    {action}
  </div>
);
