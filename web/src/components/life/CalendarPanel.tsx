import React, { useMemo, useState } from "react";
import { ChevronLeft, ChevronRight, Clock, MapPin, Plus, ShieldAlert, Trash2 } from "lucide-react";
import type { CalendarEventItem, CalendarResponse } from "../../types";
import { Button, IconButton, SectionLabel, Segmented } from "../ui/kit";
import { fmtDay } from "../../utils/format";
import {
  calendarColor,
  eventDayRange,
  eventTime,
  expandEventToDays,
  formatFullEventSpan,
  formatOccurrenceTime,
  isAllDayEvent,
  toIsoDate,
  todayInZone,
  type ExpandedCalendarOccurrence,
} from "../../utils/calendarRange";
import { DayTimeline } from "./DayTimeline";
import { buildDayModel, durLabel } from "./timelineModel";

/** "viernes, 11 de diciembre" → "Viernes, 11 de diciembre" (CSS `capitalize` daría "11 De Diciembre"). */
function capitalizeFirst(text: string): string {
  return text ? text.charAt(0).toUpperCase() + text.slice(1) : text;
}

export type CalendarViewMode = "day" | "week" | "month" | "year";

export interface CalendarPanelProps {
  loading: boolean;
  data: CalendarResponse | null;
  viewMode: CalendarViewMode;
  anchorDate: Date;
  onChangeView: (view: CalendarViewMode, nextDate?: Date) => void;
  onResolveConfirmation: (id: number, approve: boolean, allowOverlap?: boolean) => void;
  onQuickCreateEvent: (payload: {
    title: string;
    start_iso: string;
    end_iso: string;
    description: string;
    calendar_id: string;
  }) => Promise<void>;
  onAskClaudiaDelete: (ev: CalendarEventItem) => void;
}

const VIEW_OPTIONS = [
  { id: "day", label: "Día" },
  { id: "week", label: "Semana" },
  { id: "month", label: "Mes" },
  { id: "year", label: "Año" },
] as const;

const WEEKDAYS_SHORT = ["L", "M", "X", "J", "V", "S", "D"];
const MONTHS_ES = [
  "Enero",
  "Febrero",
  "Marzo",
  "Abril",
  "Mayo",
  "Junio",
  "Julio",
  "Agosto",
  "Septiembre",
  "Octubre",
  "Noviembre",
  "Diciembre",
];

const FULL_DAY_FMT = new Intl.DateTimeFormat("es-ES", { weekday: "long", day: "numeric", month: "long", year: "numeric" });
const SHORT_DAY_FMT = new Intl.DateTimeFormat("es-ES", { weekday: "long", day: "numeric", month: "long" });
const WEEKDAY_SHORT_FMT = new Intl.DateTimeFormat("es-ES", { weekday: "short" });

const FOCUS = "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70";
const INPUT = `bg-well border border-line rounded-xl px-3 min-h-[38px] text-[13px] text-fg placeholder:text-fg-3 ${FOCUS}`;

/** Month grid: lanes of event bars under each day number. */
const LANES_DESKTOP = 3;
const LANES_MOBILE = 3;

function getMonday(d: Date): Date {
  const copy = new Date(d);
  const diff = (copy.getDay() + 6) % 7;
  copy.setDate(copy.getDate() - diff);
  copy.setHours(0, 0, 0, 0);
  return copy;
}

function tint(color: string, pct: number): string {
  return `color-mix(in srgb, ${color} ${pct}%, transparent)`;
}

interface WeekSegment {
  event: CalendarEventItem;
  col: number;
  span: number;
  lane: number;
  continuesBefore: boolean;
  continuesAfter: boolean;
}

