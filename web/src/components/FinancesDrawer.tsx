import React, { useMemo, useState } from "react";
import { RefreshCw, TrendingUp, Wallet, X } from "lucide-react";
import type { FinancesDashboardResponse, SankeyLink } from "../types";
import { DrawerShell } from "./uiMotion";

interface FinancesDrawerProps {
  open: boolean;
  loading: boolean;
  data: FinancesDashboardResponse | null;
  selectedMonth: string;
  onChangeMonth: (month: string) => void;
  onRefresh: () => void;
  onClose: () => void;
}

const EUR_FORMATTER = new Intl.NumberFormat("es-ES", {
  style: "currency",
  currency: "EUR",
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

function eur(v: number): string {
  return EUR_FORMATTER.format(v);
}

function truncateLabel(text: string, maxLen = 18): string {
  return text.length > maxLen ? `${text.slice(0, maxLen - 1)}…` : text;
}

function formatDeltaPct(current: number, baseline: number): { text: string; positiveIsGood?: boolean; diff: number } | null {
  if (!baseline || baseline <= 0) return null;
  const pct = ((current - baseline) / baseline) * 100;
  const sign = pct >= 0 ? "+" : "";
  return { text: `${sign}${pct.toFixed(1)}% vs hist.`, diff: pct };
}

const MACRO_COLORS: Record<string, string> = {
  "Gastos Fijos": "#6366F1",
  "Gastos Variables": "#E89B48",
  "Inversión y Ahorro": "#10B981",
  "Ahorro Líquido": "#22D3EE",
  Ingresos: "#0EA5E9",
};

/** Chart 1: Crisp 3-column SVG Sankey flow (Ingresos -> Macrogrupos -> Categorías) */
const SankeyChart: React.FC<{ data: FinancesDashboardResponse }> = ({ data }) => {
  const [activeIdx, setActiveIdx] = useState<number | null>(null);
  const { nodes, links } = data.sankey;

  const layout = useMemo(() => {
    if (!nodes.length || !links.length) return null;

    const width = 640;
    const height = 270;
    const padY = 18;
    const usableH = height - padY * 2;
    const colX = [16, 220, 445];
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

    const totalIncome = Math.max(1, nodeValue.get("Ingresos") || 0);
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
          MACRO_COLORS[links.find((lk) => lk.target === n.id)?.source || ""] ||
          "#60A5FA";
        nodePos.set(n.id, { x: colX[colIdx], y: curY, h, color, val, label: n.label });
        curY += h + gap;
      }
    }

    const sourceOffset = new Map<string, number>();
    const targetOffset = new Map<string, number>();

    const computedLinks = links
      .map((lk: SankeyLink, idx: number) => {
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
          `M ${x1.toFixed(1)} ${y1Top.toFixed(1)} C ${mx.toFixed(1)} ${y1Top.toFixed(1)}, ${mx.toFixed(1)} ${y2Top.toFixed(1)}, ${x2.toFixed(1)} ${y2Top.toFixed(1)} ` +
          `L ${x2.toFixed(1)} ${y2Bot.toFixed(1)} C ${mx.toFixed(1)} ${y2Bot.toFixed(1)}, ${mx.toFixed(1)} ${y1Bot.toFixed(1)}, ${x1.toFixed(1)} ${y1Bot.toFixed(1)} Z`;

        return {
          idx,
          lk,
          pathD,
          color: tgt.color,
          targetLabel: tgt.label,
          pctOfIncome: ((lk.value / totalIncome) * 100).toFixed(1),
        };
      })
      .filter((x): x is NonNullable<typeof x> => x !== null);

    return { width, height, nodeW, nodePos: Array.from(nodePos.entries()), computedLinks };
  }, [nodes, links]);

  if (!layout) {
    return <p className="text-xs text-slate-400 py-8 text-center">Sin datos suficientes para el diagrama Sankey.</p>;
  }

  const activeLinkItem = activeIdx !== null ? layout.computedLinks.find((l) => l.idx === activeIdx) || null : null;

  return (
    <div className="space-y-2">
      <div className="min-h-[20px] flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-400">
        <span>Flujo patrimonial (Ingresos → Macro → Categorías)</span>
        {activeLinkItem && (
          <span className="font-mono-tabular text-amber-200">
            {activeLinkItem.lk.source} → {activeLinkItem.targetLabel}: {eur(activeLinkItem.lk.value)} ({activeLinkItem.pctOfIncome}%)
          </span>
        )}
      </div>
      <svg
        viewBox={`0 0 ${layout.width} ${layout.height}`}
        className="w-full h-60"
        role="img"
        aria-label="Diagrama Sankey de flujo de ingresos y gastos"
      >
        {layout.computedLinks.map((item) => {
          const isSelected = activeIdx === item.idx;
          const isDimmed = activeIdx !== null && !isSelected;
          return (
            <path
              key={`${item.lk.source}-${item.lk.target}`}
              d={item.pathD}
              fill={item.color}
              fillOpacity={isSelected ? 0.68 : isDimmed ? 0.1 : 0.34}
              tabIndex={0}
              role="button"
              aria-label={`${item.lk.source} hacia ${item.targetLabel}: ${eur(item.lk.value)} (${item.pctOfIncome}%)`}
              className="transition-opacity duration-150 cursor-pointer focus-visible:outline-none"
              onMouseEnter={() => setActiveIdx(item.idx)}
              onMouseLeave={() => setActiveIdx(null)}
              onFocus={() => setActiveIdx(item.idx)}
              onBlur={() => setActiveIdx(null)}
              onClick={() => setActiveIdx((prev) => (prev === item.idx ? null : item.idx))}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  setActiveIdx((prev) => (prev === item.idx ? null : item.idx));
                }
              }}
            >
              <title>{`${item.lk.source} → ${item.targetLabel}: ${eur(item.lk.value)} (${item.pctOfIncome}%)`}</title>
            </path>
          );
        })}
        {layout.nodePos.map(([id, n]) => (
          <g key={id}>
            <rect x={n.x} y={n.y} width={layout.nodeW} height={n.h} rx={3} fill={n.color} />
            <text
              x={n.x + layout.nodeW + 6}
              y={n.y + n.h / 2}
              dominantBaseline="middle"
              style={{ fill: "var(--chart-label)" }}
              className="text-[12.5px] font-medium"
            >
              <title>{`${n.label} (${eur(n.val)})`}</title>
              {truncateLabel(n.label)} ({Math.round(n.val)} €)
            </text>
          </g>
        ))}
      </svg>
    </div>
  );
};

