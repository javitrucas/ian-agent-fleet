import React, { Suspense, lazy, useCallback, useEffect, useState } from "react";
import {
  Activity,
  Bell,
  BookOpen,
  Calendar,
  CalendarClock,
  CloudSun,
  ExternalLink,
  GitBranch,
  Heart,
  Loader2,
  MapPin,
  RefreshCw,
  ShieldCheck,
  Wallet,
  Wrench,
} from "lucide-react";
import type { LifeSeries } from "./life/LifeCharts";
import { Button, Card as KitCard, IconButton, SectionLabel } from "../components/ui/kit";
import { fmtDay, fmtDayTime, fmtMoney, fmtNumber, fmtTime, plural } from "../utils/format";
import { dayKeyInZone } from "../utils/calendarRange";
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

interface LifePageProps {
  onOpenDrawer: (kind: "calendar" | "notes" | "finances" | "notifications" | "schedules" | "workshop") => void;
  onOpenNote?: (path: string) => void;
}

const MONTHS = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"];

/** "mar 15 dic, 17:00" in the user's timezone (the calendar's), never the browser's. */
function formatWhen(iso: string, timeZone: string): string {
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
function dayOf(iso: string, timeZone: string): string {
  if (!iso) return "";
  if (iso.length === 10) return iso;
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso.slice(0, 10) : dayKeyInZone(d, timeZone);
}

const HEALTH_LABELS: Record<string, { label: string; unit?: string }> = {
  steps: { label: "Pasos" },
  resting_hr: { label: "FC reposo", unit: "lpm" },
  body_battery_most_recent: { label: "Body Battery" },
  stress_avg: { label: "Estrés medio" },
  sleep_hours: { label: "Sueño", unit: "h" },
  sleep_score: { label: "Calidad sueño" },
  hrv_last_night_avg: { label: "HRV", unit: "ms" },
};

const Card: React.FC<{
  title: string;
  icon: React.ComponentType<{ className?: string }>;
  action?: { label: string; onClick: () => void };
  className?: string;
  children: React.ReactNode;
}> = ({ title, icon, action, className = "", children }) => (
  <KitCard className={`p-4 flex flex-col gap-3 min-w-0 ${className}`}>
    <header className="flex items-center justify-between gap-2 min-h-[28px]">
      <h2 className="min-w-0 flex-1">
        <SectionLabel icon={icon}>{title}</SectionLabel>
      </h2>
      {action && (
        <button
          type="button"
          onClick={action.onClick}
          className="pressable shrink-0 whitespace-nowrap text-xs font-medium text-accent hover:text-fg rounded-lg px-2 min-h-[32px] -mr-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70"
        >
          {action.label}
        </button>
      )}
    </header>
    {children}
  </KitCard>
);

/** Garmin reports "no data" as -1 / 0 for some fields: show "—" instead of a fake number. */
function healthValue(key: string, v: unknown): string {
  if (typeof v !== "number" || !Number.isFinite(v) || v < 0) return "—";
  if (v === 0 && key !== "steps") return "—";
  if (key === "sleep_hours") return fmtNumber(v, 1);
  return fmtNumber(Math.round(v));
}

export const LifePage: React.FC<LifePageProps> = ({ onOpenDrawer, onOpenNote }) => {
  const [data, setData] = useState<LifeOverview | null>(null);
  const [series, setSeries] = useState<LifeSeries | null>(null);
  const [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState(false);
  const [location, setLocation] = useState<ServerLocation | null>(null);
  const [locating, setLocating] = useState(false);
  const [locateFailed, setLocateFailed] = useState(false);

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
    try {
      const res = await fetch("/api/life/overview");
      if (!res.ok) throw new Error(String(res.status));
      setData((await res.json()) as LifeOverview);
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

  const tz = data?.now.timezone || Intl.DateTimeFormat().resolvedOptions().timeZone;
  const todayKey = data?.now.date || "";
  const events = data?.agenda?.events || [];
  const todayEvents = events.filter((e) => dayOf(e.start, tz) === todayKey);
  const upcoming = events.filter((e) => dayOf(e.start, tz) !== todayKey).slice(0, 8);
  const healthStats = Object.entries(data?.health?.stats || {}).filter(([k, v]) => k in HEALTH_LABELS && v !== null && v !== undefined);
  const placeLabel = location?.city ? [location.city, location.country].filter(Boolean).join(", ") : "";

  return (
    <div className="relative z-10 flex-1 min-h-0 overflow-y-auto">
      <div className="max-w-6xl mx-auto px-4 sm:px-8 py-5 sm:py-8 space-y-5">
        <header className="space-y-3">
          <div className="flex items-start justify-between gap-3">
            <div className="min-w-0">
              <h1 className="font-display text-2xl sm:text-3xl font-semibold text-fg leading-tight max-md:sr-only">Tu vida</h1>
              {data && (
                <p className="text-sm text-fg-2 md:mt-1 first-letter:uppercase">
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
              <span className="inline-flex items-center gap-1.5 min-h-[32px] rounded-xl border border-line bg-surface px-2.5 text-xs text-fg">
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
        {!data && failed && (
          <p className="text-sm text-ink-rose py-6 text-center">No he podido cargar el resumen. Prueba a actualizar.</p>
        )}

        {data && (
          <div className="grid gap-3 sm:gap-4 grid-cols-1 md:grid-cols-2 xl:grid-cols-3 items-start">
            {(todayEvents.length > 0 || upcoming.length > 0) && (
              <Card
                title="Agenda"
                icon={Calendar}
                action={{ label: "Abrir calendario", onClick: () => onOpenDrawer("calendar") }}
                className="md:col-span-2 xl:col-span-1 xl:row-span-2"
              >
                {todayEvents.length > 0 && (
                  <div className="space-y-2">
                    <p className="text-xs text-accent font-medium">Hoy</p>
                    {todayEvents.map((ev) => (
                      <EventRow key={ev.id} ev={ev} tz={tz} today />
                    ))}
                  </div>
                )}
                {upcoming.length > 0 && (
                  <div className="space-y-2">
                    <p className="text-xs text-fg-2 font-medium">Próximos días</p>
                    {upcoming.map((ev) => (
                      <EventRow key={ev.id} ev={ev} tz={tz} />
                    ))}
                  </div>
                )}
              </Card>
            )}

            {data.weather && (
              <Card title="Tiempo" icon={CloudSun}>
                <div className="flex items-baseline gap-3">
                  {data.weather.current.temperature_c !== undefined && data.weather.current.temperature_c !== null && (
                    <span className="font-display text-4xl text-fg">{Math.round(data.weather.current.temperature_c)}°</span>
                  )}
                  <span className="text-sm text-fg-2">
                    {data.weather.current.condition}
                    <span className="block text-xs text-fg-3">{data.weather.location}</span>
                  </span>
                </div>
                {data.weather.daily.length > 0 && (
                  <div className="grid grid-cols-3 gap-2">
                    {data.weather.daily.map((d) => (
                      <div key={d.date} className="rounded-xl bg-fg/[0.04] px-2.5 py-2 text-center">
                        <p className="text-[11px] text-fg-2">{fmtDay(d.date)}</p>
                        <p className="text-sm text-fg tabular-nums">
                          {d.temp_min_c !== undefined && d.temp_min_c !== null ? Math.round(d.temp_min_c) : "—"}° / {" "}
                          {d.temp_max_c !== undefined && d.temp_max_c !== null ? Math.round(d.temp_max_c) : "—"}°
                        </p>
                        {d.precipitation_prob_max_pct ? (
                          <p className="text-[10.5px] text-fg-3">{d.precipitation_prob_max_pct} % lluvia</p>
                        ) : null}
                      </div>
                    ))}
                  </div>
                )}
              </Card>
            )}

            {data.reminders && (
              <Card title="Recordatorios" icon={Bell} action={{ label: "Ver todos", onClick: () => onOpenDrawer("notifications") }}>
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
            )}

            {data.approvals && (
              <Card title="Esperan tu confirmación" icon={ShieldCheck}>
                <ul className="space-y-1.5">
                  {data.approvals.items.slice(0, 5).map((a) => (
                    <li key={a.id} className="text-sm text-fg line-clamp-2">
                      {a.summary}
                    </li>
                  ))}
                </ul>
                <p className="text-[11px] text-fg-2">Respóndele «confirmo» o «cancela» en el chat.</p>
              </Card>
            )}

            {(healthStats.length > 0 || (data.health?.activities?.length || 0) > 0) && (
              <Card title="Salud" icon={Heart}>
                {healthStats.length > 0 && (
                  <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
                    {healthStats.map(([k, v]) => {
                      const shown = healthValue(k, v);
                      return (
                        <Stat
                          key={k}
                          label={HEALTH_LABELS[k].label}
                          value={shown}
                          unit={shown !== "—" ? HEALTH_LABELS[k].unit : undefined}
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
            )}

            {data.finance && (
              <Card title="Dinero este mes" icon={Wallet} action={{ label: "Abrir finanzas", onClick: () => onOpenDrawer("finances") }}>
                <div className="grid grid-cols-3 gap-2">
                  {data.finance.spent_eur !== undefined && data.finance.spent_eur !== null && (
                    <Stat label="Gastado" value={fmtMoney(data.finance.spent_eur, "EUR", 0)} />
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
                        <div className="h-1 rounded-full bg-fg/[0.06] mt-1 overflow-hidden">
                          <div className="h-full rounded-full bg-accent/80" style={{ width: `${Math.min(100, c.percentage)}%` }} />
                        </div>
                      </li>
                    ))}
                  </ul>
                )}
              </Card>
            )}

            {data.taller && (
              <Card title="Taller de código" icon={Wrench} action={{ label: "Abrir taller", onClick: () => onOpenDrawer("workshop") }}>
                {data.taller.active > 0 && (
                  <p className="text-xs text-ink-emerald">● {plural(data.taller.active, "tarea en marcha", "tareas en marcha")}</p>
                )}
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
            )}

            {data.schedules && (
              <Card title="Tareas programadas" icon={CalendarClock} action={{ label: "Ver todas", onClick: () => onOpenDrawer("schedules") }}>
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
            )}

            {data.notes && (
              <Card title="Notas recientes" icon={BookOpen} action={{ label: "Abrir notas", onClick: () => onOpenDrawer("notes") }}>
                <ul className="space-y-0.5 -mx-2">
                  {data.notes.items.map((n) => (
                    <li key={n.path}>
                      <button
                        type="button"
                        onClick={() => (onOpenNote ? onOpenNote(n.path) : onOpenDrawer("notes"))}
                        className="pressable w-full text-left rounded-xl px-2 py-1.5 min-h-[40px] hover:bg-fg/[0.05] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70"
                      >
                        <span className="flex items-baseline justify-between gap-2">
                          <span className="text-sm text-fg truncate">{n.title}</span>
                          {n.updated && <span className="text-[11px] text-fg-3 shrink-0">{/^\d{4}-\d{2}-\d{2}/.test(n.updated) ? fmtDay(n.updated.slice(0, 10)) : n.updated}</span>}
                        </span>
                        {n.summary && !/^Nota sobre /.test(n.summary) && (
                          <span className="block text-[11px] text-fg-2 truncate">{n.summary}</span>
                        )}
                      </button>
                    </li>
                  ))}
                </ul>
              </Card>
            )}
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

const TaskBadge: React.FC<{ label: string; active: boolean }> = ({ label, active }) => (
  <span
    className={`shrink-0 rounded-full px-2 py-0.5 text-[10.5px] border ${
      active ? "bg-emerald-500/10 border-emerald-400/25 text-ink-emerald" : "bg-fg/[0.04] border-line text-fg-2"
    }`}
  >
    {label}
  </span>
);

/** Tests / CI state: icon-free but always labelled ("Tests ✓"), never colour alone. */
const CheckBadge: React.FC<{ label: string; status: string }> = ({ label, status }) => {
  const s = status.toLowerCase();
  const ok = ["passed", "pass", "ok", "success", "green"].includes(s);
  const bad = ["failed", "fail", "failure", "error", "red"].includes(s);
  return (
    <span
      className={`rounded-full px-1.5 py-0.5 border ${
        ok ? "border-emerald-400/25 text-ink-emerald" : bad ? "border-rose-400/30 text-ink-rose" : "border-line text-fg-2"
      }`}
    >
      {label} {ok ? "✓" : bad ? "✗" : "…"}
      <span className="sr-only"> {status}</span>
    </span>
  );
};

const Stat: React.FC<{ label: string; value: string; unit?: string }> = ({ label, value, unit }) => (
  <div className="rounded-xl bg-fg/[0.04] px-2.5 py-2 min-w-0">
    <p className="text-[11px] text-fg-2 truncate">{label}</p>
    <p className={`text-base font-medium tabular-nums ${value === "—" ? "text-fg-3" : "text-fg"}`}>
      {value}
      {unit ? <span className="text-xs text-fg-2"> {unit}</span> : null}
    </p>
  </div>
);

const EventRow: React.FC<{ ev: LifeEvent; tz: string; today?: boolean }> = ({ ev, tz, today }) => {
  const allDay = ev.start.length === 10;
  const when = today ? (allDay ? "Todo el día" : fmtTime(ev.start, tz)) : formatWhen(ev.start, tz);
  return (
    <div className="flex items-start justify-between gap-3 text-sm">
      <span className="min-w-0">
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