/** Lay out a week's events as continuous bars: one bar per event per week, packed into lanes. */
function layoutWeek(days: string[], events: CalendarEventItem[], tz: string): WeekSegment[] {
  const wStart = days[0];
  const wEnd = days[days.length - 1];
  const raw: Omit<WeekSegment, "lane">[] = [];
  for (const ev of events) {
    const r = eventDayRange(ev, tz);
    if (!r || r.last < wStart || r.first > wEnd) continue;
    const s = r.first < wStart ? wStart : r.first;
    const e = r.last > wEnd ? wEnd : r.last;
    const col = days.indexOf(s);
    const endCol = days.indexOf(e);
    if (col < 0 || endCol < 0) continue;
    raw.push({ event: ev, col, span: endCol - col + 1, continuesBefore: r.first < wStart, continuesAfter: r.last > wEnd });
  }
  raw.sort(
    (a, b) =>
      a.col - b.col ||
      b.span - a.span ||
      Number(isAllDayEvent(b.event)) - Number(isAllDayEvent(a.event)) ||
      Date.parse(a.event.start) - Date.parse(b.event.start),
  );
  const laneEnds: number[] = [];
  return raw.map((seg) => {
    let lane = laneEnds.findIndex((end) => end < seg.col);
    if (lane === -1) {
      lane = laneEnds.length;
      laneEnds.push(-1);
    }
    laneEnds[lane] = seg.col + seg.span - 1;
    return { ...seg, lane };
  });
}

