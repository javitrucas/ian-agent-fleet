import React, { useMemo, useState } from "react";
import {
  Calendar as CalendarIcon,
  ChevronLeft,
  ChevronRight,
  Clock,
  MapPin,
  Plus,
  RefreshCw,
  ShieldAlert,
  Trash2,
  X,
} from "lucide-react";
import type { CalendarEventItem, CalendarResponse } from "../types";
import { DrawerShell } from "./uiMotion";
import {
  expandEventToDays,
  formatFullEventSpan,
  formatOccurrenceTime,
  toIsoDate,
  type ExpandedCalendarOccurrence,
} from "../utils/calendarRange";

/** "viernes, 11 de diciembre" → "Viernes, 11 de diciembre" (CSS `capitalize` daría "11 De Diciembre"). */
function capitalizeFirst(text: string): string {
  return text ? text.charAt(0).toUpperCase() + text.slice(1) : text;
}

export type CalendarViewMode = "day" | "week" | "month" | "year";

interface CalendarDrawerProps {
  open: boolean;
  loading: boolean;
  data: CalendarResponse | null;
  viewMode: CalendarViewMode;
  anchorDate: Date;
  onChangeView: (view: CalendarViewMode, nextDate?: Date) => void;
  onClose: () => void;
  onRefresh: () => void;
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

const FULL_DAY_FMT = new Intl.DateTimeFormat("es-ES", {
  weekday: "long",
  day: "numeric",
  month: "long",
  year: "numeric",
});
const SHORT_DAY_FMT = new Intl.DateTimeFormat("es-ES", {
  weekday: "long",
  day: "numeric",
  month: "long",
});
const WEEKDAY_SHORT_FMT = new Intl.DateTimeFormat("es-ES", { weekday: "short" });

function getMonday(d: Date): Date {
  const copy = new Date(d);
  const diff = (copy.getDay() + 6) % 7;
  copy.setDate(copy.getDate() - diff);
  copy.setHours(0, 0, 0, 0);
  return copy;
}

function calendarColor(calName?: string): string {
  if (!calName) return "#38BDF8";
  if (calName.toLowerCase().includes("nuestra")) return "#60A5FA";
  return "#34D399";
}

export const CalendarDrawer: React.FC<CalendarDrawerProps> = ({
  open,
  loading,
  data,
  viewMode,
  anchorDate,
  onChangeView,
  onClose,
  onRefresh,
  onResolveConfirmation,
  onQuickCreateEvent,
  onAskClaudiaDelete,
}) => {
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

  const eventsByDay = useMemo(() => {
    const map = new Map<string, ExpandedCalendarOccurrence[]>();
    for (const ev of data?.events || []) {
      for (const occ of expandEventToDays(ev)) {
        const list = map.get(occ.dayIso) || [];
        list.push(occ);
        map.set(occ.dayIso, list);
      }
    }
    return map;
  }, [data]);

  const monthCells = useMemo(() => {
    const first = new Date(anchorDate.getFullYear(), anchorDate.getMonth(), 1);
    const startGrid = getMonday(first);
    const cells: Date[] = [];
    for (let i = 0; i < 42; i++) {
      const c = new Date(startGrid);
      c.setDate(startGrid.getDate() + i);
      cells.push(c);
    }
    return cells;
  }, [anchorDate]);

  const weekDays = useMemo(() => {
    const mon = getMonday(anchorDate);
    return Array.from({ length: 7 }, (_, i) => {
      const c = new Date(mon);
      c.setDate(mon.getDate() + i);
      return c;
    });
  }, [anchorDate]);

  const todayIso = toIsoDate(new Date());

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
    const now = new Date();
    setSelectedDayIso(toIsoDate(now));
    onChangeView(viewMode, now);
  };

  const headingLabel = (() => {
    if (viewMode === "year") return String(anchorDate.getFullYear());
    if (viewMode === "month") return `${MONTHS_ES[anchorDate.getMonth()]} ${anchorDate.getFullYear()}`;
    if (viewMode === "week") {
      const wStart = weekDays[0];
      const wEnd = weekDays[6];
      return `${wStart.getDate()} ${MONTHS_ES[wStart.getMonth()].slice(0, 3)} - ${wEnd.getDate()} ${MONTHS_ES[wEnd.getMonth()].slice(0, 3)} ${wEnd.getFullYear()}`;
    }
    return capitalizeFirst(FULL_DAY_FMT.format(anchorDate));
  })();

