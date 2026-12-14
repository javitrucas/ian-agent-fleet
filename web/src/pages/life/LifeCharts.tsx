import React, { useMemo } from "react";
import { Activity, Bot, CloudRain, Heart, TrendingUp, Wallet } from "lucide-react";
import {
  DataChart,
  axisTooltip,
  barSeries,
  baseGrid,
  dayAxis,
  fmtNumber,
  legend,
  lineSeries,
  shortDay,
  useChartPalette,
  valueAxis,
  type ChartPalette,
} from "../../components/charts/DataChart";

export interface LifeSeries {
  now: { date: string; timezone: string };
  spending?: {
    month: string;
    previous_month: string;
    by_category: Array<{ category: string; total_eur: number }>;
    cumulative: { current: number[]; previous: number[] };
  };
  health?: {
    days: Array<{
      date: string;
      steps?: number;
      body_battery_most_recent?: number;
      sleep_hours?: number;
      resting_hr?: number;
    }>;
  };
  workouts?: { weeks: Array<{ week_start: string; minutes: number; sessions: number; by_sport: Record<string, number> }> };
  forecast?: {
    location: string;
    days: Array<{ date: string; temp_min_c?: number; temp_max_c?: number; precipitation_prob_max_pct?: number }>;
  };
  usage?: { days: Array<{ date: string; turns: number; cost_usd: number }> };
}

const MONTH_NAMES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"];
const WEEKDAY_SHORT = ["dom", "lun", "mar", "mié", "jue", "vie", "sáb"];

function monthName(ym: string): string {
  return MONTH_NAMES[Number(ym.slice(5, 7)) - 1] || ym;
}

function weekdayShort(iso: string): string {
  const [y, m, d] = iso.split("-").map(Number);
  return `${WEEKDAY_SHORT[new Date(Date.UTC(y, m - 1, d)).getUTCDay()]} ${d}`;
}

const eur = (v: number) => `${fmtNumber(v)} €`;

const ChartCard: React.FC<{ title: string; icon: React.ReactNode; children: React.ReactNode; className?: string }> = ({
  title,
  icon,
  children,
  className = "",
}) => (
  <section className={`glass-pill rounded-3xl p-4 sm:p-5 flex flex-col gap-4 min-w-0 ${className}`}>
    <h2 className="flex items-center gap-2 text-xs uppercase tracking-[0.16em] text-slate-400">
      {icon}
      {title}
    </h2>
    {children}
  </section>
);

function categoryOption(p: ChartPalette, cats: Array<{ category: string; total_eur: number }>) {
  // Largest at the top; one hue (magnitude, not identity). ≤ 7 bars → value labels at bar ends.
  const ordered = [...cats].reverse();
  return {
    grid: baseGrid({ right: 56 }),
    tooltip: { trigger: "item", valueFormatter: (v: unknown) => (typeof v === "number" ? eur(v) : "—") },
    xAxis: { ...valueAxis(p, eur), show: false },
    yAxis: {
      type: "category",
      data: ordered.map((c) => c.category),
      axisLabel: { color: p.inkSecondary, fontSize: 10, width: 84, overflow: "truncate", margin: 8 },
      axisLine: { show: false },
      axisTick: { show: false },
    },
    series: [
      barSeries(
        "Gasto",
        ordered.map((c) => c.total_eur),
        p.series[0],
        {
          barMaxWidth: 14,
          itemStyle: { color: p.series[0], borderRadius: [0, 4, 4, 0] },
          label: { show: true, position: "right", color: p.inkSecondary, fontSize: 10, formatter: (x: { value: number }) => eur(x.value) },
        },
      ),
    ],
  };
}