export const CalendarPanel: React.FC<CalendarPanelProps> = ({
  loading,
  data,
  viewMode,
  anchorDate,
  onChangeView,
  onResolveConfirmation,
  onQuickCreateEvent,
  onAskClaudiaDelete,
}) => {
  const tz = data?.timezone || "Europe/Dublin";
  const [selectedDayIso, setSelectedDayIso] = useState<string>(() => toIsoDate(anchorDate));
  const [selectedEvent, setSelectedEvent] = useState<CalendarEventItem | null>(null);
  const [showCreateForm, setShowCreateForm] = useState(false);
  const [newTitle, setNewTitle] = useState("");
  const [newStartTime, setNewStartTime] = useState("10:00");
  const [newEndTime, setNewEndTime] = useState("11:00");
  const [newDesc, setNewDesc] = useState("");
  const [newCalId, setNewCalId] = useState("");
  const [saving, setSaving] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);

  const events = useMemo(() => data?.events || [], [data]);

  const eventsByDay = useMemo(() => {
    const map = new Map<string, ExpandedCalendarOccurrence[]>();
    for (const ev of events) {
      for (const occ of expandEventToDays(ev, tz)) {
        const list = map.get(occ.dayIso) || [];
        list.push(occ);
        map.set(occ.dayIso, list);
      }
    }
    for (const list of map.values()) {
      list.sort(
        (a, b) => Number(isAllDayEvent(b.event)) - Number(isAllDayEvent(a.event)) || Date.parse(a.event.start) - Date.parse(b.event.start),
      );
    }
    return map;
  }, [events, tz]);

  /** Only the weeks the month needs (4–6 rows), each a list of ISO days. */
  const monthWeeks = useMemo(() => {
    const first = new Date(anchorDate.getFullYear(), anchorDate.getMonth(), 1);
    const daysInMonth = new Date(anchorDate.getFullYear(), anchorDate.getMonth() + 1, 0).getDate();
    const startGrid = getMonday(first);
    const offset = (first.getDay() + 6) % 7;
    const weeks = Math.ceil((offset + daysInMonth) / 7);
    return Array.from({ length: weeks }, (_, w) =>
      Array.from({ length: 7 }, (_, i) => {
        const c = new Date(startGrid);
        c.setDate(startGrid.getDate() + w * 7 + i);
        return c;
      }),
    );
  }, [anchorDate]);

  const weekLayouts = useMemo(
    () => monthWeeks.map((week) => layoutWeek(week.map(toIsoDate), events, tz)),
    [monthWeeks, events, tz],
  );

  const weekDays = useMemo(() => {
    const mon = getMonday(anchorDate);
    return Array.from({ length: 7 }, (_, i) => {
      const c = new Date(mon);
      c.setDate(mon.getDate() + i);
      return c;
    });
  }, [anchorDate]);

  /** Minutes busy per day of the week (for the label next to each strip). */
  const weekSummary = useMemo(() => {
    const map = new Map<string, { busy: number }>();
    for (const d of weekDays) {
      const iso = toIsoDate(d);
      map.set(iso, { busy: buildDayModel({ events, dayIso: iso, tz }).busyMin });
    }
    return map;
  }, [weekDays, events, tz]);

  const todayIso = todayInZone(tz);

  const stepPeriod = (delta: number) => {
    const d = new Date(anchorDate);
    if (viewMode === "day") d.setDate(d.getDate() + delta);
    else if (viewMode === "week") d.setDate(d.getDate() + delta * 7);
    else if (viewMode === "month") d.setMonth(d.getMonth() + delta);
    else d.setFullYear(d.getFullYear() + delta);
    setSelectedDayIso(toIsoDate(d));
    onChangeView(viewMode, d);
  };

  const goToday = () => {
    const [y, m, d] = todayIso.split("-").map(Number);
    const now = new Date(y, m - 1, d, 12);
    setSelectedDayIso(todayIso);
    onChangeView(viewMode, now);
  };

  const headingLabel = (() => {
    if (viewMode === "year") return String(anchorDate.getFullYear());
    if (viewMode === "month") return `${MONTHS_ES[anchorDate.getMonth()]} ${anchorDate.getFullYear()}`;
    if (viewMode === "week") {
      const wStart = weekDays[0];
      const wEnd = weekDays[6];
      return `${wStart.getDate()} ${MONTHS_ES[wStart.getMonth()].slice(0, 3).toLowerCase()} – ${wEnd.getDate()} ${MONTHS_ES[wEnd.getMonth()].slice(0, 3).toLowerCase()} ${wEnd.getFullYear()}`;
    }
    return capitalizeFirst(FULL_DAY_FMT.format(anchorDate));
  })();

  const selectedDayEvents = eventsByDay.get(selectedDayIso) || [];

  const selectEvent = (ev: CalendarEventItem, dayIso: string) => {
    setSelectedDayIso(dayIso);
    setSelectedEvent(ev);
  };

  const submitCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newTitle.trim() || saving) return;
    setSaving(true);
    setCreateError(null);
    try {
      await onQuickCreateEvent({
        title: newTitle.trim(),
        start_iso: `${selectedDayIso}T${newStartTime}:00`,
        end_iso: `${selectedDayIso}T${newEndTime}:00`,
        description: newDesc.trim(),
        calendar_id: newCalId || data?.calendars?.[0]?.id || "",
      });
      setNewTitle("");
      setNewDesc("");
      setShowCreateForm(false);
    } catch (err) {
      setCreateError(err instanceof Error ? err.message : "No se pudo crear el evento.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="cal-panel flex flex-col flex-1 min-h-0" aria-busy={loading || undefined}>
      <div className="cal-toolbar px-4 sm:px-6 pt-3 pb-3 flex flex-wrap items-center justify-between gap-2 border-b border-line">
        <div className="flex items-center gap-2">
          <Segmented
            label="Vista del calendario"
            value={viewMode}
            options={VIEW_OPTIONS}
            onChange={(v) => onChangeView(v, anchorDate)}
          />
          <Button variant="primary" icon={Plus} onClick={() => setShowCreateForm((v) => !v)} aria-expanded={showCreateForm}>
            Nuevo
          </Button>
        </div>
        <div className="flex items-center gap-1 ml-auto">
          <Button size="sm" onClick={goToday}>
            Hoy
          </Button>
          <IconButton label="Periodo anterior" onClick={() => stepPeriod(-1)}>
            <ChevronLeft className="w-4 h-4" aria-hidden="true" />
          </IconButton>
          <span className="cal-heading text-[13px] font-medium text-fg min-w-[112px] sm:min-w-[140px] text-center truncate">{headingLabel}</span>
          <IconButton label="Periodo siguiente" onClick={() => stepPeriod(1)}>
            <ChevronRight className="w-4 h-4" aria-hidden="true" />
          </IconButton>
        </div>
      </div>

      {/* Pending confirmation banner */}
      {data?.pending_confirmation && (
        <div className="cal-banner mx-4 sm:mx-6 mt-3 sm:mt-4 rounded-2xl border border-amber-400/30 bg-amber-500/10 p-3.5 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-start gap-2.5 text-xs text-ink-amber">
            <ShieldAlert className="w-4 h-4 text-ink-amber shrink-0 mt-0.5" aria-hidden="true" />
            <span>{data.pending_confirmation.summary_text}</span>
          </div>
          <div className="flex gap-2">
            <Button
              size="sm"
              variant="primary"
              onClick={() =>
                onResolveConfirmation(
                  data.pending_confirmation!.confirmation_id,
                  true,
                  data.pending_confirmation!.action_type === "force_overlap",
                )
              }
            >
              Confirmar
            </Button>
            <Button size="sm" onClick={() => onResolveConfirmation(data.pending_confirmation!.confirmation_id, false, false)}>
              Cancelar
            </Button>
          </div>
        </div>
      )}

      {/* Quick create */}
      {showCreateForm && (
        <form
          onSubmit={submitCreate}
          className="cal-form mx-4 sm:mx-6 mt-3 sm:mt-4 rounded-2xl border border-line bg-surface p-4 grid grid-cols-2 sm:grid-cols-6 gap-2.5"
        >
          <input
            type="text"
            required
            aria-label="Título del evento"
            autoComplete="off"
            placeholder={`Nuevo evento · ${fmtDay(selectedDayIso)}`}
            value={newTitle}
            onChange={(e) => setNewTitle(e.target.value)}
            className={`col-span-2 sm:col-span-3 ${INPUT}`}
          />
          <input
            type="time"
            aria-label="Hora de inicio"
            value={newStartTime}
            onChange={(e) => setNewStartTime(e.target.value)}
            className={`font-mono-tabular ${INPUT}`}
          />
          <input
            type="time"
            aria-label="Hora de fin"
            value={newEndTime}
            onChange={(e) => setNewEndTime(e.target.value)}
            className={`font-mono-tabular ${INPUT}`}
          />
          {data?.calendars && data.calendars.length > 0 && (
            <select
              aria-label="Calendario destino"
              value={newCalId || data.calendars[0].id}
              onChange={(e) => setNewCalId(e.target.value)}
              className={`col-span-2 sm:col-span-1 bg-popover ${INPUT.replace("bg-well ", "")}`}
            >
              {data.calendars.map((c) => (
                <option key={c.id} value={c.id} style={{ backgroundColor: "var(--surface-select)" }}>
                  {c.name}
                </option>
              ))}
            </select>
          )}
          <input
            type="text"
            aria-label="Descripción opcional"
            autoComplete="off"
            placeholder="Nota o descripción (opcional)"
            value={newDesc}
            onChange={(e) => setNewDesc(e.target.value)}
            className={`col-span-2 sm:col-span-4 ${INPUT}`}
          />
          <div className="col-span-2 flex gap-2">
            <Button type="submit" variant="primary" disabled={saving} className="flex-1">
              {saving ? "Guardando…" : "Crear"}
            </Button>
            <Button variant="ghost" onClick={() => setShowCreateForm(false)}>
              Cancelar
            </Button>
          </div>
          {createError && (
            <p role="alert" className="col-span-2 sm:col-span-6 text-xs text-ink-rose">
              {createError}
            </p>
          )}
        </form>
      )}

      {/* Calendar + day agenda */}
      <div className="flex-1 overflow-y-auto p-4 sm:p-6 grid grid-cols-1 lg:grid-cols-[minmax(0,1fr)_260px] content-start items-start gap-4 sm:gap-5 min-h-0">
        <div className="min-w-0 flex flex-col">
          {/* MONTH VIEW */}
          {viewMode === "month" && (
            <div className="cal-month flex flex-col gap-1 sm:gap-1.5">
              <div className="grid grid-cols-7 gap-1 sm:gap-1.5">
                {WEEKDAYS_SHORT.map((w) => (
                  <div key={w} className="text-[11px] font-medium text-fg-3 text-center py-0.5">
                    {w}
                  </div>
                ))}
              </div>
              {monthWeeks.map((week, wIdx) => {
                const days = week.map(toIsoDate);
                const segs = weekLayouts[wIdx];
                const hiddenDesktop = days.map((_, col) =>
                  segs.filter((s) => s.lane >= LANES_DESKTOP && s.col <= col && col < s.col + s.span).length,
                );
                return (
                  <div key={days[0]} className="relative">
                    <div className="grid grid-cols-7 gap-1 sm:gap-1.5">
                      {week.map((cell, col) => {
                        const iso = days[col];
                        const inMonth = cell.getMonth() === anchorDate.getMonth();
                        const isToday = iso === todayIso;
                        const isSelected = iso === selectedDayIso;
                        const dayEvents = eventsByDay.get(iso) || [];
                        return (
                          <button
                            key={iso}
                            type="button"
                            aria-label={`${capitalizeFirst(SHORT_DAY_FMT.format(cell))}${dayEvents.length ? ` · ${dayEvents.length} ${dayEvents.length === 1 ? "evento" : "eventos"}` : ""}`}
                            aria-pressed={isSelected}
                            onClick={() => {
                              setSelectedDayIso(iso);
                              setSelectedEvent(dayEvents[0]?.event || null);
                            }}
                            className={`cal-cell pressable h-[58px] sm:h-[104px] rounded-xl p-1 sm:p-1.5 flex flex-col items-center sm:items-start border ${FOCUS} ${
                              isSelected
                                ? "border-accent/60 bg-accent/10"
                                : isToday
                                  ? "border-accent/30 bg-fg/[0.03]"
                                  : "border-line bg-fg/[0.02] hover:border-line-strong"
                            } ${inMonth ? "" : "opacity-45"}`}
                          >
                            <span
                              className={`text-[11px] font-mono-tabular min-w-[22px] h-[20px] px-1 inline-flex items-center justify-center rounded-md ${
                                isToday ? "bg-accent text-canvas font-bold" : "text-fg-2"
                              }`}
                            >
                              {cell.getDate()}
                            </span>
                          </button>
                        );
                      })}
                    </div>

                    {/* Mobile: thin bars (continuous for multi-day events), day tap opens the agenda */}
                    <div
                      aria-hidden="true"
                      className="sm:hidden pointer-events-none absolute inset-x-0 top-[28px] grid grid-cols-7 gap-x-1 gap-y-[3px]"
                      style={{ gridAutoRows: "4px" }}
                    >
                      {segs
                        .filter((s) => s.lane < LANES_MOBILE)
                        .map((s) => (
                          <span
                            key={`m-${s.event.id}-${s.col}`}
                            className={`${s.continuesBefore ? "" : "ml-2 rounded-l-full"} ${s.continuesAfter ? "" : "mr-2 rounded-r-full"}`}
                            style={{
                              gridColumn: `${s.col + 1} / span ${s.span}`,
                              gridRow: s.lane + 1,
                              backgroundColor: calendarColor(s.event.calendar_name),
                            }}
                          />
                        ))}
                    </div>

                    {/* Desktop: one bar per event and week, spanning the days it covers */}
                    <div
                      className="hidden sm:grid pointer-events-none absolute inset-x-0 top-[30px] grid-cols-7 gap-x-1.5 gap-y-[2px]"
                      style={{ gridAutoRows: "17px" }}
                    >
                      {segs
                        .filter((s) => s.lane < LANES_DESKTOP)
                        .map((s) => {
                          const color = calendarColor(s.event.calendar_name);
                          const timed = !isAllDayEvent(s.event) && !s.continuesBefore && s.span === 1;
                          return (
                            <button
                              key={`d-${s.event.id}-${s.col}`}
                              type="button"
                              title={`${s.event.title} · ${formatFullEventSpan(s.event, tz)}`}
                              onClick={() => selectEvent(s.event, days[s.col])}
                              className={`cal-bar pointer-events-auto min-w-0 flex items-center gap-1 px-1 hover:bg-fg/[0.06] text-[10.5px] leading-none text-fg text-left truncate ${FOCUS} ${
                                s.continuesBefore ? "rounded-l-none" : "ml-1 rounded-l-md"
                              } ${s.continuesAfter ? "rounded-r-none" : "mr-1 rounded-r-md"} ${
                                selectedEvent?.id === s.event.id ? "ring-1 ring-accent/60" : ""
                              }`}
                              style={{
                                gridColumn: `${s.col + 1} / span ${s.span}`,
                                gridRow: s.lane + 1,
                                // Timed events read as a dot + time (light); all-day / multi-day ones as filled bars.
                                backgroundColor: timed ? undefined : tint(color, 26),
                                boxShadow: timed || s.continuesBefore ? undefined : `inset 2px 0 0 ${color}`,
                              }}
                            >
                              {s.continuesBefore && <span className="text-fg-3 shrink-0">←</span>}
                              {timed && <span className="w-1.5 h-1.5 rounded-full shrink-0" style={{ backgroundColor: color }} aria-hidden="true" />}
                              {timed && <span className="font-mono-tabular text-fg-3 shrink-0">{eventTime(s.event.start, tz).replace(/^0/, "")}</span>}
                              <span className="truncate">{s.event.title}</span>
                              {s.continuesAfter && <span className="ml-auto text-fg-3 shrink-0">→</span>}
                            </button>
                          );
                        })}
                      {hiddenDesktop.map((n, col) =>
                        n > 0 ? (
                          <span
                            key={`more-${col}`}
                            className="px-1.5 text-[10px] text-fg-2 leading-[17px] truncate"
                            style={{ gridColumn: `${col + 1} / span 1`, gridRow: LANES_DESKTOP + 1 }}
                          >
                            +{n} más
                          </span>
                        ) : null,
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          )}

          {/* WEEK VIEW: one strip per day (busy / free), and under it the day's events as chips */}
          {viewMode === "week" && (
            <div className="cal-week" role="group" aria-label="Semana con la línea de tiempo de cada día">
              <div className="cal-wk-axis" aria-hidden="true">
                {[7, 10, 13, 16, 19, 22].map((h) => (
                  <span key={h} style={{ left: `${((h - 7) / 17) * 100}%` }}>
                    {String(h).padStart(2, "0")}
                  </span>
                ))}
              </div>
              {weekDays.map((day) => {
                const iso = toIsoDate(day);
                const dayEvs = eventsByDay.get(iso) || [];
                const isSelected = iso === selectedDayIso;
                const isToday = iso === todayIso;
                const summary = weekSummary.get(iso);
                return (
                  <div key={iso} className="cal-wk-row" data-selected={isSelected || undefined} data-today={isToday || undefined}>
                    <button
                      type="button"
                      onClick={() => setSelectedDayIso(iso)}
                      aria-pressed={isSelected}
                      aria-label={`${capitalizeFirst(SHORT_DAY_FMT.format(day))}: ${summary?.busy ? `${durLabel(summary.busy)} ocupado` : "libre"}${dayEvs.length ? `, ${dayEvs.length} ${dayEvs.length === 1 ? "evento" : "eventos"}` : ""}`}
                      className={`cal-wk-day ${FOCUS}`}
                    >
                      <span className="cal-wk-dow">{WEEKDAY_SHORT_FMT.format(day)}</span>
                      <span className={`cal-wk-num font-mono-tabular ${isToday ? "is-today" : ""}`}>{day.getDate()}</span>
                      <span className="cal-wk-busy">{summary?.busy ? `${durLabel(summary.busy)} ocup.` : "libre"}</span>
                    </button>
                    <div className="cal-wk-strip">
                      <DayTimeline
                        day={iso}
                        tz={tz}
                        events={events}
                        size="compact"
                        label={capitalizeFirst(SHORT_DAY_FMT.format(day))}
                        selectedEventId={selectedEvent?.id}
                        onSelectEvent={(ev) => selectEvent(ev, iso)}
                      />
                    </div>
                    <div className="cal-wk-chips">
                      {dayEvs.length === 0 ? (
                        <p className="text-[11px] text-fg-3">Libre</p>
                      ) : (
                        dayEvs.map((occ) => {
                          const color = calendarColor(occ.event.calendar_name);
                          return (
                            <button
                              key={`${occ.event.id}-${occ.dayIso}`}
                              type="button"
                              onClick={() => selectEvent(occ.event, iso)}
                              className={`cal-chip pressable ${selectedEvent?.id === occ.event.id ? "is-selected" : ""} ${FOCUS}`}
                              style={{ "--cal": color } as React.CSSProperties}
                              title={occ.event.title}
                            >
                              <span className="cal-chip__time">
                                {isAllDayEvent(occ.event)
                                  ? "Todo el día"
                                  : occ.totalDays === 1
                                    ? eventTime(occ.event.start, tz)
                                    : occ.isStart
                                      ? `Desde ${eventTime(occ.event.start, tz)}`
                                      : occ.isEnd
                                        ? `Hasta ${eventTime(occ.event.end, tz)}`
                                        : "Todo el día"}
                              </span>
                              <span className="cal-chip__title">{occ.event.title}</span>
                            </button>
                          );
                        })
                      )}
                    </div>
                  </div>
                );
              })}
              <p className="cal-wk-legend" aria-hidden="true">
                <span className="is-busy">Ocupado</span>
                <span className="is-free">Libre</span>
                <span className="is-now">Ahora</span>
              </p>
            </div>
          )}

          {/* DAY VIEW */}
          {viewMode === "day" && (
            <div className="space-y-2.5">
              <DayTimeline
                day={toIsoDate(anchorDate)}
                tz={tz}
                events={events}
                size="day"
                label={capitalizeFirst(SHORT_DAY_FMT.format(anchorDate))}
                selectedEventId={selectedEvent?.id}
                onSelectEvent={(ev) => selectEvent(ev, toIsoDate(anchorDate))}
                className="cal-day-tl mb-4"
              />
              {(eventsByDay.get(toIsoDate(anchorDate)) || []).length === 0 ? (
                <div className="rounded-2xl border border-dashed border-line p-8 text-center text-sm text-fg-2">
                  Nada en el calendario este día. Pulsa «Nuevo» para añadir algo.
                </div>
              ) : (
                (eventsByDay.get(toIsoDate(anchorDate)) || []).map((occ) => (
                  <button
                    key={`${occ.event.id}-${occ.dayIso}`}
                    type="button"
                    onClick={() => selectEvent(occ.event, occ.dayIso)}
                    className={`cal-day-card pressable w-full text-left rounded-2xl border p-4 flex items-start justify-between gap-3 ${FOCUS} ${
                      selectedEvent?.id === occ.event.id ? "border-accent/50 bg-accent/10" : "border-line bg-surface hover:border-line-strong"
                    }`}
                  >
                    <div className="space-y-1 min-w-0">
                      <div className="flex items-center gap-2">
                        <span
                          aria-hidden="true"
                          className="w-2 h-2 rounded-full shrink-0"
                          style={{ backgroundColor: calendarColor(occ.event.calendar_name) }}
                        />
                        <span className="text-sm font-semibold text-fg truncate">{occ.event.title}</span>
                      </div>
                      <div className="text-xs text-fg-2 flex items-center gap-1.5">
                        <Clock className="w-3.5 h-3.5" aria-hidden="true" />
                        {formatOccurrenceTime(occ, tz)}
                      </div>
                      {occ.event.location && (
                        <div className="text-xs text-fg-2 flex items-center gap-1">
                          <MapPin className="w-3 h-3" aria-hidden="true" /> {occ.event.location}
                        </div>
                      )}
                    </div>
                    <span className="text-[11px] px-2 py-0.5 rounded-full bg-fg/[0.05] text-fg-2 shrink-0">
                      {occ.event.calendar_name || "Calendario"}
                    </span>
                  </button>
                ))
              )}
            </div>
          )}

          {/* YEAR VIEW */}
          {viewMode === "year" && (
            <div className="grid grid-cols-2 sm:grid-cols-3 gap-3">
              {MONTHS_ES.map((mName, mIdx) => {
                const y = anchorDate.getFullYear();
                const first = new Date(y, mIdx, 1);
                const daysInMonth = new Date(y, mIdx + 1, 0).getDate();
                const startOffset = (first.getDay() + 6) % 7;
                return (
                  <button
                    key={mName}
                    type="button"
                    onClick={() => onChangeView("month", new Date(y, mIdx, 1))}
                    className={`cal-year-month pressable rounded-2xl border border-line bg-surface p-3 text-left hover:border-accent/40 ${FOCUS}`}
                  >
                    <div className="text-xs font-semibold text-fg mb-2">{mName}</div>
                    <div className="grid grid-cols-7 gap-0.5 text-[9px] text-center">
                      {Array.from({ length: startOffset }).map((_, k) => (
                        <span key={`e-${k}`} />
                      ))}
                      {Array.from({ length: daysInMonth }, (_, dIdx) => {
                        const dayNum = dIdx + 1;
                        const iso = `${y}-${String(mIdx + 1).padStart(2, "0")}-${String(dayNum).padStart(2, "0")}`;
                        const count = (eventsByDay.get(iso) || []).length;
                        return (
                          <span
                            key={iso}
                            className={`rounded py-0.5 font-mono-tabular ${
                              iso === todayIso
                                ? "bg-accent text-canvas font-bold"
                                : count >= 3
                                  ? "bg-accent/45 text-fg font-semibold"
                                  : count > 0
                                    ? "bg-accent/20 text-fg"
                                    : "text-fg-3"
                            }`}
                          >
                            {dayNum}
                          </span>
                        );
                      })}
                    </div>
                  </button>
                );
              })}
            </div>
          )}
        </div>

        {/* Selected day + selected event */}
        <section aria-label="Eventos del día" className="cal-side rounded-2xl border border-line bg-surface p-4 flex flex-col gap-3">
          <div className="pb-2.5 border-b border-line">
            <SectionLabel>Eventos del día</SectionLabel>
            <p className="font-display text-base font-semibold text-fg mt-1">
              {capitalizeFirst(SHORT_DAY_FMT.format(new Date(`${selectedDayIso}T12:00:00`)))}
            </p>
          </div>

          <div className="space-y-2">
            {selectedDayEvents.length === 0 ? (
              <p className="rounded-xl border border-dashed border-line px-3 py-5 text-center text-xs text-fg-2">Día despejado.</p>
            ) : (
              selectedDayEvents.map((occ) => {
                const startMs = Date.parse(occ.event.start);
                const endMs = Date.parse(occ.event.end);
                const mins = Number.isFinite(startMs) && Number.isFinite(endMs) ? Math.round((endMs - startMs) / 60000) : 0;
                const durLabel =
                  mins > 0 && mins < 1440 && occ.totalDays === 1
                    ? mins >= 60
                      ? `${Math.floor(mins / 60)} h${mins % 60 ? ` ${mins % 60} min` : ""}`
                      : `${mins} min`
                    : null;
                return (
                  <button
                    key={`${occ.event.id}-${occ.dayIso}`}
                    type="button"
                    onClick={() => setSelectedEvent(occ.event)}
                    className={`cal-side-event pressable w-full text-left rounded-xl p-2.5 border text-xs ${FOCUS} ${
                      selectedEvent?.id === occ.event.id ? "border-accent/55 bg-accent/10" : "border-line bg-fg/[0.02] hover:border-line-strong"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-[11px] text-fg-2 flex items-center gap-1.5 min-w-0">
                        <span
                          aria-hidden="true"
                          className="w-2 h-2 rounded-full shrink-0"
                          style={{ backgroundColor: calendarColor(occ.event.calendar_name) }}
                        />
                        <span className="truncate">{formatOccurrenceTime(occ, tz)}</span>
                      </span>
                      {durLabel && <span className="font-mono-tabular text-[10px] px-1.5 py-0.5 rounded bg-fg/[0.05] text-fg-2 shrink-0">{durLabel}</span>}
                    </div>
                    <div className="font-medium text-fg mt-1 leading-snug">{occ.event.title}</div>
                    {occ.event.calendar_name && <div className="text-[10.5px] text-fg-3 mt-0.5">{occ.event.calendar_name}</div>}
                  </button>
                );
              })
            )}
          </div>

          {selectedEvent && (
            <div className="border-t border-line pt-3 space-y-2.5">
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0">
                  <SectionLabel>Detalle</SectionLabel>
                  <h4 className="text-sm font-semibold text-fg mt-1 leading-snug">{selectedEvent.title}</h4>
                </div>
                <Button
                  size="sm"
                  variant="danger"
                  icon={Trash2}
                  onClick={() => onAskClaudiaDelete(selectedEvent)}
                  title="Pedir a Ian que lo borre (te pedirá confirmación)"
                  className="shrink-0"
                >
                  Borrar
                </Button>
              </div>
              <div className="rounded-xl bg-well border border-line px-3 py-2 space-y-1.5 text-xs">
                <p className="text-fg flex items-start gap-1.5">
                  <Clock className="w-3.5 h-3.5 shrink-0 mt-px text-fg-2" aria-hidden="true" />
                  <span>{formatFullEventSpan(selectedEvent, tz)}</span>
                </p>
                {selectedEvent.calendar_name && (
                  <p className="text-fg-2 flex items-center gap-1.5">
                    <span
                      aria-hidden="true"
                      className="w-2 h-2 mx-[3px] rounded-full shrink-0"
                      style={{ backgroundColor: calendarColor(selectedEvent.calendar_name) }}
                    />
                    {selectedEvent.calendar_name}
                  </p>
                )}
                {selectedEvent.location && (
                  <p className="text-fg-2 flex items-center gap-1.5">
                    <MapPin className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
                    <span>{selectedEvent.location}</span>
                  </p>
                )}
              </div>
              {selectedEvent.description && (
                <p className="text-xs text-fg-2 whitespace-pre-wrap leading-relaxed">{selectedEvent.description}</p>
              )}
            </div>
          )}
        </section>
      </div>
    </div>
  );
};