  const selectedDayEvents = eventsByDay.get(selectedDayIso) || [];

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
    <DrawerShell open={open} onClose={onClose} labelledBy="calendar-drawer-title" maxWidthClass="max-w-5xl">
      {/* Header */}
      {/* Header */}
      <div className="px-4 sm:px-6 py-3.5 sm:py-4 border-b border-white/10 space-y-3">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2.5 sm:gap-3 min-w-0">
            <div className="w-8 h-8 rounded-xl bg-sky-500/15 border border-sky-400/30 flex items-center justify-center text-sky-300 shrink-0">
              <CalendarIcon className="w-4 h-4" aria-hidden="true" />
            </div>
            <div className="min-w-0">
              <h2 id="calendar-drawer-title" className="font-display text-base sm:text-lg font-semibold text-white truncate">
                Calendario · Claudia
              </h2>
              <p className="text-[11px] sm:text-xs text-slate-400 truncate">
                {data?.mode === "mock" ? "Simulador" : "Google Calendar"} · {data?.timezone || "Europe/Dublin"}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-1 shrink-0">
            <button
              type="button"
              onClick={() => setShowCreateForm((v) => !v)}
              aria-expanded={showCreateForm}
              className="pressable min-h-[38px] px-3 py-1.5 rounded-xl bg-sky-500/20 border border-sky-400/35 text-sky-200 text-xs flex items-center gap-1 hover:bg-sky-500/30 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-400/70"
            >
              <Plus className="w-3.5 h-3.5" aria-hidden="true" />
              <span>Nuevo</span>
            </button>
            <button
              type="button"
              onClick={onRefresh}
              aria-label="Actualizar calendario"
              className="pressable min-w-[40px] min-h-[40px] flex items-center justify-center rounded-lg text-slate-400 hover:text-white hover:bg-white/5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-400/70"
              title="Actualizar"
            >
              <RefreshCw className={`w-4 h-4 ${loading ? "animate-spin" : ""}`} aria-hidden="true" />
            </button>
            <button
              type="button"
              onClick={onClose}
              aria-label="Cerrar calendario"
              className="pressable min-w-[40px] min-h-[40px] flex items-center justify-center rounded-lg text-slate-400 hover:text-white hover:bg-white/5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-400/70"
              title="Cerrar (Esc)"
            >
              <X className="w-4 h-4" aria-hidden="true" />
            </button>
          </div>
        </div>

        {/* View switcher + Navigation */}
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="glass-pill rounded-xl p-0.5 flex text-xs" role="group" aria-label="Vista del calendario">
            {(
              [
                { id: "day", label: "Día" },
                { id: "week", label: "Semana" },
                { id: "month", label: "Mes" },
                { id: "year", label: "Año" },
              ] as const
            ).map((v) => (
              <button
                key={v.id}
                type="button"
                aria-pressed={viewMode === v.id}
                onClick={() => onChangeView(v.id, anchorDate)}
                className={`pressable min-h-[34px] px-2.5 py-1 rounded-lg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-400/70 ${
                  viewMode === v.id ? "bg-sky-500/25 text-white font-medium" : "text-slate-400 hover:text-white"
                }`}
              >
                {v.label}
              </button>
            ))}
          </div>

          <div className="flex items-center gap-1 ml-auto">
            <button
              type="button"
              onClick={goToday}
              className="pressable glass-pill min-h-[34px] px-2.5 py-1 rounded-lg text-xs text-slate-200 hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-400/70"
            >
              Hoy
            </button>
            <button
              type="button"
              onClick={() => stepPeriod(-1)}
              aria-label="Periodo anterior"
              className="pressable min-w-[36px] min-h-[36px] flex items-center justify-center rounded-lg text-slate-400 hover:text-white hover:bg-white/5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-400/70"
            >
              <ChevronLeft className="w-4 h-4" aria-hidden="true" />
            </button>
            <span className="text-xs font-medium text-slate-200 min-w-[106px] sm:min-w-[130px] text-center truncate">
              {headingLabel}
            </span>
            <button
              type="button"
              onClick={() => stepPeriod(1)}
              aria-label="Periodo siguiente"
              className="pressable min-w-[36px] min-h-[36px] flex items-center justify-center rounded-lg text-slate-400 hover:text-white hover:bg-white/5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-400/70"
            >
              <ChevronRight className="w-4 h-4" aria-hidden="true" />
            </button>
          </div>
        </div>
      </div>

