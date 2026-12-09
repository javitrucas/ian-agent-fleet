import React, { useState } from "react";
import { RefreshCw, TrendingUp, Wallet, X } from "lucide-react";
import type { FinancesDashboardResponse, SankeyLink } from "../types";

interface FinancesDrawerProps {
  open: boolean;
  loading: boolean;
  data: FinancesDashboardResponse | null;
  selectedMonth: string;
  onChangeMonth: (month: string) => void;
  onRefresh: () => void;
  onClose: () => void;
}

function eur(v: number): string {
  return new Intl.NumberFormat("es-ES", {
    style: "currency",
    currency: "EUR",
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(v);
}

const MACRO_COLORS: Record<string, string> = {
  "Gastos Fijos": "#6366F1",
  "Gastos Variables": "#38BDF8",
  "Inversión y Ahorro": "#10B981",
  "Ahorro Líquido": "#22D3EE",
  Ingresos: "#A5F3FC",
};

/** Chart 1: Crisp 3-column SVG Sankey flow (Ingresos -> Macrogrupos -> Categorías) */
const SankeyChart: React.FC<{ data: FinancesDashboardResponse }> = ({ data }) => {
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);
  const { nodes, links } = data.sankey;

  if (!nodes.length || !links.length) {
    return <p className="text-xs text-slate-500 py-8 text-center">Sin datos suficientes para el diagrama Sankey.</p>;
  }

  const width = 620;
  const height = 270;
  const padY = 18;
  const usableH = height - padY * 2;
  const colX = [16, 225, 455];
  const nodeW = 12;

  const cols: Record<number, typeof nodes> = { 0: [], 1: [], 2: [] };
  for (const n of nodes) {
    (cols[n.column] || (cols[n.column] = [])).push(n);
  }

  const nodeValue = new Map<string, number>();
  for (const l of links) {
    if (l.source === "Ingresos") {
      nodeValue.set("Ingresos", (nodeValue.get("Ingresos") || 0) + l.value);
      nodeValue.set(l.target, (nodeValue.get(l.target) || 0) + l.value);
    } else {
      nodeValue.set(l.target, (nodeValue.get(l.target) || 0) + l.value);
    }
  }

  const maxColSum = Math.max(
    1,
    ...[0, 1, 2].map((c) => cols[c].reduce((acc, n) => acc + (nodeValue.get(n.id) || 0), 0)),
  );

  const nodePos = new Map<string, { x: number; y: number; h: number; color: string; val: number; label: string }>();

  for (const colIdx of [0, 1, 2]) {
    const list = cols[colIdx];
    const gap = list.length > 1 ? 8 : 0;
    const totalGap = gap * Math.max(0, list.length - 1);
    const scale = (usableH - totalGap) / maxColSum;
    let curY = padY;
    for (const n of list) {
      const val = nodeValue.get(n.id) || 0;
      const h = Math.max(8, val * scale);
      const color =
        MACRO_COLORS[n.id] ||
        MACRO_COLORS[
          links.find((lk) => lk.target === n.id)?.source || ""
        ] ||
        "#60A5FA";
      nodePos.set(n.id, { x: colX[colIdx], y: curY, h, color, val, label: n.label });
      curY += h + gap;
    }
  }

  const sourceOffset = new Map<string, number>();
  const targetOffset = new Map<string, number>();

  const renderedLinks = links.map((lk: SankeyLink, idx: number) => {
    const src = nodePos.get(lk.source);
    const tgt = nodePos.get(lk.target);
    if (!src || !tgt) return null;

    const srcTotal = Math.max(1, src.val);
    const tgtTotal = Math.max(1, tgt.val);
    const thicknessSrc = (lk.value / srcTotal) * src.h;
    const thicknessTgt = (lk.value / tgtTotal) * tgt.h;

    const y1Top = src.y + (sourceOffset.get(lk.source) || 0);
    const y2Top = tgt.y + (targetOffset.get(lk.target) || 0);
    sourceOffset.set(lk.source, (sourceOffset.get(lk.source) || 0) + thicknessSrc);
    targetOffset.set(lk.target, (targetOffset.get(lk.target) || 0) + thicknessTgt);

    const x1 = src.x + nodeW;
    const x2 = tgt.x;
    const mx = (x1 + x2) / 2;
    const y1Bot = y1Top + thicknessSrc;
    const y2Bot = y2Top + thicknessTgt;

    const pathD =
      `M ${x1} ${y1Top} C ${mx} ${y1Top}, ${mx} ${y2Top}, ${x2} ${y2Top} ` +
      `L ${x2} ${y2Bot} C ${mx} ${y2Bot}, ${mx} ${y1Bot}, ${x1} ${y1Bot} Z`;

    const active = hoverIdx === null || hoverIdx === idx;
    return (
      <path
        key={`${lk.source}-${lk.target}`}
        d={pathD}
        fill={tgt.color}
        fillOpacity={hoverIdx === idx ? 0.55 : active ? 0.28 : 0.08}
        className="transition-opacity duration-150 cursor-pointer"
        onMouseEnter={() => setHoverIdx(idx)}
        onMouseLeave={() => setHoverIdx(null)}
      >
        <title>{`${lk.source} → ${tgt.label}: ${eur(lk.value)}`}</title>
      </path>
    );
  });

  const hoveredLink = hoverIdx !== null ? links[hoverIdx] : null;

  return (
    <div className="space-y-2">
      <div className="h-5 flex items-center justify-between text-[11px] text-slate-400">
        <span>Flujo patrimonial (Ingresos → Macro → Categorías)</span>
        {hoveredLink && (
          <span className="font-mono-tabular text-cyan-300">
            {hoveredLink.source} → {hoveredLink.target.replace("cat:", "")}: {eur(hoveredLink.value)}
          </span>
        )}
      </div>
      <svg viewBox={`0 0 ${width} ${height}`} className="w-full h-60 overflow-visible">
        {renderedLinks}
        {Array.from(nodePos.entries()).map(([id, n]) => (
          <g key={id}>
            <rect x={n.x} y={n.y} width={nodeW} height={n.h} rx={3} fill={n.color} />
            <text
              x={id === "Ingresos" ? n.x + nodeW + 6 : n.x + nodeW + 6}
              y={n.y + n.h / 2}
              dominantBaseline="middle"
              className="fill-slate-200 text-[10px] font-medium"
            >
              {n.label} ({Math.round(n.val)} €)
            </text>
          </g>
        ))}
      </svg>
    </div>
  );
};

/** Chart 2: Cumulative Daily Spending Timeline (Days 1..31) vs Historical Average */
const CumulativeTimelineChart: React.FC<{ data: FinancesDashboardResponse }> = ({ data }) => {
  const [hoverDay, setHoverDay] = useState<number | null>(null);
  const pts = data.daily_timeline;
  if (!pts.length) {
    return <p className="text-xs text-slate-500 py-8 text-center">Sin datos diarios.</p>;
  }

  const width = 620;
  const height = 240;
  const padL = 52;
  const padR = 16;
  const padT = 18;
  const padB = 28;
  const plotW = width - padL - padR;
  const plotH = height - padT - padB;

  const maxY = Math.max(
    100,
    ...pts.map((p) => Math.max(p.cumulative_spend ?? 0, p.hist_avg_cumulative)),
  );
  const maxDaily = Math.max(10, ...pts.map((p) => p.daily_spend));

  const xForDay = (day: number) => padL + ((day - 1) / Math.max(1, pts.length - 1)) * plotW;
  const yForVal = (val: number) => padT + plotH - (val / maxY) * plotH;

  const histPath = pts
    .map((p, i) => `${i === 0 ? "M" : "L"} ${xForDay(p.day).toFixed(1)} ${yForVal(p.hist_avg_cumulative).toFixed(1)}`)
    .join(" ");

  const curPts = pts.filter((p) => p.cumulative_spend !== null);
  const curPath = curPts
    .map((p, i) => `${i === 0 ? "M" : "L"} ${xForDay(p.day).toFixed(1)} ${yForVal(p.cumulative_spend!).toFixed(1)}`)
    .join(" ");

  const areaPath =
    curPts.length > 0
      ? `${curPath} L ${xForDay(curPts[curPts.length - 1].day).toFixed(1)} ${(padT + plotH).toFixed(1)} L ${xForDay(curPts[0].day).toFixed(1)} ${(padT + plotH).toFixed(1)} Z`
      : "";

  const activePt = hoverDay !== null ? pts.find((p) => p.day === hoverDay) : curPts[curPts.length - 1] || pts[0];

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
        <div className="flex items-center gap-3 text-slate-400">
          <span className="flex items-center gap-1.5">
            <span className="w-3 h-0.5 bg-cyan-400 inline-block" /> Acumulado mes
          </span>
          <span className="flex items-center gap-1.5">
            <span className="w-3 h-0.5 border-t border-dashed border-slate-400 inline-block" /> Media histórica
          </span>
        </div>
        {activePt && (
          <span className="font-mono-tabular text-cyan-200">
            Día {activePt.day}: +{eur(activePt.daily_spend)} · Acum:{" "}
            {activePt.cumulative_spend !== null ? eur(activePt.cumulative_spend) : "—"} (Hist:{" "}
            {eur(activePt.hist_avg_cumulative)})
          </span>
        )}
      </div>

      <svg viewBox={`0 0 ${width} ${height}`} className="w-full h-56">
        <defs>
          <linearGradient id="cumArea" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#22D3EE" stopOpacity="0.28" />
            <stop offset="100%" stopColor="#22D3EE" stopOpacity="0.0" />
          </linearGradient>
        </defs>

        {/* Horizontal grid lines */}
        {[0, 0.25, 0.5, 0.75, 1].map((frac) => {
          const val = maxY * frac;
          const y = yForVal(val);
          return (
            <g key={frac}>
              <line x1={padL} y1={y} x2={width - padR} y2={y} stroke="rgba(255,255,255,0.06)" />
              <text x={padL - 6} y={y} textAnchor="end" dominantBaseline="middle" className="fill-slate-500 text-[9px] font-mono-tabular">
                {Math.round(val)}€
              </text>
            </g>
          );
        })}

        {/* Subtle daily spend bars along bottom */}
        {pts.map((p) => {
          const barH = (p.daily_spend / maxDaily) * (plotH * 0.25);
          const x = xForDay(p.day);
          return (
            <rect
              key={`bar-${p.day}`}
              x={x - 4}
              y={padT + plotH - barH}
              width={8}
              height={barH}
              rx={2}
              fill="rgba(99, 102, 241, 0.35)"
            />
          );
        })}

        {areaPath && <path d={areaPath} fill="url(#cumArea)" />}
        <path d={histPath} fill="none" stroke="#94A3B8" strokeWidth="1.5" strokeDasharray="4 4" />
        {curPath && <path d={curPath} fill="none" stroke="#22D3EE" strokeWidth="2.5" strokeLinecap="round" />}

        {/* Interactive hover hitboxes per day */}
        {pts.map((p) => {
          const x = xForDay(p.day);
          return (
            <g key={`hit-${p.day}`} onMouseEnter={() => setHoverDay(p.day)} onMouseLeave={() => setHoverDay(null)}>
              <rect x={x - 9} y={padT} width={18} height={plotH} fill="transparent" className="cursor-crosshair" />
              {hoverDay === p.day && p.cumulative_spend !== null && (
                <>
                  <line x1={x} y1={padT} x2={x} y2={padT + plotH} stroke="rgba(34,211,238,0.4)" />
                  <circle cx={x} cy={yForVal(p.cumulative_spend)} r={4} fill="#22D3EE" />
                </>
              )}
              {(p.day === 1 || p.day % 5 === 0 || p.day === pts.length) && (
                <text x={x} y={height - 8} textAnchor="middle" className="fill-slate-500 text-[9px] font-mono-tabular">
                  {p.day}
                </text>
              )}
            </g>
          );
        })}
      </svg>
    </div>
  );
};

