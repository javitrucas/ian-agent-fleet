import React, { Suspense, lazy, useCallback, useEffect, useMemo, useState } from "react";
import {
  Activity,
  Bell,
  BookOpen,
  Calendar,
  CalendarClock,
  CloudSun,
  ExternalLink,
  GitBranch,
  Handshake,
  Heart,
  Loader2,
  MapPin,
  RefreshCw,
  ShieldCheck,
  Wallet,
  Wrench,
} from "lucide-react";
import type { LifeSeries } from "./life/LifeCharts";
import type { CalendarEventItem, CalendarResponse } from "../types";
import { Button, IconButton } from "../components/ui/kit";
import { TodayNow } from "../components/life/TodayNow";
import { CheckBadge, EventRow, HEALTH_LABELS, LifeCard as Card, MONTHS, Stat, TaskBadge, formatWhen, healthValue } from "../components/life/LifeParts";
import { calendarColor, eventSpanOnDay, expandEventToDays, eventDayRange, formatOccurrenceTime, isAllDayEvent, minutesOfDayInZone, todayInZone } from "../utils/calendarRange";
import { useDocumentThemeKey } from "../hooks/useDocumentTheme";
import { fmtDay, fmtMoney, fmtNumber, plural } from "../utils/format";
import { statusLabel as workshopStatus } from "../utils/workshop";
import { fetchServerLocation, getClientLocation, pushLocation, type ServerLocation } from "../utils/clientLocation";

const LifeCharts = lazy(() => import("./life/LifeCharts"));

interface TallerTask {
  id: string;
  title: string;
  status: string;
  status_label?: string;
  branch?: string;
  pr_url?: string;
  pr_number?: number;
  test_status?: string;
  ci_status?: string;
  updated_at?: string;
  active?: boolean;
}

interface LifeEvent {
  id: string;
  title: string;
  start: string;
  end: string;
  location?: string;
  calendar_name?: string;
}

interface LifeOverview {
  now: { iso: string; date: string; weekday: string; timezone: string };
  agenda?: { events: LifeEvent[] };
  reminders?: { items: Array<{ id: number; title: string; due_at: string; notes?: string }> };
  health?: {
    date?: string;
    stats?: Record<string, number>;
    activities?: Array<{
      id?: number;
      name?: string;
      sport_type?: string;
      start_time_local?: string;
      duration_min?: number;
      distance_km?: number;
      calories?: number;
      avg_hr?: number;
      label?: string;
    }>;
  };
  weather?: {
    location: string;
    current: { temperature_c?: number; condition?: string; apparent_temperature_c?: number; wind_kmh?: number };
    daily: Array<{ date: string; condition?: string; temp_min_c?: number; temp_max_c?: number; precipitation_prob_max_pct?: number }>;
  };
  finance?: {
    month: string;
    spent_eur?: number;
    income_eur?: number;
    savings_eur?: number;
    savings_rate_pct?: number;
    top_categories?: Array<{ group: string; total_eur: number; percentage: number }>;
  };
  notes?: { items: Array<{ path: string; title: string; updated: string; summary?: string }> };
  approvals?: { items: Array<{ id: number; summary: string; created_at: string }> };
  taller?: { tasks: TallerTask[]; active: number };
  schedules?: {
    items: Array<{ id: string; name: string; agent_name?: string; description?: string; next_run_local?: string; next_run_local_iso?: string }>;
  };
}

interface Commitment {
  id: number;
  kind: "promesa_ian" | "promesa_usuario" | "esperando" | string;
  text: string;
  counterparty?: string;
  due_at?: string | null;
  status?: string;
}

interface LifePageProps {
  onOpenDrawer: (kind: "calendar" | "notes" | "finances" | "notifications" | "schedules" | "workshop") => void;
  onOpenNote?: (path: string) => void;
}

const COMMITMENT_KIND: Record<string, string> = {
  promesa_ian: "Te lo prometió Ian",
  promesa_usuario: "Lo prometiste tú",
  esperando: "Esperando respuesta",
};

