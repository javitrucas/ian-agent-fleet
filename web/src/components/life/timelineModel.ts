import type { CalendarEventItem } from "../../types";
import { calendarColor, dayKeyInZone, eventSpanOnDay, minutesOfDayInZone } from "../../utils/calendarRange";

/**
 * Modelo de la línea de tiempo de un día: ocupado, libre, ahora. Lógica pura (sin React) para poder
 * probarla con casos extremos: muchos eventos solapados, todo el día, varios días, eventos fuera de la franja…
 *
 * Todas las horas son minutos desde las 00:00 en la zona del calendario, nunca la del navegador.
 */

export const DAY_START = 7 * 60;
export const DAY_END = 24 * 60;
export const DAY_SPAN = DAY_END - DAY_START;
/** Más carriles que esto no caben a la vista: los que sobran comparten el último y siguen siendo accesibles. */
export const MAX_LANES = 3;

export interface TimelineReminder {
  id: string | number;
  title: string;
  due_at: string;
}

export interface TimelineItem {
  key: string;
  event: CalendarEventItem;
  /** Real start/end in minutes (may fall outside the 07–24 window). */
  s: number;
  e: number;
  lane: number;
  color: string;
  calendar: string;
  continuesBefore: boolean;
  continuesAfter: boolean;
  /** Entirely before `now`. */
  past: boolean;
  /** `now` falls inside it. */
  live: boolean;
  /** Other timed events that overlap it. */
  overlaps: string[];
}

export interface TimelineAllDay {
  key: string;
  event: CalendarEventItem;
  color: string;
  calendar: string;
  /** "día 3 de 28" for events that span several days. */
  note: string;
}

export interface TimelineFree {
  key: string;
  s: number;
  e: number;
  past: boolean;
  /** `now` falls inside it. */
  live: boolean;
}

export interface TimelinePin {
  key: string;
  at: number;
  title: string;
  past: boolean;
}

export interface DayModel {
  dayIso: string;
  items: TimelineItem[];
  allDay: TimelineAllDay[];
  free: TimelineFree[];
  pins: TimelinePin[];
  lanes: number;
  /** Minutes with at least one timed event inside the 07–24 window. */
  busyMin: number;
  freeMin: number;
  /** Timed events that fall completely outside the window (e.g. 05:30). */
  outside: CalendarEventItem[];
  nowMin: number | null;
}

export interface BuildArgs {
  events: CalendarEventItem[];
  reminders?: TimelineReminder[];
  dayIso: string;
  tz?: string;
  /** Minutes of "now" in `tz` when `dayIso` is today; null otherwise. */
  nowMin?: number | null;
}

const clampWin = (m: number) => Math.min(DAY_END, Math.max(DAY_START, m));

export function pct(m: number): number {
  return ((clampWin(m) - DAY_START) / DAY_SPAN) * 100;
}

