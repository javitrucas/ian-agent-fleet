import React, { useCallback, useEffect, useState } from "react";
import {
  Activity,
  Bell,
  BookOpen,
  Calendar,
  CloudSun,
  Heart,
  Loader2,
  MapPin,
  RefreshCw,
  ShieldCheck,
  Wallet,
} from "lucide-react";
import { fetchServerLocation, getClientLocation, pushLocation, type ServerLocation } from "../utils/clientLocation";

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
}

interface LifePageProps {
  onOpenDrawer: (kind: "calendar" | "notes" | "finances" | "notifications") => void;
  onOpenNote?: (path: string) => void;
}

const WEEKDAYS = ["domingo", "lunes", "martes", "miércoles", "jueves", "viernes", "sábado"];
const MONTHS = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"];

/** "lun 14 dic · 10:00" built from the ISO string itself, never from a shifted local Date. */
function formatWhen(iso: string, timeZone: string): string {
  if (!iso) return "";
  const dateOnly = /^\d{4}-\d{2}-\d{2}$/.test(iso);
  if (dateOnly) {
    const [y, m, d] = iso.split("-").map(Number);
    const wd = new Date(Date.UTC(y, m - 1, d)).getUTCDay();
    return `${WEEKDAYS[wd].slice(0, 3)} ${d} ${MONTHS[m - 1]} · todo el día`;
  }
  const naive = iso.match(/^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})(?::\d{2}(?:\.\d+)?)?$/);
  if (naive) {
    // Wall-clock time without offset (e.g. Garmin "start_time_local"): show it as written.
    const [, y, m, d, hh, mm] = naive;
    const wd = new Date(Date.UTC(Number(y), Number(m) - 1, Number(d))).getUTCDay();
    return `${WEEKDAYS[wd].slice(0, 3)} ${Number(d)} ${MONTHS[Number(m) - 1]} ${hh}:${mm}`;
  }
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  try {
    const parts = new Intl.DateTimeFormat("es-ES", {
      timeZone,
      weekday: "short",
      day: "numeric",
      month: "short",
      hour: "2-digit",
      minute: "2-digit",
    }).format(date);
    return parts.replace(",", "").replace(/\./g, "");
  } catch {
    return date.toLocaleString("es-ES");
  }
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
  icon: React.ReactNode;
  action?: { label: string; onClick: () => void };
  className?: string;
  children: React.ReactNode;
}> = ({ title, icon, action, className = "", children }) => (
  <section className={`glass-pill rounded-3xl p-4 sm:p-5 flex flex-col gap-3 ${className}`}>
    <header className="flex items-center justify-between gap-2">
      <h2 className="flex items-center gap-2 text-xs uppercase tracking-[0.16em] text-slate-400">
        {icon}
        {title}
      </h2>
      {action && (
        <button
          type="button"
          onClick={action.onClick}
          className="pressable text-[11px] text-amber-300 hover:text-amber-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/70 rounded-full px-2 py-0.5"
        >
          {action.label}
        </button>
      )}
    </header>
    {children}
  </section>
);