/** Overview endpoint + today's agenda (full day, past events included) + open commitments, each on its own. */
export const LifePage: React.FC<LifePageProps> = ({ onOpenDrawer, onOpenNote }) => {
  const [data, setData] = useState<LifeOverview | null>(null);
  const [series, setSeries] = useState<LifeSeries | null>(null);
  const [calToday, setCalToday] = useState<CalendarResponse | null>(null);
  const [commitments, setCommitments] = useState<Commitment[]>([]);
  const [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState(false);
  const [location, setLocation] = useState<ServerLocation | null>(null);
  const [locating, setLocating] = useState(false);
  const [locateFailed, setLocateFailed] = useState(false);
  const design = useDocumentThemeKey().split(":")[0];
  const modern = design === "vision" || design === "juguete";

  useEffect(() => {
    fetchServerLocation().then(setLocation);
  }, []);

  const load = useCallback(async () => {
    setLoading(true);
    setFailed(false);
    // Charts load on their own: slow sources (Garmin, Sheets) never hold the summary back.
    fetch("/api/life/series")
      .then((r) => (r.ok ? (r.json() as Promise<LifeSeries>) : null))
      .then((s) => s && setSeries(s))
      .catch(() => undefined);
    fetch("/api/commitments")
      .then((r) => (r.ok ? r.json() : null))
      .then((j) => setCommitments(Array.isArray(j?.commitments) ? (j.commitments as Commitment[]) : []))
      .catch(() => setCommitments([]));
    try {
      const res = await fetch("/api/life/overview");
      if (!res.ok) throw new Error(String(res.status));
      const overview = (await res.json()) as LifeOverview;
      setData(overview);
      // The overview only lists what is still ahead; the timeline needs the whole day (what already happened too).
      // A wide window (yesterday..tomorrow, UTC) so the calendar's own timezone decides which day each event belongs to.
      const d = overview.now.date;
      const shift = (n: number) => new Date(Date.parse(`${d}T12:00:00Z`) + n * 86400000).toISOString().slice(0, 10);
      fetch(`/api/calendar?start=${encodeURIComponent(`${shift(-1)}T00:00:00Z`)}&end=${encodeURIComponent(`${shift(1)}T23:59:59Z`)}&max_results=100`)
        .then((r) => (r.ok ? (r.json() as Promise<CalendarResponse>) : null))
        .then((c) => setCalToday(c && Array.isArray(c.events) ? c : null))
        .catch(() => setCalToday(null));
    } catch {
      setFailed(true);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const handleUseMyLocation = useCallback(async () => {
    setLocating(true);
    setLocateFailed(false);
    // Explicit user gesture: this is where the browser may ask for permission.
    const pos = await getClientLocation(10000);
    const saved = pos ? await pushLocation(pos) : null;
    if (saved) {
      setLocation(saved);
      load();
    } else {
      setLocateFailed(true);
    }
    setLocating(false);
  }, [load]);

  // One timezone for the whole page: the calendar's (events are bucketed by it), else the user's.
  const tz = calToday?.timezone || data?.now.timezone || Intl.DateTimeFormat().resolvedOptions().timeZone;
  const todayKey = todayInZone(tz);
  const overviewEvents = useMemo<CalendarEventItem[]>(
    () => (data?.agenda?.events || []).map((e) => ({ id: e.id, title: e.title, start: e.start, end: e.end, location: e.location, calendar_name: e.calendar_name })),
    [data],
  );
  // Today's timeline events: the full-day calendar answer when it came, else what the overview knows.
  const dayEvents = calToday?.events ?? overviewEvents;
  const nowMin = minutesOfDayInZone(new Date(), tz);
  const todayEvents = useMemo(
    () =>
      dayEvents
        .filter((e) => eventSpanOnDay(e, todayKey, tz))
        .sort(
          (a, b) =>
            Number(isAllDayEvent(b) || eventSpanOnDay(b, todayKey, tz)?.allDay === true) - Number(isAllDayEvent(a) || eventSpanOnDay(a, todayKey, tz)?.allDay === true) ||
            Date.parse(a.start) - Date.parse(b.start),
        ),
    [dayEvents, todayKey, tz],
  );
  const upcoming = useMemo(
    () => overviewEvents.filter((e) => (eventDayRange(e, tz)?.first || "") > todayKey).slice(0, 8),
    [overviewEvents, todayKey, tz],
  );
  const reminderItems = data?.reminders?.items;
  const timelineReminders = useMemo(() => (reminderItems || []).map((r) => ({ id: r.id, title: r.title, due_at: r.due_at })), [reminderItems]);
  const healthStats = Object.entries(data?.health?.stats || {}).filter(([k, v]) => k in HEALTH_LABELS && v !== null && v !== undefined);
  const placeLabel = location?.city ? [location.city, location.country].filter(Boolean).join(", ") : "";

  /** "Hoy" row label: the hour, or the all-day wording (with "día X de N" for multi-day events). */
  const todayWhen = (ev: CalendarEventItem): string => {
    const occ = expandEventToDays(ev, tz).find((o) => o.dayIso === todayKey);
    if (!occ) return "";
    const span = eventSpanOnDay(ev, todayKey, tz);
    if (span?.allDay || occ.totalDays > 1 || isAllDayEvent(ev)) return occ.totalDays > 1 ? formatOccurrenceTime({ ...occ, isStart: false, isEnd: false }, tz) : "Todo el día";
    return formatOccurrenceTime(occ, tz);
  };
  const isPastToday = (ev: CalendarEventItem): boolean => {
    const span = eventSpanOnDay(ev, todayKey, tz);
    return !!span && !span.allDay && span.endMin <= nowMin;
  };

  const eyebrow = data
    ? [`${data.now.weekday[0].toUpperCase()}${data.now.weekday.slice(1)} ${Number(data.now.date.slice(8, 10))}`, placeLabel, data.weather?.current.temperature_c != null ? `${Math.round(data.weather.current.temperature_c)}° ${data.weather.current.condition || ""}`.trim() : ""]
        .filter(Boolean)
        .join(" · ")
    : "";

  const tiles: Record<string, React.ReactNode> = {};

  if (data) {
    tiles.now = (
      <TodayNow
        key="now"
        day={todayKey}
        tz={tz}
        events={dayEvents}
        reminders={timelineReminders}
        eyebrow={eyebrow}
        onOpenCalendar={() => onOpenDrawer("calendar")}
      />
    );

    if (todayEvents.length > 0 || upcoming.length > 0) {
      tiles.agenda = (
        <Card
          key="agenda"
          tile="agenda"
          title="Agenda"
          icon={Calendar}
          action={{ label: "Abrir calendario", onClick: () => onOpenDrawer("calendar") }}
          className={modern ? "" : "md:col-span-2 xl:col-span-1 xl:row-span-2"}
        >
          {todayEvents.length > 0 && (
            <div className="space-y-2">
              <p className="text-xs text-accent font-medium">Hoy</p>
              {todayEvents.map((ev) => (
                <EventRow key={`${ev.id}-t`} ev={ev} tz={tz} today when={todayWhen(ev)} past={isPastToday(ev)} color={modern ? calendarColor(ev.calendar_name) : undefined} />
              ))}
            </div>
          )}
          {upcoming.length > 0 && (
            <div className="space-y-2">
              <p className="text-xs text-fg-2 font-medium">Próximos días</p>
              {upcoming.map((ev) => (
                <EventRow key={`${ev.id}-u`} ev={ev} tz={tz} color={modern ? calendarColor(ev.calendar_name) : undefined} />
              ))}
            </div>
          )}
        </Card>
      );
    }

    if (data.weather) {
      tiles.weather = (
        <Card key="weather" tile="weather" title="Tiempo" icon={CloudSun}>
          <div className="flex items-baseline gap-3">
            {data.weather.current.temperature_c !== undefined && data.weather.current.temperature_c !== null && (
              <span className="life-big font-display text-4xl text-fg">{Math.round(data.weather.current.temperature_c)}°</span>
            )}
            <span className="text-sm text-fg-2">
              {data.weather.current.condition}
              <span className="block text-xs text-fg-3">{data.weather.location}</span>
            </span>
          </div>
          {data.weather.daily.length > 0 && (
            <div className="grid grid-cols-3 gap-2">
              {data.weather.daily.map((d) => (
                <div key={d.date} className="life-chip rounded-xl bg-fg/[0.04] px-2.5 py-2 text-center">
                  <p className="text-[11px] text-fg-2">{fmtDay(d.date)}</p>
                  <p className="text-sm text-fg tabular-nums">
                    {d.temp_min_c !== undefined && d.temp_min_c !== null ? Math.round(d.temp_min_c) : "—"}° / {" "}
                    {d.temp_max_c !== undefined && d.temp_max_c !== null ? Math.round(d.temp_max_c) : "—"}°
                  </p>
                  {d.precipitation_prob_max_pct ? <p className="text-[10.5px] text-fg-3">{d.precipitation_prob_max_pct} % lluvia</p> : null}
                </div>
              ))}
            </div>
          )}
        </Card>
      );
    }

    if (data.reminders) {
      tiles.reminders = (
        <Card key="reminders" tile="reminders" title="Recordatorios" icon={Bell} action={{ label: "Ver todos", onClick: () => onOpenDrawer("notifications") }}>
          {data.reminders.items.length === 0 ? (
            <p className="text-sm text-fg-3">Nada pendiente.</p>
          ) : (
            <ul className="space-y-2">
              {data.reminders.items.slice(0, 6).map((r) => (
                <li key={r.id} className="flex items-start justify-between gap-3 text-sm">
                  <span className="text-fg min-w-0">{r.title}</span>
                  {r.due_at && <span className="text-[11px] text-fg-2 shrink-0 whitespace-nowrap">{formatWhen(r.due_at, tz)}</span>}
                </li>
              ))}
            </ul>
          )}
        </Card>
      );
    }

    if (data.approvals) {
      tiles.approvals = (
        <Card key="approvals" tile="approvals" title="Esperan tu confirmación" icon={ShieldCheck}>
          <ul className="space-y-1.5">
            {data.approvals.items.slice(0, 5).map((a) => (
              <li key={a.id} className="text-sm text-fg line-clamp-2">
                {a.summary}
              </li>
            ))}
          </ul>
          <p className="text-[11px] text-fg-2">Respóndele «confirmo» o «cancela» en el chat.</p>
        </Card>
      );
    }
  }

  if (commitments.length > 0) {
    tiles.commitments = (
      <Card key="commitments" tile="commitments" title="Compromisos abiertos" icon={Handshake}>
        <ul className="space-y-2">
          {commitments.slice(0, 5).map((c) => (
            <li key={c.id} className="life-commitment flex items-start justify-between gap-3 text-sm">
              <span className="min-w-0">
                <span className="block text-fg line-clamp-2">{c.text}</span>
                <span className="block text-[11px] text-fg-3 truncate">
                  {COMMITMENT_KIND[c.kind] || "Compromiso"}
                  {c.counterparty ? ` · ${c.counterparty}` : ""}
                </span>
              </span>
              {(c.status === "vencido" || c.due_at) && (
                <span className={`shrink-0 text-[11px] whitespace-nowrap ${c.status === "vencido" ? "text-ink-rose font-medium" : "text-fg-2"}`}>
                  {c.status === "vencido" ? "Vencido" : formatWhen(c.due_at as string, tz)}
                </span>
              )}
            </li>
          ))}
        </ul>
        {commitments.length > 5 && <p className="text-[11px] text-fg-2">y {commitments.length - 5} más</p>}
      </Card>
    );
  }

  if (data) {
    if (healthStats.length > 0 || (data.health?.activities?.length || 0) > 0) {
      tiles.health = (
        <Card key="health" tile="health" title="Salud" icon={Heart}>
          {healthStats.length > 0 && (
            <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
              {healthStats.map(([k, v], i) => {
                const shown = healthValue(k, v);
                return (
                  <Stat
                    key={k}
                    label={HEALTH_LABELS[k].label}
                    value={shown}
                    unit={shown !== "—" ? HEALTH_LABELS[k].unit : undefined}
                    big={i === 0}
                  />
                );
              })}
            </div>
          )}
          {(data.health?.activities?.length || 0) > 0 && (
            <ul className="space-y-1.5">
              {data.health!.activities!.map((a, i) => (
                <li key={a.id ?? i} className="flex items-center justify-between gap-2 text-sm">
                  <span className="text-fg inline-flex items-center gap-1.5 min-w-0">
                    <Activity className="w-3.5 h-3.5 text-accent shrink-0" aria-hidden="true" />
                    <span className="truncate">{a.label || a.name || a.sport_type}</span>
                  </span>
                  <span className="text-[11px] text-fg-2 shrink-0">
                    {[
                      a.start_time_local ? fmtDay(a.start_time_local.slice(0, 10)) : "",
                      a.label ? "" : a.duration_min ? `${Math.round(a.duration_min)} min` : "",
                      a.label ? "" : a.distance_km ? `${fmtNumber(a.distance_km, 1)} km` : "",
                    ]
                      .filter(Boolean)
                      .join(" · ")}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </Card>
      );
    }

    if (data.finance) {
      tiles.finance = (
        <Card key="finance" tile="finance" title="Dinero este mes" icon={Wallet} action={{ label: "Abrir finanzas", onClick: () => onOpenDrawer("finances") }}>
          <div className="grid grid-cols-3 gap-2">
            {data.finance.spent_eur !== undefined && data.finance.spent_eur !== null && (
              <Stat label="Gastado" value={fmtMoney(data.finance.spent_eur, "EUR", 0)} big />
            )}
            {data.finance.income_eur ? <Stat label="Ingresos" value={fmtMoney(data.finance.income_eur, "EUR", 0)} /> : null}
            {data.finance.income_eur && data.finance.savings_rate_pct !== undefined && data.finance.savings_rate_pct !== null ? (
              <Stat label="Ahorro" value={`${fmtNumber(data.finance.savings_rate_pct)} %`} />
            ) : null}
          </div>
          {(data.finance.top_categories?.length || 0) > 0 && (
            <ul className="space-y-2">
              {data.finance.top_categories!.slice(0, 4).map((c) => (
                <li key={c.group} className="text-xs text-fg-2">
                  <div className="flex justify-between gap-2">
                    <span className="truncate">{c.group}</span>
                    <span className="tabular-nums shrink-0">{fmtMoney(c.total_eur, "EUR", 0)}</span>
                  </div>
                  <div className="life-bar h-1 rounded-full bg-fg/[0.06] mt-1 overflow-hidden">
                    <div className="life-bar__fill h-full rounded-full bg-accent/80" style={{ width: `${Math.min(100, c.percentage)}%` }} />
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Card>
      );
    }

    if (data.taller) {
      tiles.taller = (
        <Card key="taller" tile="taller" title="Taller de código" icon={Wrench} action={{ label: "Abrir taller", onClick: () => onOpenDrawer("workshop") }}>
          {data.taller.active > 0 && <p className="text-xs text-ink-emerald">● {plural(data.taller.active, "tarea en marcha", "tareas en marcha")}</p>}
          <ul className="space-y-2">
            {data.taller.tasks.slice(0, 5).map((t) => (
              <li key={t.id} className="text-sm min-w-0">
                <div className="flex items-start justify-between gap-2">
                  <span className="text-fg line-clamp-1">{t.title}</span>
                  <TaskBadge label={workshopStatus(t)} active={!!t.active} />
                </div>
                <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[10.5px] text-fg-2">
                  {t.branch && (
                    <span className="inline-flex items-center gap-1 font-mono truncate max-w-[180px]">
                      <GitBranch className="w-3 h-3" aria-hidden="true" />
                      {t.branch}
                    </span>
                  )}
                  {t.test_status && <CheckBadge label="Tests" status={t.test_status} />}
                  {t.ci_status && <CheckBadge label="CI" status={t.ci_status} />}
                  {t.pr_url && (
                    <a href={t.pr_url} target="_blank" rel="noreferrer noopener" className="inline-flex items-center gap-0.5 text-accent hover:text-fg">
                      PR{t.pr_number ? ` #${t.pr_number}` : ""}
                      <ExternalLink className="w-3 h-3" aria-hidden="true" />
                    </a>
                  )}
                </div>
              </li>
            ))}
          </ul>
        </Card>
      );
    }

    if (data.schedules) {
      tiles.schedules = (
        <Card key="schedules" tile="schedules" title="Tareas programadas" icon={CalendarClock} action={{ label: "Ver todas", onClick: () => onOpenDrawer("schedules") }}>
          <ul className="space-y-2">
            {data.schedules.items.map((s) => (
              <li key={s.id} className="flex items-start justify-between gap-3 text-sm">
                <span className="min-w-0">
                  <span className="block text-fg truncate">{s.name}</span>
                  {s.agent_name && <span className="block text-[11px] text-fg-3 truncate">{s.agent_name}</span>}
                </span>
                {(s.next_run_local_iso || s.next_run_local) && (
                  <span className="text-[11px] text-fg-2 shrink-0 text-right whitespace-nowrap">
                    {s.next_run_local_iso ? formatWhen(s.next_run_local_iso, tz) : s.next_run_local}
                  </span>
                )}
              </li>
            ))}
          </ul>
        </Card>
      );
    }

    if (data.notes) {
      tiles.notes = (
        <Card key="notes" tile="notes" title="Notas recientes" icon={BookOpen} action={{ label: "Abrir notas", onClick: () => onOpenDrawer("notes") }}>
          <ul className="space-y-0.5 -mx-2">
            {data.notes.items.map((n) => (
              <li key={n.path}>
                <button
                  type="button"
                  onClick={() => (onOpenNote ? onOpenNote(n.path) : onOpenDrawer("notes"))}
                  className="life-note pressable w-full text-left rounded-xl px-2 py-1.5 min-h-[40px] hover:bg-fg/[0.05] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70"
                >
                  <span className="flex items-baseline justify-between gap-2">
                    <span className="text-sm text-fg truncate">{n.title}</span>
                    {n.updated && <span className="text-[11px] text-fg-3 shrink-0">{/^\d{4}-\d{2}-\d{2}/.test(n.updated) ? fmtDay(n.updated.slice(0, 10)) : n.updated}</span>}
                  </span>
                  {n.summary && !/^Nota sobre /.test(n.summary) && <span className="block text-[11px] text-fg-2 truncate">{n.summary}</span>}
                </button>
              </li>
            ))}
          </ul>
        </Card>
      );
    }
  }

  // Teatro keeps its reading order; Visión and Juguete put what is urgent and what comes next first.
  const side = ["approvals", "commitments", "reminders", "weather"].filter((k) => tiles[k]);
  const rest = ["agenda", "finance", "health", "taller", "schedules", "notes"].filter((k) => tiles[k]);
  const teatroOrder = ["now", "agenda", "weather", "reminders", "approvals", "commitments", "health", "finance", "taller", "schedules", "notes"].filter((k) => tiles[k]);

  return (
    <div className="life-page relative z-10 flex-1 min-h-0 overflow-y-auto" data-life-design={design}>
      <div className="max-w-6xl mx-auto px-4 sm:px-8 py-5 sm:py-8 space-y-5">
        <header className="life-head space-y-3">
          <div className="flex items-start justify-between gap-3">
            <div className="min-w-0">
              <h1 className="life-head__title font-display text-2xl sm:text-3xl font-semibold text-fg leading-tight max-md:sr-only">{modern ? "Hoy" : "Tu vida"}</h1>
              {data && (
                <p className="life-head__date text-sm text-fg-2 md:mt-1 first-letter:uppercase">
                  {data.now.weekday}, {Number(data.now.date.slice(8, 10))} {MONTHS[Number(data.now.date.slice(5, 7)) - 1]}
                </p>
              )}
            </div>
            <IconButton label="Actualizar" onClick={load} disabled={loading} className="border border-line bg-surface">
              {loading ? <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" /> : <RefreshCw className="w-4 h-4" aria-hidden="true" />}
            </IconButton>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {placeLabel && (
              <span className="life-place inline-flex items-center gap-1.5 min-h-[32px] rounded-xl border border-line bg-surface px-2.5 text-xs text-fg">
                <MapPin className="w-3.5 h-3.5 text-accent" aria-hidden="true" />
                {placeLabel}
              </span>
            )}
            <Button
              size="sm"
              variant="ghost"
              icon={locating ? Loader2 : MapPin}
              onClick={handleUseMyLocation}
              disabled={locating}
              className={locating ? "[&>svg]:animate-spin" : ""}
            >
              {placeLabel ? "Actualizar ubicación" : "Usar mi ubicación"}
            </Button>
            {locateFailed && <span className="text-xs text-ink-rose">No pude leer la ubicación (¿permiso denegado?).</span>}
          </div>
        </header>

        {!data && loading && (
          <div className="flex items-center gap-2 text-fg-2 text-sm py-10 justify-center">
            <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" /> Preparando tu resumen…
          </div>
        )}
        {!data && failed && <p className="text-sm text-ink-rose py-6 text-center">No he podido cargar el resumen. Prueba a actualizar.</p>}

        {data && !modern && (
          <div className="life-grid grid gap-3 sm:gap-4 grid-cols-1 md:grid-cols-2 xl:grid-cols-3 items-start">
            {teatroOrder.map((k) => (k === "now" ? <div key="now" className="md:col-span-2 xl:col-span-3">{tiles.now}</div> : tiles[k]))}
          </div>
        )}

        {data && modern && (
          <div className="life-grid">
            {tiles.now}
            {side.length > 0 && <div className="life-waits">{side.map((k) => tiles[k])}</div>}
            {rest.map((k) => tiles[k])}
          </div>
        )}

        {data && series && (
          <Suspense fallback={null}>
            <LifeCharts series={series} />
          </Suspense>
        )}
      </div>
    </div>
  );
};