      {/* Pending confirmation banner */}
      {data?.pending_confirmation && (
        <div className="mx-4 sm:mx-6 mt-3 sm:mt-4 rounded-2xl border border-amber-400/30 bg-amber-500/10 p-3.5 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-start gap-2.5 text-xs text-amber-100">
            <ShieldAlert className="w-4 h-4 text-amber-300 shrink-0 mt-0.5" aria-hidden="true" />
            <span>{data.pending_confirmation.summary_text}</span>
          </div>
          <div className="flex gap-2">
            <button
              type="button"
              onClick={() =>
                onResolveConfirmation(
                  data.pending_confirmation!.confirmation_id,
                  true,
                  data.pending_confirmation!.action_type === "force_overlap",
                )
              }
              className="pressable px-3 py-1.5 rounded-lg bg-emerald-500/20 border border-emerald-400/40 text-emerald-200 text-xs focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-400/70"
            >
              Confirmar
            </button>
            <button
              type="button"
              onClick={() => onResolveConfirmation(data.pending_confirmation!.confirmation_id, false, false)}
              className="pressable px-3 py-1.5 rounded-lg bg-white/5 border border-white/10 text-slate-300 text-xs focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-400/70"
            >
              Cancelar
            </button>
          </div>
        </div>
      )}

      {/* Quick Create Event Form */}
      {showCreateForm && (
        <form onSubmit={submitCreate} className="mx-4 sm:mx-6 mt-3 sm:mt-4 glass-pill rounded-2xl p-4 grid grid-cols-1 sm:grid-cols-6 gap-2.5">
          <input
            type="text"
            required
            aria-label="Título del evento"
            autoComplete="off"
            placeholder={`Título del evento (${selectedDayIso})…`}
            value={newTitle}
            onChange={(e) => setNewTitle(e.target.value)}
            className="sm:col-span-2 bg-white/5 border border-white/10 rounded-xl px-3 py-1.5 text-xs text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-400/70"
          />
          <input
            type="time"
            aria-label="Hora de inicio"
            value={newStartTime}
            onChange={(e) => setNewStartTime(e.target.value)}
            className="bg-white/5 border border-white/10 rounded-xl px-2.5 py-1.5 text-xs text-white font-mono-tabular focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-400/70"
          />
          <input
            type="time"
            aria-label="Hora de fin"
            value={newEndTime}
            onChange={(e) => setNewEndTime(e.target.value)}
            className="bg-white/5 border border-white/10 rounded-xl px-2.5 py-1.5 text-xs text-white font-mono-tabular focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-400/70"
          />
          {data?.calendars && data.calendars.length > 0 && (
            <select
              aria-label="Calendario destino"
              value={newCalId || data.calendars[0].id}
              onChange={(e) => setNewCalId(e.target.value)}
              style={{ backgroundColor: "var(--surface-select)" }}
              className="border border-white/10 rounded-xl px-2.5 py-1.5 text-xs text-slate-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-400/70"
            >
              {data.calendars.map((c) => (
                <option key={c.id} value={c.id} style={{ backgroundColor: "var(--surface-select)" }}>
                  {c.name}
                </option>
              ))}
            </select>
          )}
          {createError && (
            <p role="alert" className="sm:col-span-6 text-xs text-rose-300">
              {createError}
            </p>
          )}
          <div className="flex gap-2">
            <button
              type="submit"
              disabled={saving}
              className="pressable flex-1 px-3 py-1.5 rounded-xl bg-sky-500/25 border border-sky-400/40 text-sky-100 text-xs font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-400/70"
            >
              {saving ? "Guardando…" : "Crear"}
            </button>
            <button
              type="button"
              onClick={() => setShowCreateForm(false)}
              className="pressable px-2.5 py-1.5 rounded-xl bg-white/5 text-slate-400 hover:text-white text-xs focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-400/70"
            >
              Cerrar
            </button>
          </div>
          <input
            type="text"
            aria-label="Descripción opcional"
            autoComplete="off"
            placeholder="Nota o descripción opcional…"
            value={newDesc}
            onChange={(e) => setNewDesc(e.target.value)}
            className="sm:col-span-6 bg-white/5 border border-white/10 rounded-xl px-3 py-1.5 text-xs text-slate-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-400/70"
          />
        </form>
      )}