export const LifePage: React.FC<LifePageProps> = ({ onOpenDrawer, onOpenNote }) => {
  const [data, setData] = useState<LifeOverview | null>(null);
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
  const todayEvents = events.filter((e) => e.start.slice(0, 10) === todayKey);
  const upcoming = events.filter((e) => e.start.slice(0, 10) !== todayKey).slice(0, 8);
  const healthStats = Object.entries(data?.health?.stats || {}).filter(([k, v]) => k in HEALTH_LABELS && v !== null);

  return (
    <div className="relative z-10 flex-1 min-h-0 overflow-y-auto">
      <div className="max-w-6xl mx-auto px-4 sm:px-8 py-5 sm:py-8 space-y-5">
        <div className="flex items-end justify-between gap-3">
          <div>
            <h1 className="font-display text-2xl sm:text-3xl font-semibold text-slate-100">Tu vida</h1>
            {data && (
              <p className="text-sm text-slate-400 mt-1 first-letter:uppercase">
                {data.now.weekday}, {Number(data.now.date.slice(8, 10))} {MONTHS[Number(data.now.date.slice(5, 7)) - 1]}
              </p>
            )}
            <div className="mt-2 flex flex-wrap items-center gap-2 text-xs">
              {location?.city && (
                <span className="glass-pill rounded-full px-2.5 py-1 inline-flex items-center gap-1.5 text-slate-200">
                  <MapPin className="w-3 h-3 text-amber-300" aria-hidden="true" />
                  {[location.city, location.country].filter(Boolean).join(", ")}
                </span>
              )}
              <button
                type="button"
                onClick={handleUseMyLocation}
                disabled={locating}
                className="pressable rounded-full px-2.5 py-1 border border-amber-400/30 bg-amber-500/10 text-amber-200 hover:bg-amber-500/20 inline-flex items-center gap-1.5 disabled:opacity-60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/70"
              >
                {locating ? <Loader2 className="w-3 h-3 animate-spin" aria-hidden="true" /> : <MapPin className="w-3 h-3" aria-hidden="true" />}
                Usar mi ubicación
              </button>
              {locateFailed && <span className="text-rose-300">No pude leer la ubicación (¿permiso denegado?).</span>}
            </div>
          </div>
          <button
            type="button"
            onClick={load}
            disabled={loading}
            aria-label="Actualizar"
            className="pressable glass-pill rounded-full min-w-[42px] min-h-[42px] flex items-center justify-center text-slate-300 hover:text-white disabled:opacity-60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75"
          >
            {loading ? <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" /> : <RefreshCw className="w-4 h-4" aria-hidden="true" />}
          </button>
        </div>

        {!data && loading && (
          <div className="flex items-center gap-2 text-slate-400 text-sm py-10 justify-center">
            <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" /> Preparando tu resumen…
          </div>
        )}
        {!data && failed && (
          <p className="text-sm text-rose-300 py-6 text-center">No he podido cargar el resumen. Prueba a actualizar.</p>
        )}

        {data && (
          <div className="grid gap-4 grid-cols-1 md:grid-cols-2 xl:grid-cols-3">
            {(todayEvents.length > 0 || upcoming.length > 0) && (
              <Card
                title="Agenda"
                icon={<Calendar className="w-3.5 h-3.5" aria-hidden="true" />}
                action={{ label: "Abrir calendario", onClick: () => onOpenDrawer("calendar") }}
                className="md:col-span-2 xl:col-span-1 xl:row-span-2"
              >
                {todayEvents.length > 0 && (
                  <div className="space-y-1.5">
                    <p className="text-[11px] text-amber-300 font-medium">Hoy</p>
                    {todayEvents.map((ev) => (
                      <EventRow key={ev.id} ev={ev} tz={tz} />
                    ))}
                  </div>
                )}
                {upcoming.length > 0 && (
                  <div className="space-y-1.5">
                    <p className="text-[11px] text-slate-400 font-medium">Próximos días</p>
                    {upcoming.map((ev) => (
                      <EventRow key={ev.id} ev={ev} tz={tz} />
                    ))}
                  </div>
                )}
              </Card>
            )}

            {data.weather && (
              <Card title="Tiempo" icon={<CloudSun className="w-3.5 h-3.5" aria-hidden="true" />}>
                <div className="flex items-baseline gap-3">
                  {data.weather.current.temperature_c !== undefined && data.weather.current.temperature_c !== null && (
                    <span className="font-display text-4xl text-slate-100">{Math.round(data.weather.current.temperature_c)}°</span>
                  )}
                  <span className="text-sm text-slate-300">
                    {data.weather.current.condition}
                    <span className="block text-xs text-slate-400">{data.weather.location}</span>
                  </span>
                </div>
                {data.weather.daily.length > 0 && (
                  <div className="grid grid-cols-3 gap-2">
                    {data.weather.daily.map((d) => (
                      <div key={d.date} className="rounded-2xl bg-white/[0.04] px-2.5 py-2 text-center">
                        <p className="text-[11px] text-slate-400">{formatWhen(d.date, tz).split(" · ")[0]}</p>
                        <p className="text-sm text-slate-200 font-mono-tabular">
                          {d.temp_min_c !== undefined && d.temp_min_c !== null ? Math.round(d.temp_min_c) : "–"}°/
                          {d.temp_max_c !== undefined && d.temp_max_c !== null ? Math.round(d.temp_max_c) : "–"}°
                        </p>
                        {d.precipitation_prob_max_pct ? (
                          <p className="text-[10px] text-sky-300">{d.precipitation_prob_max_pct}% lluvia</p>
                        ) : null}
                      </div>
                    ))}
                  </div>
                )}
              </Card>
            )}

            {data.reminders && (
              <Card
                title="Recordatorios"
                icon={<Bell className="w-3.5 h-3.5" aria-hidden="true" />}
                action={{ label: "Ver todos", onClick: () => onOpenDrawer("notifications") }}
              >
                <ul className="space-y-1.5">
                  {data.reminders.items.slice(0, 6).map((r) => (
                    <li key={r.id} className="flex items-start justify-between gap-2 text-sm">
                      <span className="text-slate-200">🔔 {r.title}</span>
                      {r.due_at && <span className="text-[11px] text-slate-400 shrink-0">{formatWhen(r.due_at, tz)}</span>}
                    </li>
                  ))}
                </ul>
              </Card>
            )}

            {data.approvals && (
              <Card title="Esperan tu confirmación" icon={<ShieldCheck className="w-3.5 h-3.5" aria-hidden="true" />}>
                <ul className="space-y-1.5">
                  {data.approvals.items.slice(0, 5).map((a) => (
                    <li key={a.id} className="text-sm text-slate-200 line-clamp-2">
                      ⏳ {a.summary}
                    </li>
                  ))}
                </ul>
                <p className="text-[11px] text-slate-400">Respóndele «confirmo» o «cancela» en el chat.</p>
              </Card>
            )}

            {(healthStats.length > 0 || (data.health?.activities?.length || 0) > 0) && (
              <Card title="Salud" icon={<Heart className="w-3.5 h-3.5" aria-hidden="true" />}>
                {healthStats.length > 0 && (
                  <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
                    {healthStats.map(([k, v]) => (
                      <div key={k} className="rounded-2xl bg-white/[0.04] px-2.5 py-2">
                        <p className="text-[10px] text-slate-400 uppercase tracking-wide">{HEALTH_LABELS[k].label}</p>
                        <p className="text-base text-slate-100 font-mono-tabular">
                          {typeof v === "number" ? Math.round(v * 10) / 10 : v}
                          {HEALTH_LABELS[k].unit ? <span className="text-xs text-slate-400"> {HEALTH_LABELS[k].unit}</span> : null}
                        </p>
                      </div>
                    ))}
                  </div>
                )}
                {(data.health?.activities?.length || 0) > 0 && (
                  <ul className="space-y-1.5">
                    {data.health!.activities!.map((a, i) => (
                      <li key={a.id ?? i} className="flex items-center justify-between gap-2 text-sm">
                        <span className="text-slate-200 inline-flex items-center gap-1.5 min-w-0">
                          <Activity className="w-3.5 h-3.5 text-emerald-300 shrink-0" aria-hidden="true" />
                          <span className="truncate">{a.name || a.sport_type}</span>
                        </span>
                        <span className="text-[11px] text-slate-400 shrink-0 font-mono-tabular">
                          {[
                            a.start_time_local ? formatWhen(a.start_time_local.replace(" ", "T"), tz).split(" ").slice(0, 3).join(" ") : "",
                            a.duration_min ? `${Math.round(a.duration_min)} min` : "",
                            a.distance_km ? `${a.distance_km} km` : "",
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
              <Card
                title="Dinero este mes"
                icon={<Wallet className="w-3.5 h-3.5" aria-hidden="true" />}
                action={{ label: "Abrir finanzas", onClick: () => onOpenDrawer("finances") }}
              >
                <div className="grid grid-cols-3 gap-2">
                  {data.finance.spent_eur !== undefined && data.finance.spent_eur !== null && (
                    <Stat label="Gastado" value={`${Math.round(data.finance.spent_eur)} €`} />
                  )}
                  {data.finance.income_eur ? <Stat label="Ingresos" value={`${Math.round(data.finance.income_eur)} €`} /> : null}
                  {data.finance.income_eur && data.finance.savings_rate_pct !== undefined && data.finance.savings_rate_pct !== null ? (
                    <Stat label="Ahorro" value={`${Math.round(data.finance.savings_rate_pct)} %`} />
                  ) : null}
                </div>
                {(data.finance.top_categories?.length || 0) > 0 && (
                  <ul className="space-y-1.5">
                    {data.finance.top_categories!.slice(0, 4).map((c) => (
                      <li key={c.group} className="text-xs text-slate-300">
                        <div className="flex justify-between">
                          <span>{c.group}</span>
                          <span className="font-mono-tabular">{Math.round(c.total_eur)} €</span>
                        </div>
                        <div className="h-1 rounded-full bg-white/[0.06] mt-1 overflow-hidden">
                          <div className="h-full rounded-full bg-emerald-400/70" style={{ width: `${Math.min(100, c.percentage)}%` }} />
                        </div>
                      </li>
                    ))}
                  </ul>
                )}
              </Card>
            )}

            {data.notes && (
              <Card
                title="Notas recientes"
                icon={<BookOpen className="w-3.5 h-3.5" aria-hidden="true" />}
                action={{ label: "Abrir notas", onClick: () => onOpenDrawer("notes") }}
              >
                <ul className="space-y-1.5">
                  {data.notes.items.map((n) => (
                    <li key={n.path}>
                      <button
                        type="button"
                        onClick={() => (onOpenNote ? onOpenNote(n.path) : onOpenDrawer("notes"))}
                        className="pressable w-full text-left rounded-xl px-2 py-1.5 hover:bg-white/[0.05] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/70"
                      >
                        <span className="block text-sm text-slate-200 truncate">{n.title}</span>
                        <span className="block text-[11px] text-slate-400 truncate">
                          {n.updated}
                          {n.summary ? ` · ${n.summary}` : ""}
                        </span>
                      </button>
                    </li>
                  ))}
                </ul>
              </Card>
            )}
          </div>
        )}
      </div>
    </div>
  );
};

const Stat: React.FC<{ label: string; value: string }> = ({ label, value }) => (
  <div className="rounded-2xl bg-white/[0.04] px-2.5 py-2">
    <p className="text-[10px] text-slate-400 uppercase tracking-wide">{label}</p>
    <p className="text-base text-slate-100 font-mono-tabular">{value}</p>
  </div>
);

const EventRow: React.FC<{ ev: LifeEvent; tz: string }> = ({ ev, tz }) => (
  <div className="flex items-start justify-between gap-2 text-sm">
    <span className="min-w-0">
      <span className="block text-slate-200 truncate">{ev.title}</span>
      {ev.location && <span className="block text-[11px] text-slate-400 truncate">📍 {ev.location}</span>}
    </span>
    <span className="text-[11px] text-slate-400 shrink-0 text-right">
      {formatWhen(ev.start, tz)}
      {ev.calendar_name && <span className="block text-[10px] text-slate-500">{ev.calendar_name}</span>}
    </span>
  </div>
);
