import React, { useEffect, useMemo, useState } from "react";
import { Bell } from "lucide-react";
import type { CalendarEventItem } from "../../types";
import { minutesOfDayInZone, todayInZone } from "../../utils/calendarRange";
import {
  DAY_END,
  DAY_SPAN,
  DAY_START,
  buildDayModel,
  describeDay,
  describeFree,
  describeItem,
  describePin,
  durLabel,
  hm,
  pct,
  type DayModel,
  type TimelineReminder,
} from "./timelineModel";

export type DayTimelineSize = "hero" | "day" | "compact";

export interface DayTimelineProps {
  /** "YYYY-MM-DD" in the calendar's timezone. */
  day: string;
  tz?: string;
  events: CalendarEventItem[];
  reminders?: TimelineReminder[];
  /** hero: protagonist of Hoy · day: Calendario › Día · compact: one thin strip per day (Calendario › Semana). */
  size?: DayTimelineSize;
  selectedEventId?: string | null;
  onSelectEvent?: (ev: CalendarEventItem) => void;
  /** Accessible name; defaults to "Línea de tiempo de hoy / del día…". */
  label?: string;
  /** Hide the sentence under the strip (the host already says it). */
  hideDetail?: boolean;
  className?: string;
}

const TICKS = [7, 10, 13, 16, 19, 22];