/** Chart 2: Cumulative Daily Spending Timeline (Days 1..31) vs Historical Average with floating SVG tooltip */
const CumulativeTimelineChart: React.FC<{ data: FinancesDashboardResponse }> = ({ data }) => {
  const [activeDay, setActiveDay] = useState<number | null>(null);
  const pts = data.daily_timeline;

  const chart = useMemo(() => {
    if (!pts.length) return null;

    const width = 620;
    const height = 240;
    const padL = 52;
    const padR = 16;
    const padT = 22;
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

    return { width, height, padL, padR, padT, plotH, maxY, maxDaily, histPath, curPts, curPath, areaPath, xForDay, yForVal };
  }, [pts]);

  if (!chart) {
    return <p className="text-xs text-slate-400 py-8 text-center">Sin datos diarios.</p>;
  }

  const hoveredPt = activeDay !== null ? pts.find((p) => p.day === activeDay) || null : null;
  const headerPt = hoveredPt || chart.curPts[chart.curPts.length - 1] || pts[0];

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
        <div className="flex items-center gap-3 text-slate-400">
          <span className="flex items-center gap-1.5">
            <span className="w-3 h-0.5 bg-amber-400 inline-block" aria-hidden="true" /> Acumulado mes
          </span>
          <span className="flex items-center gap-1.5">
            <span className="w-3 h-0.5 border-t border-dashed border-slate-400 inline-block" aria-hidden="true" /> Media histórica
          </span>
        </div>
        {headerPt && (
          <span className="font-mono-tabular text-amber-200">
            Día {headerPt.day}: +{eur(headerPt.daily_spend)} · Acum:{" "}
            {headerPt.cumulative_spend !== null ? eur(headerPt.cumulative_spend) : "—"} (Hist:{" "}
            {eur(headerPt.hist_avg_cumulative)})
          </span>
        )}
      </div>

      <svg
        viewBox={`0 0 ${chart.width} ${chart.height}`}
        className="w-full h-56"
        role="img"
        aria-label="Timeline acumulativo de gasto diario frente a media histórica"
      >
        <defs>
          <linearGradient id="cumAreaWarm" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#E89B48" stopOpacity="0.3" />
            <stop offset="100%" stopColor="#E89B48" stopOpacity="0.0" />
          </linearGradient>
        </defs>

        {/* Horizontal grid lines */}
        {[0, 0.25, 0.5, 0.75, 1].map((frac) => {
          const val = chart.maxY * frac;
          const y = chart.yForVal(val);
          return (
            <g key={frac}>
              <line x1={chart.padL} y1={y} x2={chart.width - chart.padR} y2={y} stroke="var(--chart-grid)" />
              <text
                x={chart.padL - 6}
                y={y}
                textAnchor="end"
                dominantBaseline="middle"
                style={{ fill: "var(--chart-tick)" }}
                className="text-[12.5px] font-mono-tabular"
              >
                {Math.round(val)}€
              </text>
            </g>
          );
        })}

        {/* Subtle daily spend bars along bottom */}
        {pts.map((p) => {
          const barH = (p.daily_spend / chart.maxDaily) * (chart.plotH * 0.25);
          const x = chart.xForDay(p.day);
          return (
            <rect
              key={`bar-${p.day}`}
              x={x - 4}
              y={chart.padT + chart.plotH - barH}
              width={8}
              height={barH}
              rx={2}
              fill="rgba(223, 108, 79, 0.36)"
            />
          );
        })}

        {chart.areaPath && <path d={chart.areaPath} fill="url(#cumAreaWarm)" />}
        <path d={chart.histPath} fill="none" stroke="var(--chart-tick)" strokeWidth="1.5" strokeDasharray="4 4" />
        {chart.curPath && <path d={chart.curPath} fill="none" stroke="#E89B48" strokeWidth="2.5" strokeLinecap="round" />}

        {/* Interactive hover, focus, and click hitboxes per day */}
        {pts.map((p) => {
          const x = chart.xForDay(p.day);
          const isActive = activeDay === p.day;
          return (
            <g
              key={`hit-${p.day}`}
              tabIndex={0}
              role="button"
              aria-label={`Día ${p.day}: gasto ${eur(p.daily_spend)}${p.cumulative_spend !== null ? `, acumulado ${eur(p.cumulative_spend)}` : ""}`}
              className="focus-visible:outline-none"
              onMouseEnter={() => setActiveDay(p.day)}
              onMouseLeave={() => setActiveDay(null)}
              onFocus={() => setActiveDay(p.day)}
              onBlur={() => setActiveDay(null)}
              onClick={() => setActiveDay((prev) => (prev === p.day ? null : p.day))}
            >
              <rect x={x - 9} y={chart.padT} width={18} height={chart.plotH} fill="transparent" className="cursor-crosshair" />
              {isActive && (
                <line x1={x} y1={chart.padT} x2={x} y2={chart.padT + chart.plotH} stroke="rgba(232,155,72,0.45)" />
              )}
              {isActive && p.cumulative_spend !== null && (
                <circle cx={x} cy={chart.yForVal(p.cumulative_spend)} r={4.5} fill="#E89B48" />
              )}
              {(p.day === 1 || p.day % 5 === 0 || p.day === pts.length) && (
                <text
                  x={x}
                  y={chart.height - 8}
                  textAnchor="middle"
                  style={{ fill: "var(--chart-tick)" }}
                  className="text-[12.5px] font-mono-tabular"
                >
                  {p.day}
                </text>
              )}
            </g>
          );
        })}

        {/* Floating SVG tooltip pinned safely inside viewBox */}
        {hoveredPt && (() => {
          const px = chart.xForDay(hoveredPt.day);
          const py =
            hoveredPt.cumulative_spend !== null
              ? chart.yForVal(hoveredPt.cumulative_spend)
              : chart.yForVal(hoveredPt.hist_avg_cumulative);
          const boxW = 148;
          const boxH = 38;
          const boxX = Math.max(chart.padL + 4, Math.min(chart.width - chart.padR - boxW - 4, px - boxW / 2));
          const boxY = Math.max(4, py - boxH - 10);
          return (
            <g className="pointer-events-none">
              <rect
                x={boxX}
                y={boxY}
                width={boxW}
                height={boxH}
                rx={8}
                fill="var(--surface-select)"
                stroke="rgba(232,155,72,0.55)"
                strokeWidth={1}
              />
              <text
                x={boxX + 8}
                y={boxY + 14}
                style={{ fill: "var(--chart-label)" }}
                className="text-[13px] font-semibold font-mono-tabular"
              >
                Día {hoveredPt.day} · +{eur(hoveredPt.daily_spend)}
              </text>
              <text
                x={boxX + 8}
                y={boxY + 29}
                style={{ fill: "var(--chart-tick)" }}
                className="text-[12.5px] font-mono-tabular"
              >
                {hoveredPt.cumulative_spend !== null ? eur(hoveredPt.cumulative_spend) : "—"} (Hist {eur(hoveredPt.hist_avg_cumulative)})
              </text>
            </g>
          );
        })()}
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
  const [txQuery, setTxQuery] = useState("");
  const [txCategory, setTxCategory] = useState<string>("");

  const k = data?.kpis;
  const topCats = (data?.category_comparison || []).slice(0, 8);
  const maxCatVal = Math.max(1, ...topCats.map((c) => Math.max(c.month_total, c.hist_avg)));
  const monthInProgress = Boolean(k && k.elapsed_days && k.days_in_month && k.elapsed_days < k.days_in_month);
  // Mes en curso sin ingresos: la nómina suele llegar al final; "-100 %" asustaría sin motivo.
  const incomeDelta =
    k && !(monthInProgress && k.total_income <= 0) ? formatDeltaPct(k.total_income, k.hist_avg_income) : null;
  const consumptionBaseline =
    k && monthInProgress && k.hist_consumption_to_date ? k.hist_consumption_to_date : k?.hist_avg_consumption ?? 0;
  const consumptionDelta = k ? formatDeltaPct(k.total_consumption, consumptionBaseline) : null;
  const dailyDelta = k ? formatDeltaPct(k.daily_avg, k.hist_avg_daily) : null;
  const recentTx = data?.recent_transactions || [];
  const txCategories = useMemo(
    () => Array.from(new Set(recentTx.map((t) => t.categoria).filter(Boolean))),
    [recentTx],
  );
  const filteredTx = useMemo(() => {
    const q = txQuery.trim().toLowerCase();
    return recentTx.filter((t) => {
      if (txCategory && t.categoria !== txCategory) return false;
      if (!q) return true;
      return (
        t.concepto.toLowerCase().includes(q) ||
        t.categoria.toLowerCase().includes(q) ||
        (t.metodo || "").toLowerCase().includes(q)
      );
    });
  }, [recentTx, txQuery, txCategory]);
  const filteredTxTotal = useMemo(
    () =>
      filteredTx.reduce((acc, t) => {
        const isInc = t.tipo?.toLowerCase().includes("ingreso");
        return acc + (isInc ? t.importe : -t.importe);
      }, 0),
    [filteredTx],
  );

  return (
    <DrawerShell open={open} onClose={onClose} labelledBy="finances-drawer-title" maxWidthClass="max-w-5xl">
      <div className="flex flex-wrap items-center justify-between gap-3 px-6 py-5 border-b border-white/10">
        <div className="flex items-center gap-3">
          <div className="w-8 h-8 rounded-xl bg-emerald-500/15 border border-emerald-400/25 flex items-center justify-center text-emerald-300">
            <Wallet className="w-4 h-4" aria-hidden="true" />
          </div>
          <div>
            <h2 id="finances-drawer-title" className="font-display text-lg font-semibold tracking-tight text-white">
              Finanzas · Jaime
            </h2>
            <p className="text-xs text-slate-400">
              {data?.mode === "mock" ? "Simulador" : "Google Sheets (solo lectura)"} · Periodo {data?.selected_month || "—"}
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <select
            aria-label="Seleccionar mes financiero"
            value={selectedMonth || data?.selected_month || ""}
            onChange={(e) => onChangeMonth(e.target.value)}
            style={{ backgroundColor: "var(--surface-select)" }}
            className="border border-white/15 rounded-xl px-3 py-1.5 text-xs font-mono-tabular text-slate-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/70"
          >
            {(data?.available_months || []).map((m) => (
              <option key={m} value={m} style={{ backgroundColor: "var(--surface-select)" }}>
                {m}
              </option>
            ))}
          </select>
          <button
            type="button"
            onClick={onRefresh}
            aria-label="Actualizar métricas financieras"
            className="pressable p-2 rounded-lg text-slate-400 hover:text-white hover:bg-white/5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/70"
            title="Actualizar"
          >
            <RefreshCw className={`w-4 h-4 ${loading ? "animate-spin" : ""}`} aria-hidden="true" />
          </button>
          <button
            type="button"
            onClick={onClose}
            aria-label="Cerrar panel de finanzas"
            className="pressable p-2 rounded-lg text-slate-400 hover:text-white hover:bg-white/5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/70"
            title="Cerrar (Esc)"
          >
            <X className="w-4 h-4" aria-hidden="true" />
          </button>
        </div>
      </div>

      <div className="flex-1 overflow-y-auto px-6 py-5 space-y-6">
        {loading && !data ? (
          <div className="space-y-4 animate-pulse" aria-live="polite" aria-label="Cargando métricas financieras…">
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3.5">
              {Array.from({ length: 4 }).map((_, i) => (
                <div key={i} className="h-24 rounded-2xl border border-white/10 bg-white/[0.03]" />
              ))}
            </div>
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
              <div className="h-72 rounded-2xl border border-white/10 bg-white/[0.03]" />
              <div className="h-72 rounded-2xl border border-white/10 bg-white/[0.03]" />
            </div>
          </div>
        ) : !data || !k ? (
          <p className="text-sm text-slate-400">No hay datos financieros disponibles.</p>
        ) : (
          <div className={`space-y-6 transition-opacity duration-150 ${loading ? "opacity-65" : "opacity-100"}`}>
            {/* KPI Summary Strip with hairline dividers and vs-history deltas */}
            <div className="grid grid-cols-2 lg:grid-cols-4 gap-2.5 sm:gap-3.5">
              <div className="rounded-2xl border border-white/10 bg-white/[0.025] p-3.5 sm:p-4 relative overflow-hidden">
                <span aria-hidden="true" className="absolute inset-x-0 top-0 h-[2px] bg-gradient-to-r from-amber-400/70 to-transparent" />
                <div className="flex items-center justify-between gap-1.5">
                  <p className="text-[10.5px] sm:text-[11px] uppercase tracking-wider text-slate-400">Ingresos</p>
                  {incomeDelta && (
                    <span
                      className={`font-mono-tabular text-[10px] px-1.5 py-0.5 rounded-full ${
                        incomeDelta.diff >= 0 ? "bg-emerald-500/12 text-emerald-300" : "bg-rose-500/12 text-rose-300"
                      }`}
                    >
                      {incomeDelta.text}
                    </span>
                  )}
                </div>
                <p className="font-display font-mono-tabular text-xl sm:text-2xl font-semibold text-amber-200 mt-1.5">{eur(k.total_income)}</p>
                <p className="font-mono-tabular text-[10.5px] sm:text-[11px] text-slate-400 mt-1 truncate">
                  Hist: {eur(k.hist_avg_income)}
                </p>
              </div>

              <div className="rounded-2xl border border-white/10 bg-white/[0.025] p-3.5 sm:p-4 relative overflow-hidden">
                <span aria-hidden="true" className="absolute inset-x-0 top-0 h-[2px] bg-gradient-to-r from-rose-400/65 to-transparent" />
                <div className="flex items-center justify-between gap-1.5">
                  <p className="text-[10.5px] sm:text-[11px] uppercase tracking-wider text-slate-400">Consumo</p>
                  {consumptionDelta && (
                    <span
                      className={`font-mono-tabular text-[10px] px-1.5 py-0.5 rounded-full ${
                        consumptionDelta.diff <= 0
                          ? "bg-emerald-500/12 text-emerald-300"
                          : "bg-rose-500/12 text-rose-300"
                      }`}
                    >
                      {consumptionDelta.text}
                    </span>
                  )}
                </div>
                <p className="font-display font-mono-tabular text-xl sm:text-2xl font-semibold text-slate-100 mt-1.5">
                  {eur(k.total_consumption)}
                </p>
                <p className="font-mono-tabular text-[10.5px] sm:text-[11px] text-slate-400 mt-1 truncate">
                  {monthInProgress && k.hist_consumption_to_date
                    ? `Hist. a día ${k.elapsed_days}: ${eur(k.hist_consumption_to_date)}`
                    : `Hist: ${eur(k.hist_avg_consumption)}`}
                </p>
              </div>

              <div className="rounded-2xl border border-emerald-400/25 bg-emerald-500/[0.08] p-3.5 sm:p-4 relative overflow-hidden">
                <span aria-hidden="true" className="absolute inset-x-0 top-0 h-[2px] bg-gradient-to-r from-emerald-400/80 to-transparent" />
                <p className="text-[10.5px] sm:text-[11px] uppercase tracking-wider text-emerald-300 flex items-center gap-1">
                  <TrendingUp className="w-3.5 h-3.5 shrink-0" aria-hidden="true" /> Ahorro
                </p>
                <p className="font-display font-mono-tabular text-xl sm:text-2xl font-semibold text-emerald-300 mt-1.5">
                  {k.total_income > 0 ? `${k.savings_rate_pct.toFixed(1)}%` : "—"}
                </p>
                <p className="font-mono-tabular text-[10.5px] sm:text-[11px] text-emerald-200 mt-1 truncate">
                  {k.total_income > 0
                    ? `${eur(k.net_savings)} · Inv ${eur(k.total_investment)}`
                    : "Sin ingresos este mes todavía"}
                </p>
              </div>

              <div className="rounded-2xl border border-white/10 bg-white/[0.025] p-3.5 sm:p-4 relative overflow-hidden">
                <span aria-hidden="true" className="absolute inset-x-0 top-0 h-[2px] bg-gradient-to-r from-indigo-400/70 to-transparent" />
                <div className="flex items-center justify-between gap-1.5">
                  <p className="text-[10.5px] sm:text-[11px] uppercase tracking-wider text-slate-400">Gasto/día</p>
                  {dailyDelta && (
                    <span
                      className={`font-mono-tabular text-[10px] px-1.5 py-0.5 rounded-full ${
                        dailyDelta.diff <= 0
                          ? "bg-emerald-500/12 text-emerald-300"
                          : "bg-rose-500/12 text-rose-300"
                      }`}
                    >
                      {dailyDelta.text}
                    </span>
                  )}
                </div>
                <p className="font-display font-mono-tabular text-xl sm:text-2xl font-semibold text-slate-100 mt-1.5">{eur(k.daily_avg)}</p>
                <p className="font-mono-tabular text-[10.5px] sm:text-[11px] text-slate-400 mt-1 truncate">
                  Media hist. del mes: {eur(k.hist_avg_daily)}/día
                </p>
              </div>
            </div>

            {/* 4-Chart Grid */}
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
              <div className="rounded-2xl border border-white/10 bg-white/[0.02] p-5">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-200 mb-3">
                  Diagrama Sankey (Entradas vs Salidas)
                </h3>
                <SankeyChart data={data} />
              </div>

              <div className="rounded-2xl border border-white/10 bg-white/[0.02] p-5">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-200 mb-3">
                  Timeline Acumulativo Diario (Días 1–31)
                </h3>
                <CumulativeTimelineChart data={data} />
              </div>

              <div className="rounded-2xl border border-white/10 bg-white/[0.02] p-5 space-y-3">
                <div className="flex items-center justify-between">
                  <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
                    Categorías (Mes vs Media Histórica)
                  </h3>
                  <span className="text-[10px] text-slate-400">Sup: Mes · Inf: Hist</span>
                </div>
                <div className="space-y-2.5">
                  {topCats.map((cat) => {
                    const monthRatio = Math.min(1, Math.max(0, cat.month_total / maxCatVal));
                    const histRatio = Math.min(1, Math.max(0, cat.hist_avg / maxCatVal));
                    return (
                      <div key={cat.category} className="space-y-1">
                        <div className="flex items-center justify-between text-xs gap-2">
                          <span className="text-slate-200 font-medium truncate">{cat.category}</span>
                          <span className="font-mono-tabular text-slate-300 shrink-0">
                            {eur(cat.month_total)}{" "}
                            <span className="text-slate-400 text-[10px]">({cat.pct_of_total}%)</span>
                          </span>
                        </div>
                        <div className="space-y-1">
                          <div
                            className="h-1.5 rounded-full overflow-hidden"
                            style={{ backgroundColor: "var(--chart-bar-track)" }}
                          >
                            <div
                              className="h-full w-full rounded-full transition-transform duration-200"
                              style={{
                                transform: `scaleX(${monthRatio})`,
                                transformOrigin: "left center",
                                transitionTimingFunction: "var(--ease-out)",
                                backgroundColor: MACRO_COLORS[cat.macro_group] || "#E89B48",
                              }}
                            />
                          </div>
                          <div
                            className="h-1 rounded-full overflow-hidden"
                            style={{ backgroundColor: "var(--chart-bar-track)" }}
                          >
                            <div
                              className="h-full w-full rounded-full bg-slate-500/60 transition-transform duration-200"
                              style={{
                                transform: `scaleX(${histRatio})`,
                                transformOrigin: "left center",
                                transitionTimingFunction: "var(--ease-out)",
                              }}
                            />
                          </div>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>

              <div className="rounded-2xl border border-white/10 bg-white/[0.02] p-5 flex flex-col justify-between space-y-4">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
                  Ritmo Semanal y Días Sin Gasto
                </h3>
                <div className="space-y-4">
                  {[
                    { bucket: data.weekly_rhythm.weekday, color: "#6366F1" },
                    { bucket: data.weekly_rhythm.weekend, color: "#E89B48" },
                  ].map(({ bucket, color }) => {
                    const ratio = Math.min(1, Math.max(0, bucket.pct / 100));
                    return (
                      <div key={bucket.label} className="space-y-1.5">
                        <div className="flex items-center justify-between text-xs gap-2">
                          <span className="text-slate-200">{bucket.label}</span>
                          <span className="font-mono-tabular text-slate-300 shrink-0">
                            {eur(bucket.total)} · {bucket.pct}% ({bucket.count} movs)
                          </span>
                        </div>
                        <div
                          className="h-3 rounded-full overflow-hidden"
                          style={{ backgroundColor: "var(--chart-bar-track)" }}
                        >
                          <div
                            className="h-full w-full rounded-full transition-transform duration-200"
                            style={{
                              transform: `scaleX(${ratio})`,
                              transformOrigin: "left center",
                              transitionTimingFunction: "var(--ease-out)",
                              backgroundColor: color,
                            }}
                          />
                        </div>
                        <p className="font-mono-tabular text-[11px] text-slate-400">
                          Ticket medio: {eur(bucket.avg_ticket)}
                        </p>
                      </div>
                    );
                  })}
                </div>

                <div className="grid grid-cols-2 gap-3 pt-2 border-t border-white/10">
                  <div className="rounded-xl bg-emerald-500/10 border border-emerald-400/25 p-3">
                    <p className="text-[11px] text-emerald-300">Días sin gasto (No-Spend)</p>
                    <p className="font-mono-tabular text-xl font-semibold text-emerald-200 mt-0.5">
                      {data.weekly_rhythm.no_spend_days}{" "}
                      <span className="text-xs font-normal text-emerald-300">
                        / {data.weekly_rhythm.total_days} d
                      </span>
                    </p>
                  </div>
                  <div className="rounded-xl bg-white/[0.03] border border-white/10 p-3">
                    <p className="text-[11px] text-slate-400">Días con gasto</p>
                    <p className="font-mono-tabular text-xl font-semibold text-slate-200 mt-0.5">
                      {data.weekly_rhythm.spend_days}{" "}
                      <span className="text-xs font-normal text-slate-400">/ {data.weekly_rhythm.total_days} d</span>
                    </p>
                  </div>
                </div>
              </div>
            </div>

            {/* Recent transactions hairline ledger */}
            {recentTx.length > 0 && (
              <div className="rounded-2xl border border-white/10 bg-white/[0.02] p-5 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div className="flex items-center gap-2.5">
                    <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
                      Movimientos ({filteredTx.length}{filteredTx.length !== recentTx.length ? ` / ${recentTx.length}` : ""})
                    </h3>
                    <span
                      className={`text-[11px] font-mono-tabular px-2 py-0.5 rounded-full border ${
                        filteredTxTotal >= 0
                          ? "border-emerald-400/30 bg-emerald-500/10 text-emerald-300"
                          : "border-white/10 bg-white/[0.03] text-slate-300"
                      }`}
                    >
                      Neto: {filteredTxTotal >= 0 ? "+" : ""}
                      {eur(filteredTxTotal)}
                    </span>
                  </div>
                  <div className="flex flex-col sm:flex-row sm:items-center gap-2 w-full sm:w-auto">
                    <input
                      type="search"
                      aria-label="Filtrar movimientos por concepto o método"
                      value={txQuery}
                      onChange={(e) => setTxQuery(e.target.value)}
                      placeholder="Buscar concepto…"
                      className="w-full sm:w-44 bg-white/[0.03] border border-white/10 rounded-full px-3 py-1.5 sm:py-1 text-xs text-slate-200 placeholder-slate-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/70"
                    />
                    <select
                      aria-label="Filtrar movimientos por categoría"
                      value={txCategory}
                      onChange={(e) => setTxCategory(e.target.value)}
                      style={{ backgroundColor: "var(--surface-select)" }}
                      className="w-full sm:w-auto border border-white/15 rounded-full px-3 py-1.5 sm:py-1 text-xs text-slate-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/70"
                    >
                      <option value="">Todas las categorías</option>
                      {txCategories.map((c) => (
                        <option key={c} value={c} style={{ backgroundColor: "var(--surface-select)" }}>
                          {c}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>
                <div className="overflow-x-auto max-h-64 overflow-y-auto">
                  <table className="w-full text-xs">
                    <thead>
                      <tr className="text-left text-slate-400 border-b border-white/10">
                        <th className="py-2 pr-3 font-medium">Fecha</th>
                        <th className="py-2 pr-3 font-medium">Concepto</th>
                        <th className="py-2 pr-3 font-medium">Categoría</th>
                        <th className="py-2 pr-3 font-medium">Método</th>
                        <th className="py-2 text-right font-medium">Importe</th>
                      </tr>
                    </thead>
                    <tbody>
                      {filteredTx.length === 0 ? (
                        <tr>
                          <td colSpan={5} className="py-6 text-center text-slate-400">
                            No hay movimientos que coincidan con el filtro.
                          </td>
                        </tr>
                      ) : (
                        filteredTx.map((tx, idx) => {
                          const isIncome = tx.tipo?.toLowerCase().includes("ingreso");
                          return (
                            <tr key={`${tx.fecha}-${tx.concepto}-${idx}`} className="border-b border-white/5 last:border-0 hover:bg-white/[0.02]">
                              <td className="py-2 pr-3 font-mono-tabular text-slate-400 whitespace-nowrap">{tx.fecha}</td>
                              <td className="py-2 pr-3 text-slate-100 max-w-[220px] truncate">{tx.concepto}</td>
                              <td className="py-2 pr-3 whitespace-nowrap">
                                <span className="text-[11px] px-2 py-0.5 rounded-full bg-white/[0.04] border border-white/8 text-slate-300">
                                  {tx.categoria}
                                </span>
                              </td>
                              <td className="py-2 pr-3 text-slate-400 whitespace-nowrap">{tx.metodo}</td>
                              <td
                                className={`py-2 text-right font-mono-tabular whitespace-nowrap font-medium ${
                                  isIncome ? "text-emerald-300" : "text-slate-100"
                                }`}
                              >
                                {isIncome ? "+" : ""}
                                {eur(tx.importe)}
                              </td>
                            </tr>
                          );
                        })
                      )}
                    </tbody>
                  </table>
                </div>
              </div>
            )}
          </div>
        )}
      </div>
    </DrawerShell>
  );
};
