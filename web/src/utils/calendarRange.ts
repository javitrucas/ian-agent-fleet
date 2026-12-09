import type { CalendarEventItem } from "../types";

export interface ExpandedCalendarOccurrence {
  event: CalendarEventItem;
  dayIso: string;
  dayIndex: number;
  totalDays: number;
  isStart: boolean;
  isEnd: boolean;
}

export function toIsoDate(d: Date): string {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

function parseYmdAtNoon(ymd: string): Date {
  const [y, m, d] = ymd.slice(0, 10).split("-").map(Number);
  return new Date(y, (m || 1) - 1, d || 1, 12, 0, 0, 0);
}

/**
 * Expand a single or multi-day event across every inclusive calendar date it spans.
 * Handles Google Calendar's exclusive `end` date for all-day events and midnight boundaries for timed events.
 */
export function expandEventToDays(ev: CalendarEventItem): ExpandedCalendarOccurrence[] {
  const startRaw = (ev.start || "").trim();
  const endRaw = (ev.end || startRaw).trim();
  if (!startRaw) return [];

  const isAllDay = startRaw.length === 10;
  let firstDay: Date;
  let lastDay: Date;

  if (isAllDay) {
    firstDay = parseYmdAtNoon(startRaw);
    const parsedEnd = parseYmdAtNoon(endRaw);
    // Google Calendar all-day `end` is exclusive (e.g. 2026-12-19..2026-12-22 means Dec 19, 20, 21)
    parsedEnd.setDate(parsedEnd.getDate() - 1);
    lastDay = parsedEnd < firstDay ? firstDay : parsedEnd;
  } else {
    const startDt = new Date(startRaw);
    const endDt = new Date(endRaw);
    if (Number.isNaN(startDt.getTime())) {
      const fallback = startRaw.slice(0, 10);
      return [{ event: ev, dayIso: fallback, dayIndex: 1, totalDays: 1, isStart: true, isEnd: true }];
    }
    firstDay = parseYmdAtNoon(toIsoDate(startDt));
    const endMs = Number.isNaN(endDt.getTime()) ? startDt.getTime() : endDt.getTime();
    // Subtract 1ms when end > start so ending cleanly at 00:00 doesn't bleed into the next day
    const adjustedEnd = new Date(endMs > startDt.getTime() ? endMs - 1 : startDt.getTime());
    lastDay = parseYmdAtNoon(toIsoDate(adjustedEnd));
    if (lastDay < firstDay) lastDay = firstDay;
  }

  const days: string[] = [];
  const cursor = new Date(firstDay);
  const MAX_DAYS = 366;
  while (cursor <= lastDay && days.length < MAX_DAYS) {
    days.push(toIsoDate(cursor));
    cursor.setDate(cursor.getDate() + 1);
  }

  const total = days.length;
  return days.map((dayIso, idx) => ({
    event: ev,
    dayIso,
    dayIndex: idx + 1,
    totalDays: total,
    isStart: idx === 0,
    isEnd: idx === total - 1,
  }));
}

export function formatOccurrenceTime(occ: ExpandedCalendarOccurrence): string {
  const { event, dayIndex, totalDays, isStart, isEnd } = occ;
  const isAllDay = event.start.length === 10;

  if (totalDays <= 1) {
    return isAllDay ? "Todo el día" : `${event.start.slice(11, 16)} - ${event.end.slice(11, 16)}`;
  }

  const spanBadge = `Día ${dayIndex}/${totalDays}`;
  if (isAllDay) return `Todo el día · ${spanBadge}`;
  if (isStart) return `Desde ${event.start.slice(11, 16)} · ${spanBadge}`;
  if (isEnd) return `Hasta ${event.end.slice(11, 16)} · ${spanBadge}`;
  return `Todo el día · ${spanBadge}`;
}

export function formatFullEventSpan(ev: CalendarEventItem): string {
  const occs = expandEventToDays(ev);
  if (occs.length <= 1) {
    return ev.start.length === 10 ? "Todo el día" : `${ev.start.slice(11, 16)} - ${ev.end.slice(11, 16)}`;
  }
  const firstIso = occs[0].dayIso;
  const lastIso = occs[occs.length - 1].dayIso;
  if (ev.start.length === 10) {
    return `${firstIso} -> ${lastIso} (${occs.length} días)`;
  }
  return `${firstIso} ${ev.start.slice(11, 16)} -> ${lastIso} ${ev.end.slice(11, 16)}`;
}