      {/* Main calendar canvas + side event/day inspector */}
      <div className="flex-1 overflow-y-auto p-4 sm:p-6 grid grid-cols-1 lg:grid-cols-[minmax(0,1fr)_250px] gap-5 min-h-0">
        <div className="min-w-0 flex flex-col">
          {/* MONTH VIEW */}
          {viewMode === "month" && (
            <div className="flex flex-col">
              <div className="grid grid-cols-7 gap-1 mb-1">
                {WEEKDAYS_SHORT.map((w) => (
                  <div key={w} className="text-[11px] font-medium text-slate-400 text-center py-1">
                    {w}
                  </div>
                ))}
              </div>
              <div className="grid grid-cols-7 gap-1 sm:gap-1.5">
                {monthCells.map((cell) => {
                  const iso = toIsoDate(cell);
                  const inMonth = cell.getMonth() === anchorDate.getMonth();
                  const isToday = iso === todayIso;
                  const isSelected = iso === selectedDayIso;
                  const dayEvents = eventsByDay.get(iso) || [];

                  return (
                    <button
                      key={iso}
                      type="button"
                      onClick={() => {
                        setSelectedDayIso(iso);
                        setSelectedEvent(dayEvents[0]?.event || null);
                      }}
                      className={`pressable min-h-[48px] sm:min-h-[74px] rounded-xl p-1 sm:p-1.5 text-center sm:text-left flex flex-col items-center sm:items-stretch justify-between sm:justify-start gap-1 border focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-400/70 ${
                        isSelected
                          ? "border-sky-400/60 bg-sky-500/12"
                          : isToday
                            ? "border-cyan-400/35 bg-cyan-500/5"
                            : "border-white/8 bg-white/[0.02] hover:border-white/20"
                      } ${inMonth ? "" : "opacity-45"}`}
                    >
                      <span
                        className={`text-[11px] font-mono-tabular px-1.5 py-0.5 rounded-md w-fit ${
                          isToday ? "bg-sky-500 text-slate-950 font-bold" : "text-slate-300"
                        }`}
                      >
                        {cell.getDate()}
                      </span>

                      {/* Mobile: clean event dots so 7 columns stay spacious and legible */}
                      {dayEvents.length > 0 && (
                        <div className="flex sm:hidden items-center justify-center gap-0.5 pb-0.5">
                          {dayEvents.slice(0, 3).map((occ) => (
                            <span
                              key={`${occ.event.id}-${occ.dayIso}-dot`}
                              className="w-1.5 h-1.5 rounded-full shrink-0"
                              style={{ backgroundColor: calendarColor(occ.event.calendar_name) }}
                            />
                          ))}
                          {dayEvents.length > 3 && (
                            <span className="text-[8px] font-mono text-slate-400">+</span>
                          )}
                        </div>
                      )}

                      {/* Desktop: compact event title pills */}
                      <div className="hidden sm:block space-y-0.5 w-full overflow-hidden">
                        {dayEvents.slice(0, 2).map((occ) => (
                          <div
                            key={`${occ.event.id}-${occ.dayIso}`}
                            className="text-[10px] px-1.5 py-0.5 rounded truncate text-slate-100"
                            style={{
                              backgroundColor: `${calendarColor(occ.event.calendar_name)}24`,
                              borderLeft: `2px solid ${calendarColor(occ.event.calendar_name)}`,
                            }}
                          >
                            {occ.totalDays > 1 ? `${occ.event.title} (${occ.dayIndex}/${occ.totalDays})` : occ.event.title}
                          </div>
                        ))}
                        {dayEvents.length > 2 && (
                          <span className="text-[9px] text-slate-400 pl-1">+{dayEvents.length - 2} más</span>
                        )}
                      </div>
                    </button>
                  );
                })}
              </div>
            </div>
          )}

