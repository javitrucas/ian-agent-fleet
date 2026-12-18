import React, { useMemo } from "react";
import { Calendar, CalendarCheck2, Clock, Hourglass } from "lucide-react";
import type { CalendarEventItem } from "../../types";
import { DayTimeline, useDayModel } from "./DayTimeline";
import { describeDay, type TimelineReminder } from "./timelineModel";

/**
 * «Lo primero» de Hoy: el veredicto del día en grande («Libre hasta las 19:00») y, debajo, la línea de
 * tiempo del día como protagonista. Es la primera tesela de la página en los tres diseños.
 */
export const TodayNow: React.FC<{
  day: string;
  tz: string;
  events: CalendarEventItem[];
  reminders?: TimelineReminder[];
  eyebrow?: string;
  onOpenCalendar: () => void;
}> = ({ day, tz, events, reminders, eyebrow, onOpenCalendar }) => {
  const { model } = useDayModel({ day, tz, events, reminders });
  const desc = useMemo(() => describeDay(model), [model]);
  const Icon = desc.state === "busy" ? Hourglass : desc.state === "done" ? CalendarCheck2 : Clock;

  return (
    <section data-tile="now" data-state={desc.state} aria-labelledby="life-now-title" className="life-tile life-now ui-card rounded-2xl border border-line bg-surface p-4 sm:p-5 min-w-0 flex flex-col gap-4">
      <div className="life-now__top flex items-start justify-between gap-3">
        <p className="life-now__eyebrow text-xs text-fg-2 min-w-0 flex items-center gap-1.5">
          <Icon className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
          <span className="truncate">{eyebrow || "Ahora"}</span>
        </p>
        <button
          type="button"
          onClick={onOpenCalendar}
          className="life-tile__action pressable shrink-0 inline-flex items-center gap-1.5 whitespace-nowrap text-xs font-medium text-accent hover:text-fg rounded-lg px-2 min-h-[32px] -mr-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70"
        >
          <Calendar className="w-3.5 h-3.5" aria-hidden="true" />
          Abrir calendario
        </button>
      </div>
      <div className="min-w-0">
        <h2 id="life-now-title" className="life-now__title font-display text-3xl sm:text-4xl font-semibold text-fg leading-[1.05]">
          {desc.headline}
        </h2>
        <p className="life-now__sub text-sm sm:text-base text-fg-2 mt-1.5">{desc.sub}</p>
      </div>
      <DayTimeline day={day} tz={tz} events={events} reminders={reminders} size="hero" label="hoy" />
    </section>
  );
};