export const LifeCharts: React.FC<{ series: LifeSeries }> = ({ series }) => {
  const p = useChartPalette();

  const spending = series.spending;
  const topCats = useMemo(() => {
    const all = spending?.by_category || [];
    if (all.length <= 6) return all;
    const rest = all.slice(5).reduce((acc, c) => acc + c.total_eur, 0);
    return [...all.slice(0, 5), { category: "Otros", total_eur: Math.round(rest * 100) / 100 }];
  }, [spending]);

  const cumulative = useMemo(() => {
    if (!spending) return null;
    const { current, previous } = spending.cumulative;
    const n = Math.max(current.length, previous.length);
    const labels = Array.from({ length: n }, (_, i) => String(i + 1));
    return {
      labels,
      option: {
        grid: baseGrid({ top: 26 }),
        legend: legend(p),
        tooltip: axisTooltip(p, eur),
        xAxis: { ...dayAxis(p, labels), boundaryGap: false, axisLabel: { color: p.inkSecondary, fontSize: 10, interval: 4 } },
        yAxis: valueAxis(p, eur),
        series: [
          lineSeries(`${monthName(spending.previous_month)}`, previous, p.muted, { lineStyle: { width: 2, color: p.muted, type: "dashed" } }),
          lineSeries(`${monthName(spending.month)}`, current, p.series[0], {
            endLabel: { show: current.length > 0, color: p.ink, fontSize: 10, formatter: (x: { value: number }) => eur(x.value) },
          }),
        ],
      },
    };
  }, [spending, p]);

  const health = series.health?.days || [];
  const healthLabels = useMemo(() => health.map((d) => shortDay(d.date)), [health]);
  const healthCharts = useMemo(() => {
    const metric = (key: "steps" | "body_battery_most_recent" | "sleep_hours" | "resting_hr") => health.map((d) => (d[key] ?? null) as number | null);
    const defs = [
      { key: "steps" as const, title: "Pasos", fmt: (v: number) => fmtNumber(v), kind: "bar" },
      { key: "sleep_hours" as const, title: "Sueño (horas)", fmt: (v: number) => `${fmtNumber(v, 1)} h`, kind: "bar" },
      { key: "body_battery_most_recent" as const, title: "Body Battery", fmt: (v: number) => fmtNumber(v), kind: "line" },
      { key: "resting_hr" as const, title: "FC en reposo (lpm)", fmt: (v: number) => `${fmtNumber(v)} lpm`, kind: "line" },
    ];
    return defs
      .map((d) => ({ ...d, data: metric(d.key) }))
      .filter((d) => d.data.some((v) => v !== null && v !== 0))
      .map((d) => ({
        ...d,
        option: {
          grid: baseGrid(),
          tooltip: axisTooltip(p, d.fmt),
          xAxis: { ...dayAxis(p, healthLabels), boundaryGap: d.kind === "bar" },
          yAxis: { ...valueAxis(p), scale: d.kind === "line" },
          series: [
            d.kind === "bar"
              ? barSeries(d.title, d.data, p.series[0], { barMaxWidth: 12 })
              : lineSeries(d.title, d.data, p.series[0], { showSymbol: true, symbolSize: 6 }),
          ],
        },
      }));
  }, [health, healthLabels, p]);

  const weeks = series.workouts?.weeks || [];
  const workoutsOption = useMemo(
    () => ({
      grid: baseGrid({ top: 18 }),
      tooltip: {
        trigger: "axis",
        axisPointer: { type: "shadow", shadowStyle: { color: "rgba(255,255,255,0.04)" } },
        formatter: (params: Array<{ dataIndex: number }>) => {
          const w = weeks[params[0]?.dataIndex ?? 0];
          if (!w) return "";
          const sports = Object.entries(w.by_sport)
            .sort((a, b) => b[1] - a[1])
            .map(([k, v]) => `${k}: ${v} min`)
            .join("<br/>");
          return `Semana del ${shortDay(w.week_start)}<br/><b>${w.minutes} min</b> · ${w.sessions} sesiones${sports ? `<br/>${sports}` : ""}`;
        },
      },
      xAxis: dayAxis(p, weeks.map((w) => shortDay(w.week_start))),
      yAxis: valueAxis(p, (v) => `${v}`),
      series: [
        barSeries("Minutos", weeks.map((w) => w.minutes), p.series[0], {
          label: { show: true, position: "top", color: p.inkSecondary, fontSize: 10, formatter: (x: { value: number }) => (x.value ? String(x.value) : "") },
        }),
      ],
    }),
    [weeks, p],
  );

  const fc = series.forecast;
  const fcLabels = useMemo(() => (fc?.days || []).map((d) => weekdayShort(d.date)), [fc]);
  const tempOption = useMemo(
    () =>
      fc && {
        grid: baseGrid({ top: 26, right: 28 }),
        legend: legend(p),
        tooltip: axisTooltip(p, (v) => `${fmtNumber(v, 1)} °C`),
        xAxis: { ...dayAxis(p, fcLabels), boundaryGap: false },
        yAxis: { ...valueAxis(p, (v) => `${v}°`), scale: true },
        series: [
          lineSeries("Máxima", fc.days.map((d) => d.temp_max_c ?? null), p.series[1], { showSymbol: true, symbolSize: 6 }),
          lineSeries("Mínima", fc.days.map((d) => d.temp_min_c ?? null), p.series[0], { showSymbol: true, symbolSize: 6 }),
        ],
      },
    [fc, fcLabels, p],
  );
  const rainOption = useMemo(
    () =>
      fc && {
        grid: baseGrid({ top: 18 }),
        tooltip: axisTooltip(p, (v) => `${v} %`),
        xAxis: dayAxis(p, fcLabels),
        yAxis: { ...valueAxis(p, (v) => `${v} %`), min: 0, max: 100 },
        series: [barSeries("Prob. de lluvia", fc.days.map((d) => d.precipitation_prob_max_pct ?? null), p.series[0], { barMaxWidth: 14 })],
      },
    [fc, fcLabels, p],
  );

  const usage = series.usage?.days || [];
  const usageLabels = useMemo(() => usage.map((d) => shortDay(d.date)), [usage]);
  const turnsOption = useMemo(
    () => ({
      grid: baseGrid(),
      tooltip: axisTooltip(p, (v) => `${v} turnos`),
      xAxis: dayAxis(p, usageLabels),
      yAxis: valueAxis(p),
      series: [barSeries("Turnos", usage.map((d) => d.turns), p.series[0], { barMaxWidth: 12 })],
    }),
    [usage, usageLabels, p],
  );
  const costOption = useMemo(
    () => ({
      grid: baseGrid(),
      tooltip: axisTooltip(p, (v) => `${v.toLocaleString("es-ES", { maximumFractionDigits: 3 })} $`),
      xAxis: dayAxis(p, usageLabels),
      yAxis: valueAxis(p, (v) => `${v.toLocaleString("es-ES", { maximumFractionDigits: 2 })} $`),
      series: [barSeries("Coste estimado", usage.map((d) => d.cost_usd), p.series[0], { barMaxWidth: 12 })],
    }),
    [usage, usageLabels, p],
  );

  const nothing = !spending && healthCharts.length === 0 && weeks.length === 0 && !fc && usage.length === 0;
  if (nothing) return null;

  return (
    <div className="space-y-3">
      <h2 className="font-display text-lg text-slate-200 flex items-center gap-2">
        <TrendingUp className="w-4 h-4 text-amber-300" aria-hidden="true" />
        Tendencias
      </h2>
      <div className="grid gap-4 grid-cols-1 md:grid-cols-2 xl:grid-cols-3">
        {spending && (topCats.length > 0 || cumulative) && (
          <ChartCard title="Gasto" icon={<Wallet className="w-3.5 h-3.5" aria-hidden="true" />} className="md:col-span-2 xl:col-span-1">
            {topCats.length > 0 && (
              <DataChart
                title={`Gasto por categoría · ${monthName(spending.month)}`}
                subtitle="Sin inversión"
                option={categoryOption(p, topCats)}
                height={Math.max(120, topCats.length * 28 + 16)}
                table={{ columns: ["Categoría", "€"], rows: spending.by_category.map((c) => [c.category, fmtNumber(c.total_eur, 2)]) }}
              />
            )}
            {cumulative && (
              <DataChart
                title="Gasto acumulado del mes"
                subtitle={`${monthName(spending.month)} frente a ${monthName(spending.previous_month)}, por día del mes`}
                option={cumulative.option}
                table={{
                  columns: ["Día", monthName(spending.month), monthName(spending.previous_month)],
                  rows: cumulative.labels.map((l, i) => [
                    l,
                    spending.cumulative.current[i] !== undefined ? fmtNumber(spending.cumulative.current[i], 2) : null,
                    spending.cumulative.previous[i] !== undefined ? fmtNumber(spending.cumulative.previous[i], 2) : null,
                  ]),
                }}
              />
            )}
          </ChartCard>
        )}

        {healthCharts.length > 0 && (
          <ChartCard title="Salud · últimos 14 días" icon={<Heart className="w-3.5 h-3.5" aria-hidden="true" />}>
            <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-1 lg:grid-cols-2 gap-4">
              {healthCharts.map((c) => (
                <DataChart
                  key={c.key}
                  title={c.title}
                  option={c.option}
                  height={120}
                  table={{ columns: ["Día", c.title], rows: health.map((d, i) => [d.date, c.data[i] === null ? null : c.fmt(c.data[i] as number)]) }}
                />
              ))}
            </div>
          </ChartCard>
        )}

        {weeks.some((w) => w.sessions > 0) && (
          <ChartCard title="Entrenos por semana" icon={<Activity className="w-3.5 h-3.5" aria-hidden="true" />}>
            <DataChart
              title="Minutos de entreno por semana"
              subtitle="Últimas 8 semanas · semana que empieza el lunes"
              option={workoutsOption}
              table={{
                columns: ["Semana", "Minutos", "Sesiones"],
                rows: weeks.map((w) => [w.week_start, w.minutes, w.sessions]),
              }}
            />
          </ChartCard>
        )}

        {fc && tempOption && rainOption && (
          <ChartCard title={`Previsión · ${fc.location}`} icon={<CloudRain className="w-3.5 h-3.5" aria-hidden="true" />}>
            <DataChart
              title="Temperatura máxima y mínima (°C)"
              option={tempOption}
              height={150}
              table={{
                columns: ["Día", "Máx", "Mín"],
                rows: fc.days.map((d) => [d.date, d.temp_max_c ?? null, d.temp_min_c ?? null]),
              }}
            />
            <DataChart
              title="Probabilidad de lluvia (%)"
              option={rainOption}
              height={110}
              table={{ columns: ["Día", "% lluvia"], rows: fc.days.map((d) => [d.date, d.precipitation_prob_max_pct ?? null]) }}
            />
          </ChartCard>
        )}

        {usage.length > 0 && (
          <ChartCard title="Uso de Ian · 14 días" icon={<Bot className="w-3.5 h-3.5" aria-hidden="true" />}>
            <DataChart
              title="Turnos por día"
              option={turnsOption}
              height={130}
              table={{ columns: ["Día", "Turnos"], rows: usage.map((d) => [d.date, d.turns]) }}
            />
            <DataChart
              title="Coste estimado por día (USD)"
              option={costOption}
              height={130}
              table={{ columns: ["Día", "Coste $"], rows: usage.map((d) => [d.date, d.cost_usd]) }}
            />
          </ChartCard>
        )}
      </div>
    </div>
  );
};

export default LifeCharts;