          {/* WEEK VIEW */}
          {viewMode === "week" && (
            <div className="grid grid-cols-1 sm:grid-cols-7 gap-2">
              {weekDays.map((day) => {
                const iso = toIsoDate(day);
                const dayEvs = eventsByDay.get(iso) || [];
                const isSelected = iso === selectedDayIso;
                const isToday = iso === todayIso;
                return (
                  <div
                    key={iso}
                    className={`rounded-2xl p-2.5 border min-h-[240px] flex flex-col gap-2 transition-colors duration-150 ${
                      isSelected
                        ? "border-sky-400/60 bg-sky-500/10"
                        : "border-white/10 bg-white/[0.02] hover:border-white/20"
                    }`}
                  >
                    <button
                      type="button"
                      onClick={() => setSelectedDayIso(iso)}
                      className="flex items-center justify-between border-b border-white/10 pb-1.5 w-full text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-400/70 rounded"
                    >
                      <span className="text-[11px] uppercase text-slate-400">
                        {WEEKDAY_SHORT_FMT.format(day)}
                      </span>
                      <span
                        className={`text-xs font-mono-tabular px-1.5 py-0.5 rounded ${
                          isToday ? "bg-sky-500 text-slate-950 font-bold" : "text-slate-200"
                        }`}
                      >
                        {day.getDate()}
                      </span>
                    </button>
                    <div className="space-y-1.5">
                      {dayEvs.length === 0 ? (
                        <p className="text-[10px] text-slate-400">Libre</p>
                      ) : (
                        dayEvs.map((occ) => (
                          <button
                            key={`${occ.event.id}-${occ.dayIso}`}
                            type="button"
                            onClick={() => {
                              setSelectedDayIso(iso);
                              setSelectedEvent(occ.event);
                            }}
                            className="pressable w-full text-left p-1.5 rounded-lg text-[11px] text-slate-100 hover:brightness-110 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-400/70"
                            style={{
                              backgroundColor: `${calendarColor(occ.event.calendar_name)}22`,
                              borderLeft: `2px solid ${calendarColor(occ.event.calendar_name)}`,
                            }}
                          >
                            <div className="font-mono-tabular text-[9.5px] text-slate-300 whitespace-nowrap overflow-hidden text-ellipsis">
                              {formatOccurrenceTime(occ).split(" - ")[0]}
                            </div>
                            <div className="font-medium leading-snug line-clamp-2 break-words" title={occ.event.title}>
                              {occ.event.title}
                            </div>
                          </button>
                        ))
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          )}

          {/* DAY VIEW */}
          {viewMode === "day" && (
            <div className="space-y-2.5">
              {(eventsByDay.get(toIsoDate(anchorDate)) || []).length === 0 ? (
                <div className="glass-pill rounded-2xl p-8 text-center text-sm text-slate-400">
                  Sin eventos para este día. Pulsa «Nuevo» para agendar algo.
                </div>
              ) : (
                (eventsByDay.get(toIsoDate(anchorDate)) || []).map((occ) => (
                  <button
                    key={`${occ.event.id}-${occ.dayIso}`}
                    type="button"
                    onClick={() => setSelectedEvent(occ.event)}
                    className={`pressable w-full text-left glass-pill rounded-2xl p-4 flex items-start justify-between gap-3 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-400/70 ${
                      selectedEvent?.id === occ.event.id ? "border-sky-400/50 bg-sky-500/10" : "hover:border-white/20"
                    }`}
                  >
                    <div className="space-y-1 min-w-0">
                      <div className="flex items-center gap-2">
                        <span
                          aria-hidden="true"
                          className="w-2 h-2 rounded-full shrink-0"
                          style={{ backgroundColor: calendarColor(occ.event.calendar_name) }}
                        />
                        <span className="text-sm font-semibold text-white truncate">{occ.event.title}</span>
                      </div>
                      <div className="text-xs font-mono-tabular text-sky-300 flex items-center gap-1.5">
                        <Clock className="w-3.5 h-3.5" aria-hidden="true" />
                        {formatOccurrenceTime(occ)}
                      </div>
                      {occ.event.location && (
                        <div className="text-xs text-slate-400 flex items-center gap-1">
                          <MapPin className="w-3 h-3" aria-hidden="true" /> {occ.event.location}
                        </div>
                      )}
                    </div>
                    <span className="text-[11px] px-2 py-0.5 rounded-full bg-white/5 text-slate-300 shrink-0">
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
                    className="pressable glass-pill rounded-2xl p-3 text-left hover:border-sky-400/40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-400/70"
                  >
                    <div className="text-xs font-semibold text-slate-200 mb-2">{mName}</div>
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
                              count >= 3
                                ? "bg-sky-500 text-white font-bold"
                                : count > 0
                                  ? "bg-sky-500/25 text-sky-200 font-medium"
                                  : "text-slate-400"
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

        {/* Right Detail Panel: Selected Day & Selected Event */}
        <div className="glass-pill rounded-2xl p-4 flex flex-col gap-4 h-fit">
          <div className="flex items-start justify-between gap-2 pb-2.5 border-b border-white/10">
            <div>
              <h3 className="text-[10.5px] uppercase tracking-wider text-slate-400">Agenda del día</h3>
              <p className="font-display text-base font-semibold text-white mt-0.5">
                {capitalizeFirst(SHORT_DAY_FMT.format(new Date(`${selectedDayIso}T12:00:00`)))}
              </p>
            </div>
            <button
              type="button"
              onClick={() => setShowCreateForm(true)}
              className="pressable shrink-0 whitespace-nowrap text-[11px] px-2.5 py-1 rounded-full bg-sky-500/15 border border-sky-400/30 text-sky-200 hover:bg-sky-500/25 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-400/70"
            >
              + Añadir
            </button>
          </div>

          <div className="space-y-2 max-h-64 overflow-y-auto pr-0.5">
            {selectedDayEvents.length === 0 ? (
              <div className="rounded-xl border border-dashed border-white/10 px-3 py-5 text-center">
                <p className="text-xs text-slate-400">Día despejado · sin eventos programados.</p>
              </div>
            ) : (
              selectedDayEvents.map((occ) => {
                const startMs = Date.parse(occ.event.start);
                const endMs = Date.parse(occ.event.end);
                const mins = Number.isFinite(startMs) && Number.isFinite(endMs) ? Math.round((endMs - startMs) / 60000) : 0;
                const durLabel =
                  mins > 0 && mins < 1440
                    ? mins >= 60
                      ? `${Math.floor(mins / 60)}h${mins % 60 ? ` ${mins % 60}m` : ""}`
                      : `${mins}m`
                    : null;
                return (
                  <button
                    key={`${occ.event.id}-${occ.dayIso}`}
                    type="button"
                    onClick={() => setSelectedEvent(occ.event)}
                    className={`pressable w-full text-left rounded-xl p-2.5 border text-xs focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-400/70 ${
                      selectedEvent?.id === occ.event.id
                        ? "border-sky-400/55 bg-sky-500/15"
                        : "border-white/10 bg-white/[0.02] hover:border-white/25"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono-tabular text-[11px] text-sky-300 flex items-center gap-1.5">
                        <span
                          aria-hidden="true"
                          className="w-2 h-2 rounded-full shrink-0"
                          style={{ backgroundColor: calendarColor(occ.event.calendar_name) }}
                        />
                        {formatOccurrenceTime(occ)}
                      </span>
                      {durLabel && (
                        <span className="font-mono-tabular text-[10px] px-1.5 py-0.5 rounded bg-white/[0.05] text-slate-400">
                          {durLabel}
                        </span>
                      )}
                    </div>
                    <div className="font-medium text-white mt-1 leading-snug">{occ.event.title}</div>
                    {occ.event.calendar_name && <div className="text-[10px] text-slate-400 mt-0.5">{occ.event.calendar_name}</div>}
                  </button>
                );
              })
            )}
          </div>

          {selectedEvent && (
            <div className="border-t border-white/10 pt-3.5 space-y-2.5">
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0">
                  <span className="text-[10px] uppercase tracking-wider text-slate-400">Detalle del evento</span>
                  <h4 className="text-sm font-semibold text-white mt-0.5 leading-snug">{selectedEvent.title}</h4>
                </div>
                <button
                  type="button"
                  onClick={() => onAskClaudiaDelete(selectedEvent)}
                  className="pressable shrink-0 inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-rose-500/15 hover:bg-rose-500/25 border border-rose-400/30 text-rose-200 text-[11px] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-400/70"
                  title="Solicitar eliminación con confirmación"
                >
                  <Trash2 className="w-3 h-3" aria-hidden="true" /> Borrar
                </button>
              </div>
              <div className="rounded-xl bg-white/[0.025] border border-white/8 px-3 py-2 space-y-1.5 text-xs">
                <p className="font-mono-tabular text-sky-300 flex items-center gap-1.5">
                  <Clock className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
                  <span>{formatFullEventSpan(selectedEvent)} · {selectedEvent.calendar_name}</span>
                </p>
                {selectedEvent.location && (
                  <p className="text-slate-300 flex items-center gap-1.5">
                    <MapPin className="w-3.5 h-3.5 shrink-0 text-slate-400" aria-hidden="true" />
                    <span>{selectedEvent.location}</span>
                  </p>
                )}
              </div>
              {selectedEvent.description && (
                <p className="text-xs text-slate-300 whitespace-pre-wrap leading-relaxed bg-white/[0.02] rounded-xl p-2.5 border border-white/8">
                  {selectedEvent.description}
                </p>
              )}
            </div>
          )}
        </div>
      </div>
    </DrawerShell>
  );
};