export function hm(min: number): string {
  const m = Math.round(min);
  const h = Math.floor(m / 60) % 25;
  return `${String(h).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
}

/** "7 h 8 min", "45 min", "2 h". */
export function durLabel(min: number): string {
  const m = Math.max(0, Math.round(min));
  if (m >= 60) return `${Math.floor(m / 60)} h${m % 60 ? ` ${m % 60} min` : ""}`;
  return `${m} min`;
}

/** Union of intervals, sorted and merged. */
function mergeIntervals(list: Array<[number, number]>): Array<[number, number]> {
  const sorted = list.filter(([s, e]) => e > s).sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  const out: Array<[number, number]> = [];
  for (const [s, e] of sorted) {
    const last = out[out.length - 1];
    if (last && s <= last[1]) last[1] = Math.max(last[1], e);
    else out.push([s, e]);
  }
  return out;
}

export function buildDayModel({ events, reminders = [], dayIso, tz, nowMin = null }: BuildArgs): DayModel {
  const timed: TimelineItem[] = [];
  const allDay: TimelineAllDay[] = [];
  const outside: CalendarEventItem[] = [];

  events.forEach((ev, idx) => {
    const span = eventSpanOnDay(ev, dayIso, tz);
    if (!span) return;
    const color = calendarColor(ev.calendar_name);
    const calendar = ev.calendar_name || "";
    if (span.allDay) {
      const range = eventSpanDays(ev, dayIso, tz);
      allDay.push({ key: `ad-${ev.id}-${idx}`, event: ev, color, calendar, note: range });
      return;
    }
    if (span.endMin <= DAY_START || span.startMin >= DAY_END) {
      outside.push(ev);
      return;
    }
    timed.push({
      key: `ev-${ev.id}-${idx}`,
      event: ev,
      s: span.startMin,
      e: span.endMin,
      lane: 0,
      color,
      calendar,
      continuesBefore: span.continuesBefore,
      continuesAfter: span.continuesAfter,
      past: nowMin !== null && span.endMin <= nowMin,
      live: nowMin !== null && span.startMin <= nowMin && nowMin < span.endMin,
      overlaps: [],
    });
  });

  timed.sort((a, b) => a.s - b.s || a.e - b.e);

  // Lanes: first lane whose last event already ended; beyond MAX_LANES they share the last one.
  const laneEnd: number[] = [];
  for (const it of timed) {
    let lane = laneEnd.findIndex((end) => end <= it.s);
    if (lane === -1) {
      lane = laneEnd.length;
      laneEnd.push(0);
    }
    laneEnd[lane] = it.e;
    it.lane = Math.min(lane, MAX_LANES - 1);
  }
  const lanes = Math.min(MAX_LANES, Math.max(1, laneEnd.length));
  for (const a of timed) {
    a.overlaps = timed.filter((b) => b !== a && b.s < a.e && a.s < b.e).map((b) => b.event.title);
  }

  const busy = mergeIntervals(timed.map((t) => [clampWin(t.s), clampWin(t.e)] as [number, number]));
  const busyMin = busy.reduce((acc, [s, e]) => acc + (e - s), 0);

  const freeRaw: Array<[number, number]> = [];
  let cur = DAY_START;
  for (const [s, e] of busy) {
    if (s > cur) freeRaw.push([cur, s]);
    cur = Math.max(cur, e);
  }
  if (cur < DAY_END) freeRaw.push([cur, DAY_END]);

  // Today: split every free gap at "now" so what has passed fades out.
  const free: TimelineFree[] = [];
  for (const [s, e] of freeRaw) {
    if (nowMin !== null && nowMin > s && nowMin < e) {
      free.push({ key: `fr-${s}-past`, s, e: nowMin, past: true, live: false });
      free.push({ key: `fr-${nowMin}`, s: nowMin, e, past: false, live: true });
    } else {
      free.push({ key: `fr-${s}`, s, e, past: nowMin !== null && e <= nowMin, live: nowMin !== null && s <= nowMin && nowMin < e });
    }
  }

  const pins: TimelinePin[] = [];
  for (const r of reminders) {
    const d = new Date(r.due_at);
    if (Number.isNaN(d.getTime()) || dayKeyInZone(d, tz) !== dayIso) continue;
    const at = minutesOfDayInZone(d, tz);
    if (at < DAY_START || at > DAY_END) continue;
    pins.push({ key: `rm-${r.id}`, at, title: r.title, past: nowMin !== null && at < nowMin });
  }
  pins.sort((a, b) => a.at - b.at);

  return { dayIso, items: timed, allDay, free, pins, lanes, busyMin, freeMin: DAY_SPAN - busyMin, outside, nowMin };
}

/** "día 3 de 28" when an all-day / multi-day event spans several days; "" otherwise. */
function eventSpanDays(ev: CalendarEventItem, dayIso: string, tz?: string): string {
  const first = new Date(ev.start);
  if (ev.start.length === 10 || Number.isNaN(first.getTime())) {
    const a = ev.start.slice(0, 10);
    const b = (ev.end || ev.start).slice(0, 10);
    if (ev.start.length === 10) {
      const total = Math.max(1, Math.round((Date.parse(`${b}T00:00:00Z`) - Date.parse(`${a}T00:00:00Z`)) / 86400000));
      const idx = Math.round((Date.parse(`${dayIso}T00:00:00Z`) - Date.parse(`${a}T00:00:00Z`)) / 86400000) + 1;
      return total > 1 ? `día ${idx} de ${total}` : "";
    }
    return "";
  }
  const startKey = dayKeyInZone(first, tz);
  const endDt = new Date(ev.end || ev.start);
  const endKey = Number.isNaN(endDt.getTime()) ? startKey : dayKeyInZone(new Date(endDt.getTime() - 1), tz);
  const total = Math.round((Date.parse(`${endKey}T00:00:00Z`) - Date.parse(`${startKey}T00:00:00Z`)) / 86400000) + 1;
  const idx = Math.round((Date.parse(`${dayIso}T00:00:00Z`) - Date.parse(`${startKey}T00:00:00Z`)) / 86400000) + 1;
  return total > 1 ? `día ${idx} de ${total}` : "";
}

export interface DayDescription {
  state: "free" | "busy" | "done" | "empty" | "plain";
  /** "Libre hasta las 19:00" / "Ocupado hasta las 18:00" / "Nada más por hoy". */
  headline: string;
  /** "Cena con Marta · dentro de 1 h 42 min". */
  sub: string;
  /** One sentence for the detail line under the strip. */
  line: string;
}

const titleOf = (ev: CalendarEventItem) => ev.title || "Sin título";

/** What to say about a day: a verdict for today ("libre hasta…"), a tally for any other day. */
export function describeDay(model: DayModel): DayDescription {
  const { items, nowMin, busyMin, freeMin } = model;

  if (nowMin === null) {
    if (items.length === 0) {
      return {
        state: "empty",
        headline: "Día libre",
        sub: model.allDay.length ? model.allDay.map((a) => titleOf(a.event)).join(" · ") : "Nada con hora en la agenda.",
        line: model.allDay.length ? "Sin eventos con hora." : "Día libre.",
      };
    }
    const first = items[0];
    return {
      state: "plain",
      headline: `${durLabel(busyMin)} ocupado`,
      sub: `${titleOf(first.event)} a las ${hm(first.s)}`,
      line: `${durLabel(busyMin)} ocupado · ${durLabel(freeMin)} libre entre las ${hm(DAY_START)} y las ${hm(DAY_END)}.`,
    };
  }

  const live = items.filter((i) => i.live);
  if (live.length) {
    // Ocupado hasta que acaba el último de los que están en curso (y los que se encadenan sin hueco).
    let until = Math.max(...live.map((i) => i.e));
    let grew = true;
    while (grew) {
      grew = false;
      for (const i of items) {
        if (i.s <= until && i.e > until) {
          until = i.e;
          grew = true;
        }
      }
    }
    const next = items.find((i) => i.s >= until);
    const names = live.length > 2 ? `${live.slice(0, 2).map((i) => titleOf(i.event)).join(" + ")} y ${live.length - 2} más` : live.map((i) => titleOf(i.event)).join(" + ");
    return {
      state: "busy",
      headline: `Ocupado hasta las ${hm(until)}`,
      sub: `${names}${next ? ` · luego ${titleOf(next.event)} a las ${hm(next.s)}` : ""}`,
      line: `Ahora, ${hm(nowMin)}: ocupado hasta las ${hm(until)}${next ? ` y libre hasta las ${hm(next.s)}` : ", y después libre"}.`,
    };
  }

  const next = items.find((i) => i.s > nowMin);
  if (next) {
    const gap = next.s - nowMin;
    return {
      state: "free",
      headline: `Libre hasta las ${hm(next.s)}`,
      sub: `${titleOf(next.event)} · dentro de ${durLabel(gap)}`,
      line: `Ahora, ${hm(nowMin)}: libre hasta las ${hm(next.s)} (${durLabel(gap)}).`,
    };
  }

  if (items.length === 0) {
    return {
      state: "empty",
      headline: "Hoy, libre",
      sub: model.allDay.length ? model.allDay.map((a) => titleOf(a.event)).join(" · ") : "Sin eventos con hora en tu agenda.",
      line: `Ahora, ${hm(nowMin)}: sin eventos con hora hoy.`,
    };
  }
  return {
    state: "done",
    headline: "Nada más por hoy",
    sub: "Lo que quede de día es tuyo.",
    line: `Ahora, ${hm(nowMin)}: no te queda nada hoy.`,
  };
}

/** Detail sentence for one element of the strip (hover / focus / tap). */
export function describeItem(it: TimelineItem): string {
  const where = it.event.location ? ` · ${it.event.location}` : "";
  const cal = it.calendar ? ` · ${it.calendar}` : "";
  const cont = `${it.continuesBefore ? " (viene de ayer)" : ""}${it.continuesAfter ? " (sigue mañana)" : ""}`;
  const clash = it.overlaps.length ? ` · se solapa con ${it.overlaps.slice(0, 3).join(", ")}${it.overlaps.length > 3 ? ` y ${it.overlaps.length - 3} más` : ""}` : "";
  return `${titleOf(it.event)} · ocupado de ${hm(it.s)} a ${hm(it.e)} (${durLabel(it.e - it.s)})${cont}${cal}${where}${clash}`;
}

export function describeFree(g: TimelineFree, nowMin: number | null): string {
  const base = `${g.past ? "Ya pasó" : "Libre"} de ${hm(g.s)} a ${hm(g.e)} · ${durLabel(g.e - g.s)}`;
  return !g.past && nowMin !== null && g.s === nowMin ? `${base} desde ahora` : base;
}

export function describePin(p: TimelinePin): string {
  return `${hm(p.at)} · recordatorio: ${p.title}`;
}