export const FinancesDrawer: React.FC<FinancesDrawerProps> = ({
  open,
  loading,
  data,
  selectedMonth,
  onChangeMonth,
  onRefresh,
  onClose,
}) => {
  if (!open) return null;
  const k = data?.kpis;
  const topCats = (data?.category_comparison || []).slice(0, 8);
  const maxCatVal = Math.max(1, ...topCats.map((c) => Math.max(c.month_total, c.hist_avg)));

  return (
    <aside className="fixed inset-y-0 right-0 z-40 w-full max-w-5xl glass-drawer flex flex-col shadow-2xl">
      <div className="flex flex-wrap items-center justify-between gap-3 px-6 py-5 border-b border-white/10">
        <div className="flex items-center gap-3">
          <div className="w-8 h-8 rounded-xl bg-emerald-500/15 border border-emerald-400/25 flex items-center justify-center text-emerald-300">
            <Wallet className="w-4 h-4" />
          </div>
          <div>
            <h2 className="text-base font-semibold tracking-tight text-white">Finanzas · Control de Gastos</h2>
            <p className="text-xs text-slate-400">
              {data?.mode === "mock" ? "Simulador" : "Google Sheets (solo lectura)"} · Periodo {data?.selected_month || "—"}
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <select
            value={selectedMonth || data?.selected_month || ""}
            onChange={(e) => onChangeMonth(e.target.value)}
            className="bg-white/[0.04] border border-white/15 rounded-xl px-3 py-1.5 text-xs font-mono-tabular text-slate-100 focus:outline-none focus:border-cyan-400/40"
          >
            {(data?.available_months || []).map((m) => (
              <option key={m} value={m} className="bg-[#0B0F18]">
                {m}
              </option>
            ))}
          </select>
          <button
            onClick={onRefresh}
            className="p-2 rounded-lg text-slate-400 hover:text-white hover:bg-white/5 transition"
            title="Actualizar"
          >
            <RefreshCw className={`w-4 h-4 ${loading ? "animate-spin" : ""}`} />
          </button>
          <button
            onClick={onClose}
            className="p-2 rounded-lg text-slate-400 hover:text-white hover:bg-white/5 transition"
            title="Cerrar (Esc)"
          >
            <X className="w-4 h-4" />
          </button>
        </div>
      </div>

      <div className="flex-1 overflow-y-auto px-6 py-5 space-y-6">
        {loading && !data ? (
          <p className="text-sm text-slate-400">Calculando métricas financieras...</p>
        ) : !data || !k ? (
          <p className="text-sm text-slate-400">No hay datos financieros disponibles.</p>
        ) : (
          <>
            {/* Big Hero KPI Counters */}
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3.5">
              <div className="rounded-2xl border border-white/10 bg-white/[0.025] p-4">
                <p className="text-[11px] uppercase tracking-wider text-slate-400">Ingresos Totales</p>
                <p className="font-mono-tabular text-2xl font-semibold text-cyan-200 mt-1">{eur(k.total_income)}</p>
                <p className="font-mono-tabular text-[11px] text-slate-500 mt-1">
                  Media hist: {eur(k.hist_avg_income)}
                </p>
              </div>

              <div className="rounded-2xl border border-white/10 bg-white/[0.025] p-4">
                <p className="text-[11px] uppercase tracking-wider text-slate-400">Gastos de Consumo</p>
                <p className="font-mono-tabular text-2xl font-semibold text-indigo-200 mt-1">
                  {eur(k.total_consumption)}
                </p>
                <p className="font-mono-tabular text-[11px] text-slate-500 mt-1">
                  Media hist: {eur(k.hist_avg_consumption)}
                </p>
              </div>

              <div className="rounded-2xl border border-emerald-400/20 bg-emerald-500/[0.06] p-4">
                <p className="text-[11px] uppercase tracking-wider text-emerald-300/90 flex items-center gap-1">
                  <TrendingUp className="w-3.5 h-3.5" /> Ahorro / Inversión
                </p>
                <p className="font-mono-tabular text-2xl font-semibold text-emerald-300 mt-1">
                  {k.savings_rate_pct.toFixed(1)}%
                </p>
                <p className="font-mono-tabular text-[11px] text-emerald-200/70 mt-1">
                  {eur(k.net_savings)} (Inv: {eur(k.total_investment)})
                </p>
              </div>

              <div className="rounded-2xl border border-white/10 bg-white/[0.025] p-4">
                <p className="text-[11px] uppercase tracking-wider text-slate-400">Gasto Diario Medio</p>
                <p className="font-mono-tabular text-2xl font-semibold text-slate-100 mt-1">{eur(k.daily_avg)}</p>
                <p className="font-mono-tabular text-[11px] text-slate-500 mt-1">
                  Ritmo hist: {eur(k.hist_avg_daily)}/día
                </p>
              </div>
            </div>

            {/* 4-Chart Grid */}
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
              {/* Chart 1: Sankey */}
              <div className="rounded-2xl border border-white/10 bg-white/[0.02] p-5">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-200 mb-3">
                  1 · Diagrama Sankey (Entradas vs Salidas)
                </h3>
                <SankeyChart data={data} />
              </div>

              {/* Chart 2: Cumulative Daily Timeline */}
              <div className="rounded-2xl border border-white/10 bg-white/[0.02] p-5">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-200 mb-3">
                  2 · Timeline Acumulativo Diario (Días 1–31)
                </h3>
                <CumulativeTimelineChart data={data} />
              </div>

              {/* Chart 3: Category Comparison */}
              <div className="rounded-2xl border border-white/10 bg-white/[0.02] p-5 space-y-3">
                <div className="flex items-center justify-between">
                  <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
                    3 · Categorías (Mes vs Media Histórica)
                  </h3>
                  <span className="text-[10px] text-slate-500">Barra sup: Mes · Inf: Hist</span>
                </div>
                <div className="space-y-2.5">
                  {topCats.map((cat) => (
                    <div key={cat.category} className="space-y-1">
                      <div className="flex items-center justify-between text-xs">
                        <span className="text-slate-200 font-medium">{cat.category}</span>
                        <span className="font-mono-tabular text-slate-300">
                          {eur(cat.month_total)}{" "}
                          <span className="text-slate-500 text-[10px]">({cat.pct_of_total}%)</span>
                        </span>
                      </div>
                      <div className="space-y-1">
                        <div className="h-1.5 rounded-full bg-white/5 overflow-hidden">
                          <div
                            className="h-full rounded-full"
                            style={{
                              width: `${Math.min(100, (cat.month_total / maxCatVal) * 100)}%`,
                              backgroundColor: MACRO_COLORS[cat.macro_group] || "#38BDF8",
                            }}
                          />
                        </div>
                        <div className="h-1 rounded-full bg-white/5 overflow-hidden">
                          <div
                            className="h-full rounded-full bg-slate-500/60"
                            style={{ width: `${Math.min(100, (cat.hist_avg / maxCatVal) * 100)}%` }}
                          />
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              </div>

              {/* Chart 4: Weekly Rhythm & No-Spend Days */}
              <div className="rounded-2xl border border-white/10 bg-white/[0.02] p-5 flex flex-col justify-between space-y-4">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
                  4 · Ritmo Semanal y Días Sin Gasto
                </h3>
                <div className="space-y-4">
                  {[
                    { bucket: data.weekly_rhythm.weekday, color: "#6366F1" },
                    { bucket: data.weekly_rhythm.weekend, color: "#22D3EE" },
                  ].map(({ bucket, color }) => (
                    <div key={bucket.label} className="space-y-1.5">
                      <div className="flex items-center justify-between text-xs">
                        <span className="text-slate-200">{bucket.label}</span>
                        <span className="font-mono-tabular text-slate-300">
                          {eur(bucket.total)} · {bucket.pct}% ({bucket.count} movs)
                        </span>
                      </div>
                      <div className="h-3 rounded-full bg-white/5 overflow-hidden">
                        <div
                          className="h-full rounded-full transition-all"
                          style={{ width: `${bucket.pct}%`, backgroundColor: color }}
                        />
                      </div>
                      <p className="font-mono-tabular text-[11px] text-slate-500">
                        Ticket medio: {eur(bucket.avg_ticket)}
                      </p>
                    </div>
                  ))}
                </div>

                <div className="grid grid-cols-2 gap-3 pt-2 border-t border-white/10">
                  <div className="rounded-xl bg-emerald-500/10 border border-emerald-400/20 p-3">
                    <p className="text-[11px] text-emerald-300">Días sin gasto (No-Spend)</p>
                    <p className="font-mono-tabular text-xl font-semibold text-emerald-200 mt-0.5">
                      {data.weekly_rhythm.no_spend_days}{" "}
                      <span className="text-xs font-normal text-emerald-300/70">
                        / {data.weekly_rhythm.total_days} d
                      </span>
                    </p>
                  </div>
                  <div className="rounded-xl bg-white/[0.03] border border-white/10 p-3">
                    <p className="text-[11px] text-slate-400">Días con gasto</p>
                    <p className="font-mono-tabular text-xl font-semibold text-slate-200 mt-0.5">
                      {data.weekly_rhythm.spend_days}{" "}
                      <span className="text-xs font-normal text-slate-500">/ {data.weekly_rhythm.total_days} d</span>
                    </p>
                  </div>
                </div>
              </div>
            </div>
          </>
        )}
      </div>
    </aside>
  );
};