/** Minutes of "now" in `tz`, refreshed every 30 s while the day shown is today. */
export function useNowMinutes(tz: string | undefined, active: boolean): number | null {
  const read = () => minutesOfDayInZone(new Date(), tz);
  const [now, setNow] = useState<number>(read);
  useEffect(() => {
    if (!active) return;
    setNow(read());
    const id = window.setInterval(() => setNow(read()), 30_000);
    return () => window.clearInterval(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tz, active]);
  return active ? now : null;
}

/** Model + verdict for a day; shared by the timeline and by hosts that print the headline (Hoy). */
export function useDayModel(args: { day: string; tz?: string; events: CalendarEventItem[]; reminders?: TimelineReminder[] }): {
  model: DayModel;
  isToday: boolean;
} {
  const isToday = args.day === todayInZone(args.tz);
  const nowMin = useNowMinutes(args.tz, isToday);
  const model = useMemo(
    () => buildDayModel({ events: args.events, reminders: args.reminders, dayIso: args.day, tz: args.tz, nowMin }),
    [args.events, args.reminders, args.day, args.tz, nowMin],
  );
  return { model, isToday };
}

type Kind = "free" | "busy" | "pin";
interface Piece {
  key: string;
  kind: Kind;
  s: number;
  node: React.ReactNode;
}

export const DayTimeline: React.FC<DayTimelineProps> = ({
  day,
  tz,
  events,
  reminders,
  size = "hero",
  selectedEventId,
  onSelectEvent,
  label,
  hideDetail,
  className = "",
}) => {
  const { model, isToday } = useDayModel({ day, tz, events, reminders });
  const compact = size === "compact";
  const [hover, setHover] = useState<string | null>(null);
  const [pinned, setPinned] = useState<string | null>(null);

  const desc = useMemo(() => describeDay(model), [model]);

  // Text for every element of the strip, by key.
  const details = useMemo(() => {
    const map = new Map<string, string>();
    for (const it of model.items) map.set(it.key, describeItem(it));
    for (const g of model.free) map.set(g.key, describeFree(g, model.nowMin));
    for (const p of model.pins) map.set(p.key, describePin(p));
    return map;
  }, [model]);

  const shownKey = pinned ?? hover;
  const shown = (shownKey && details.get(shownKey)) || desc.line;
  const nameOfDay = label || (isToday ? "hoy" : day);
  const trackLabel = `Línea de tiempo de ${nameOfDay}, de ${hm(DAY_START)} a ${hm(DAY_END)}. ${desc.line}`;

  const lanes = compact ? 1 : model.lanes;
  const interactive = !compact;

  const bind = (key: string) =>
    interactive
      ? {
          onPointerEnter: (e: React.PointerEvent) => {
            if (e.pointerType !== "touch") setHover(key);
          },
          onPointerLeave: () => setHover((k) => (k === key ? null : k)),
          onFocus: () => setHover(key),
          onBlur: () => setHover((k) => (k === key ? null : k)),
        }
      : {};

  const togglePin = (key: string) => setPinned((k) => (k === key ? null : key));

  const pieces: Piece[] = [];

  for (const g of model.free) {
    const w = pct(g.e) - pct(g.s);
    const text = g.past
      ? w > 9
        ? "Ya pasó"
        : ""
      : w > 20
        ? g.live
          ? g.e >= DAY_END
            ? "Libre el resto del día"
            : `Libre hasta las ${hm(g.e)}`
          : `Libre · ${durLabel(g.e - g.s)}`
        : w > 9
          ? "Libre"
          : "";
    const common = {
      className: `day-tl__free${g.past ? " is-past" : ""}${g.live ? " is-live" : ""}`,
      style: { left: `${pct(g.s)}%`, width: `${w}%` } as React.CSSProperties,
      "data-tl": "free",
    };
    pieces.push({
      key: g.key,
      kind: "free",
      s: g.s,
      node: interactive ? (
        <button
          key={g.key}
          type="button"
          {...common}
          {...bind(g.key)}
          aria-pressed={pinned === g.key}
          aria-label={describeFree(g, model.nowMin)}
          onClick={() => togglePin(g.key)}
        >
          {!compact && text && (
            <span>
              <span className="day-tl__full">{text}</span>
              <span className="day-tl__short">{g.past ? "Ya pasó" : "Libre"}</span>
            </span>
          )}
        </button>
      ) : (
        <span key={g.key} {...common} />
      ),
    });
  }

  for (const it of model.items) {
    const w = Math.max(1.2, pct(it.e) - pct(it.s));
    const wide = w > (size === "day" ? 7 : 11);
    const common = {
      className: `day-tl__busy${it.past ? " is-past" : ""}${it.live ? " is-live" : ""}${selectedEventId === it.event.id ? " is-selected" : ""}`,
      style: {
        left: `${pct(it.s)}%`,
        width: `${Math.min(w, 100 - pct(it.s))}%`,
        "--lane": compact ? 0 : it.lane,
        "--cal": it.color,
      } as React.CSSProperties,
      "data-tl": "busy",
      title: `${it.event.title} · ${hm(it.s)}–${hm(it.e)}`,
    };
    pieces.push({
      key: it.key,
      kind: "busy",
      s: it.s,
      node: interactive ? (
        <button
          key={it.key}
          type="button"
          {...common}
          {...bind(it.key)}
          aria-pressed={pinned === it.key}
          aria-label={`Ocupado de ${hm(it.s)} a ${hm(it.e)}: ${it.event.title}${it.calendar ? `, ${it.calendar}` : ""}`}
          onClick={() => {
            togglePin(it.key);
            onSelectEvent?.(it.event);
          }}
        >
          {wide && <span>{it.event.title}</span>}
        </button>
      ) : (
        <button
          key={it.key}
          type="button"
          {...common}
          tabIndex={-1}
          aria-hidden="true"
          onClick={() => onSelectEvent?.(it.event)}
        />
      ),
    });
  }

  if (interactive) {
    for (const p of model.pins) {
      pieces.push({
        key: p.key,
        kind: "pin",
        s: p.at,
        node: (
          <button
            key={p.key}
            type="button"
            className={`day-tl__pin${p.past ? " is-past" : ""}`}
            style={{ left: `${pct(p.at)}%` }}
            data-tl="pin"
            {...bind(p.key)}
            aria-pressed={pinned === p.key}
            aria-label={`Recordatorio a las ${hm(p.at)}: ${p.title}`}
            onClick={() => togglePin(p.key)}
          >
            <i>
              <Bell aria-hidden="true" />
            </i>
          </button>
        ),
      });
    }
  }
  // Chronological DOM order = reading order = Tab order (free gap, then the event that ends it…).
  pieces.sort((a, b) => a.s - b.s || (a.kind === "free" ? -1 : 1));

  const onKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    if (e.key === "Escape" && pinned) {
      setPinned(null);
      return;
    }
    if (e.key !== "ArrowRight" && e.key !== "ArrowLeft" && e.key !== "Home" && e.key !== "End") return;
    const els = Array.from(e.currentTarget.querySelectorAll<HTMLElement>("[data-tl]"));
    if (!els.length) return;
    const i = els.indexOf(document.activeElement as HTMLElement);
    let next = i;
    if (e.key === "ArrowRight") next = Math.min(els.length - 1, i + 1);
    else if (e.key === "ArrowLeft") next = Math.max(0, i - 1);
    else if (e.key === "Home") next = 0;
    else next = els.length - 1;
    e.preventDefault();
    els[next]?.focus();
  };

  const nowInWindow = model.nowMin !== null && model.nowMin >= DAY_START && model.nowMin <= DAY_END;

  return (
    <div
      className={`day-tl ${className}`}
      data-size={size}
      data-today={isToday ? "" : undefined}
      data-state={desc.state}
      style={{ "--tl-lanes": lanes } as React.CSSProperties}
    >
      {!compact && model.allDay.length > 0 && (
        <ul className="day-tl__allday" aria-label="Todo el día">
          {model.allDay.map((a) => (
            <li key={a.key}>
              <button
                type="button"
                className={`day-tl__chip${selectedEventId === a.event.id ? " is-selected" : ""}`}
                style={{ "--cal": a.color } as React.CSSProperties}
                onClick={() => onSelectEvent?.(a.event)}
              >
                <span className="day-tl__chip-title">{a.event.title}</span>
                <small>{a.note || "todo el día"}</small>
              </button>
            </li>
          ))}
        </ul>
      )}

      <div className="day-tl__stage">
        <div
          className="day-tl__track"
          role={compact ? "img" : "group"}
          aria-label={trackLabel}
          onKeyDown={interactive ? onKeyDown : undefined}
        >
          {TICKS.map((h) => (
            <i key={h} className="day-tl__grid" style={{ left: `${pct(h * 60)}%` }} aria-hidden="true" />
          ))}
          {pieces.map((p) => p.node)}
          {nowInWindow && (
            <i className="day-tl__now" style={{ left: `${pct(model.nowMin as number)}%` }} aria-hidden="true">
              {!compact && <b>{hm(model.nowMin as number)}</b>}
            </i>
          )}
        </div>
        {!compact && (
          <div className="day-tl__axis" aria-hidden="true">
            {TICKS.map((h) => (
              <span key={h} style={{ left: `${((h * 60 - DAY_START) / DAY_SPAN) * 100}%` }}>
                {String(h).padStart(2, "0")}
              </span>
            ))}
            <span className="is-end" style={{ left: "100%" }}>
              24
            </span>
          </div>
        )}
      </div>

      {!compact && !hideDetail && (
        <p className="day-tl__detail" aria-live="polite">
          <span className="day-tl__dot" aria-hidden="true" />
          <span>{shown}</span>
        </p>
      )}
      {!compact && model.outside.length > 0 && (
        <p className="day-tl__note">
          {model.outside.length === 1 ? "1 evento fuera de la franja" : `${model.outside.length} eventos fuera de la franja`} (antes de las {hm(DAY_START)}).
        </p>
      )}
      {!compact && (
        <p className="day-tl__legend" aria-hidden="true">
          <span className="is-busy">Ocupado</span>
          <span className="is-free">Libre</span>
          {isToday && <span className="is-now">Ahora</span>}
          {model.pins.length > 0 && <span className="is-pin">Recordatorio</span>}
        </p>
      )}
    </div>
  );
};

export default DayTimeline;
