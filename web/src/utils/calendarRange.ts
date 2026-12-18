import type { CalendarEventItem } from "../types";
import { fmtDay, fmtTime } from "./format";

/**
 * Calendar maths. Every day bucket and every hour is computed in the calendar's timezone
 * (`CalendarResponse.timezone`, e.g. Europe/Dublin), never the browser's and never by slicing the
 * ISO string: an event saved as "18:00+01:00" is 17:00 in Dublin, and that is what every screen says.
 */

export interface ExpandedCalendarOccurrence {
  event: CalendarEventItem;
  dayIso: string;
  dayIndex: number;
  totalDays: number;
  isStart: boolean;
  isEnd: boolean;
}

/** Local calendar date of a Date built from local parts (grid cells, anchors). */
export function toIsoDate(d: Date): string {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

/** "YYYY-MM-DD" of an instant as seen in `timeZone` (browser zone when omitted). */
export function dayKeyInZone(d: Date, timeZone?: string): string {
  try {
    return d.toLocaleDateString("en-CA", { timeZone, year: "numeric", month: "2-digit", day: "2-digit" });
  } catch {
    return toIsoDate(d);
  }
}

/** Today's date in the calendar's timezone. */
export function todayInZone(timeZone?: string): string {
  return dayKeyInZone(new Date(), timeZone);
}

export function isAllDayEvent(ev: CalendarEventItem): boolean {
  return (ev.start || "").trim().length === 10;
}

function addDays(ymd: string, n: number): string {
  const [y, m, d] = ymd.slice(0, 10).split("-").map(Number);
  const dt = new Date(Date.UTC(y, (m || 1) - 1, (d || 1) + n));
  return dt.toISOString().slice(0, 10);
}

/** Inclusive first/last calendar day of an event, in the calendar's timezone. */
export function eventDayRange(ev: CalendarEventItem, timeZone?: string): { first: string; last: string } | null {
  const startRaw = (ev.start || "").trim();
  const endRaw = (ev.end || startRaw).trim();
  if (!startRaw) return null;

  if (startRaw.length === 10) {
    // Google Calendar all-day `end` is exclusive (2026-12-19..2026-12-22 means Dec 19, 20, 21).
    const first = startRaw;
    const last = endRaw.length >= 10 ? addDays(endRaw.slice(0, 10), -1) : first;
    return { first, last: last < first ? first : last };
  }

  const startDt = new Date(startRaw);
  if (Number.isNaN(startDt.getTime())) {
    const fallback = startRaw.slice(0, 10);
    return { first: fallback, last: fallback };
  }
  const endDt = new Date(endRaw);
  const endMs = Number.isNaN(endDt.getTime()) ? startDt.getTime() : endDt.getTime();
  // 1 ms back when end > start so an event ending at 00:00 does not bleed into the next day.
  const adjustedEnd = new Date(endMs > startDt.getTime() ? endMs - 1 : startDt.getTime());
  const first = dayKeyInZone(startDt, timeZone);
  const last = dayKeyInZone(adjustedEnd, timeZone);
  return { first, last: last < first ? first : last };
}

/** Expand a single or multi-day event across every inclusive calendar date it spans. */
export function expandEventToDays(ev: CalendarEventItem, timeZone?: string): ExpandedCalendarOccurrence[] {
  const range = eventDayRange(ev, timeZone);
  if (!range) return [];
  const days: string[] = [];
  const MAX_DAYS = 366;
  for (let cur = range.first; cur <= range.last && days.length < MAX_DAYS; cur = addDays(cur, 1)) days.push(cur);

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

/** "17:00" in the calendar's timezone. */
export function eventTime(iso: string, timeZone?: string): string {
  return iso && iso.length > 10 ? fmtTime(iso, timeZone) : "";
}

/** What a day shows for one occurrence: "17:00 – 18:00", "Todo el día", "Desde 17:00 · día 1 de 28"… */
export function formatOccurrenceTime(occ: ExpandedCalendarOccurrence, timeZone?: string): string {
  const { event, dayIndex, totalDays, isStart, isEnd } = occ;
  const allDay = isAllDayEvent(event);

  if (totalDays <= 1) {
    return allDay ? "Todo el día" : `${eventTime(event.start, timeZone)} – ${eventTime(event.end, timeZone)}`;
  }

  const span = `día ${dayIndex} de ${totalDays}`;
  if (allDay) return `Todo el día · ${span}`;
  if (isStart) return `Desde ${eventTime(event.start, timeZone)} · ${span}`;
  if (isEnd) return `Hasta ${eventTime(event.end, timeZone)} · ${span}`;
  return `Todo el día · ${span}`;
}

/** Whole span of an event for the detail card: "mar 15 dic, 17:00 → lun 11 ene, 22:00". */
export function formatFullEventSpan(ev: CalendarEventItem, timeZone?: string): string {
  const range = eventDayRange(ev, timeZone);
  if (!range) return "";
  const allDay = isAllDayEvent(ev);
  if (range.first === range.last) {
    const day = fmtDay(range.first);
    return allDay ? `${day} · todo el día` : `${day} · ${eventTime(ev.start, timeZone)} – ${eventTime(ev.end, timeZone)}`;
  }
  const days = expandEventToDays(ev, timeZone).length;
  if (allDay) return `${fmtDay(range.first)} → ${fmtDay(range.last)} (${days} días)`;
  return `${fmtDay(range.first)}, ${eventTime(ev.start, timeZone)} → ${fmtDay(range.last)}, ${eventTime(ev.end, timeZone)}`;
}

const MINUTES_FMT = new Map<string, Intl.DateTimeFormat>();

/** Minutes since 00:00 of an instant, as seen in `timeZone` (browser zone when omitted). */
export function minutesOfDayInZone(d: Date, timeZone?: string): number {
  const key = timeZone || "";
  let fmt = MINUTES_FMT.get(key);
  if (!fmt) {
    try {
      fmt = new Intl.DateTimeFormat("en-GB", { timeZone, hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
    } catch {
      fmt = new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
    }
    MINUTES_FMT.set(key, fmt);
  }
  let h = 0;
  let m = 0;
  for (const p of fmt.formatToParts(d)) {
    if (p.type === "hour") h = Number(p.value) % 24;
    else if (p.type === "minute") m = Number(p.value);
  }
  return h * 60 + m;
}

/** What one event occupies of one calendar day (minutes from 00:00 in the calendar's timezone). */
export interface EventDaySpan {
  /** All-day, or a multi-day event in the middle of its run: it covers the whole day without blocking a time slot. */
  allDay: boolean;
  startMin: number;
  endMin: number;
  continuesBefore: boolean;
  continuesAfter: boolean;
}

/** The part of `ev` that falls on `dayIso` ("YYYY-MM-DD"), or null when it does not touch that day. */
export function eventSpanOnDay(ev: CalendarEventItem, dayIso: string, timeZone?: string): EventDaySpan | null {
  const range = eventDayRange(ev, timeZone);
  if (!range || dayIso < range.first || dayIso > range.last) return null;
  const continuesBefore = dayIso > range.first;
  const continuesAfter = dayIso < range.last;
  if (isAllDayEvent(ev)) return { allDay: true, startMin: 0, endMin: 1440, continuesBefore, continuesAfter };
  if (continuesBefore && continuesAfter) return { allDay: true, startMin: 0, endMin: 1440, continuesBefore, continuesAfter };

  const startDt = new Date(ev.start);
  const endDt = new Date(ev.end || ev.start);
  const startMin = continuesBefore ? 0 : minutesOfDayInZone(startDt, timeZone);
  let endMin = 1440;
  if (!continuesAfter) {
    const endValid = !Number.isNaN(endDt.getTime());
    if (endValid && dayKeyInZone(endDt, timeZone) > dayIso) endMin = 1440;
    else endMin = endValid ? minutesOfDayInZone(endDt, timeZone) : startMin;
  }
  // Instants (end <= start) still deserve a visible sliver.
  if (endMin <= startMin) endMin = Math.min(1440, startMin + 15);
  return { allDay: false, startMin, endMin, continuesBefore, continuesAfter };
}

/** Each calendar keeps one colour (theme tokens, so every design and theme works). */
export function calendarColor(calName?: string): string {
  if (!calName) return "var(--accent-amber)";
  if (calName.toLowerCase().includes("nuestr")) return "var(--accent-terracotta)";
  return "var(--accent-amber)";
}
