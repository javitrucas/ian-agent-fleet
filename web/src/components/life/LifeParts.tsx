import React from "react";
import { MapPin } from "lucide-react";
import { Card as KitCard, SectionLabel } from "../ui/kit";
import { fmtDay, fmtDayTime, fmtNumber, fmtTime } from "../../utils/format";
import { dayKeyInZone } from "../../utils/calendarRange";

/** Piezas pequeñas de la página Hoy: tarjeta con cabecera y acción, cifra, insignias, fila de evento. */

export const MONTHS = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"];

/** "mar 15 dic, 17:00" in the user's timezone (the calendar's), never the browser's. */
export function formatWhen(iso: string, timeZone: string): string {
  if (!iso) return "";
  if (/^\d{4}-\d{2}-\d{2}$/.test(iso)) return `${fmtDay(iso)} · todo el día`;
  const naive = iso.match(/^(\d{4}-\d{2}-\d{2})[T ](\d{2}):(\d{2})(?::\d{2}(?:\.\d+)?)?$/);
  if (naive) {
    // Wall-clock time without offset (e.g. Garmin "start_time_local"): show it as written.
    return `${fmtDay(naive[1])}, ${naive[2]}:${naive[3]}`;
  }
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  try {
    return fmtDayTime(date, timeZone);
  } catch {
    return fmtDayTime(date);
  }
}

/** Just the day of an instant (for "today"/"upcoming" splits), in the user's timezone. */
export function dayOf(iso: string, timeZone: string): string {
  if (!iso) return "";
  if (iso.length === 10) return iso;
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso.slice(0, 10) : dayKeyInZone(d, timeZone);
}

export const HEALTH_LABELS: Record<string, { label: string; unit?: string }> = {
  steps: { label: "Pasos" },
  resting_hr: { label: "FC reposo", unit: "lpm" },
  body_battery_most_recent: { label: "Body Battery" },
  stress_avg: { label: "Estrés medio" },
  sleep_hours: { label: "Sueño", unit: "h" },
  sleep_score: { label: "Calidad sueño" },
  hrv_last_night_avg: { label: "HRV", unit: "ms" },
};

/** Garmin reports "no data" as -1 / 0 for some fields: show "—" instead of a fake number. */
export function healthValue(key: string, v: unknown): string {
  if (typeof v !== "number" || !Number.isFinite(v) || v < 0) return "—";
  if (v === 0 && key !== "steps") return "—";
  if (key === "sleep_hours") return fmtNumber(v, 1);
  return fmtNumber(Math.round(v));
}

/** Tarjeta de la página: `tile` da nombre a la tesela (el CSS de cada diseño la coloca y la colorea). */
export const LifeCard: React.FC<{
  tile: string;
  title: string;
  icon: React.ComponentType<{ className?: string }>;
  action?: { label: string; onClick: () => void };
  className?: string;
  children: React.ReactNode;
}> = ({ tile, title, icon, action, className = "", children }) => (
  <KitCard data-tile={tile} className={`life-tile p-4 flex flex-col gap-3 min-w-0 ${className}`}>
    <header className="life-tile__head flex items-center justify-between gap-2 min-h-[28px]">
      <h2 className="min-w-0 flex-1">
        <SectionLabel icon={icon}>{title}</SectionLabel>
      </h2>
      {action && (
        <button
          type="button"
          onClick={action.onClick}
          className="life-tile__action pressable shrink-0 whitespace-nowrap text-xs font-medium text-accent hover:text-fg rounded-lg px-2 min-h-[32px] -mr-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70"
        >
          {action.label}
        </button>
      )}
    </header>
    {children}
  </KitCard>
);

export const TaskBadge: React.FC<{ label: string; active: boolean }> = ({ label, active }) => (
  <span
    className={`life-badge shrink-0 rounded-full px-2 py-0.5 text-[10.5px] border ${
      active ? "bg-emerald-500/10 border-emerald-400/25 text-ink-emerald" : "bg-fg/[0.04] border-line text-fg-2"
    }`}
  >
    {label}
  </span>
);

/** Tests / CI state: icon-free but always labelled ("Tests ✓"), never colour alone. */
export const CheckBadge: React.FC<{ label: string; status: string }> = ({ label, status }) => {
  const s = status.toLowerCase();
  const ok = ["passed", "pass", "ok", "success", "green"].includes(s);
  const bad = ["failed", "fail", "failure", "error", "red"].includes(s);
  return (
    <span
      className={`life-badge rounded-full px-1.5 py-0.5 border ${
        ok ? "border-emerald-400/25 text-ink-emerald" : bad ? "border-rose-400/30 text-ink-rose" : "border-line text-fg-2"
      }`}
    >
      {label} {ok ? "✓" : bad ? "✗" : "…"}
      <span className="sr-only"> {status}</span>
    </span>
  );
};

export const Stat: React.FC<{ label: string; value: string; unit?: string; big?: boolean }> = ({ label, value, unit, big }) => (
  <div className={`life-stat rounded-xl bg-fg/[0.04] px-2.5 py-2 min-w-0${big ? " life-stat--big" : ""}`}>
    <p className="text-[11px] text-fg-2 truncate">{label}</p>
    <p className={`life-stat__value text-base font-medium tabular-nums ${value === "—" ? "text-fg-3" : "text-fg"}`}>
      {value}
      {unit ? <span className="text-xs text-fg-2"> {unit}</span> : null}
    </p>
  </div>
);

export interface LifeEventLike {
  id: string;
  title: string;
  start: string;
  end: string;
  location?: string;
  calendar_name?: string;
}

export const EventRow: React.FC<{ ev: LifeEventLike; tz: string; today?: boolean; when?: string; past?: boolean; color?: string }> = ({
  ev,
  tz,
  today,
  when: whenOverride,
  past,
  color,
}) => {
  const allDay = ev.start.length === 10;
  const when = whenOverride ?? (today ? (allDay ? "Todo el día" : fmtTime(ev.start, tz)) : formatWhen(ev.start, tz));
  return (
    <div className={`life-event flex items-start justify-between gap-3 text-sm${past ? " is-past" : ""}`}>
      {color && <span className="life-event__dot" style={{ backgroundColor: color }} aria-hidden="true" />}
      <span className="min-w-0 flex-1">
        <span className="block text-fg truncate">{ev.title}</span>
        {ev.location && (
          <span className="flex items-center gap-1 text-[11px] text-fg-2 truncate">
            <MapPin className="w-3 h-3 shrink-0" aria-hidden="true" />
            {ev.location}
          </span>
        )}
      </span>
      <span className="text-[11px] text-fg-2 shrink-0 text-right whitespace-nowrap">
        {when}
        {ev.calendar_name && <span className="block text-[10.5px] text-fg-3">{ev.calendar_name}</span>}
      </span>
    </div>
  );
};
