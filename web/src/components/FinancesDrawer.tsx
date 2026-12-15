import React, { useEffect, useMemo, useState } from "react";
import { Search, Wallet } from "lucide-react";
import type { FinancesDashboardResponse, SankeyLink } from "../types";
import { DrawerShell } from "./uiMotion";
import { Button, Card, DrawerHeader, EmptyState, SectionLabel } from "./ui/kit";
import { fmtDate, fmtMoney, fmtNumber, plural } from "../utils/format";

interface FinancesDrawerProps {
  open: boolean;
  loading: boolean;
  data: FinancesDashboardResponse | null;
  selectedMonth: string;
  onChangeMonth: (month: string) => void;
  onRefresh: () => void;
  onClose: () => void;
}

const FOCUS = "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70";
const INPUT = `bg-well border border-line rounded-xl px-3 min-h-[38px] text-[13px] text-fg placeholder:text-fg-3 ${FOCUS}`;

const eur = (v: number) => fmtMoney(v);
const eur0 = (v: number) => fmtMoney(v, "EUR", 0);

const MONTH_FMT = new Intl.DateTimeFormat("es-ES", { month: "long" });

/** "2026-12" → "Diciembre 2026" */
function monthLabel(ym: string): string {
  if (!/^\d{4}-\d{2}$/.test(ym)) return ym;
  const [y, m] = ym.split("-").map(Number);
  const name = MONTH_FMT.format(new Date(y, m - 1, 15));
  return `${name.charAt(0).toUpperCase()}${name.slice(1)} ${y}`;
}

function truncateLabel(text: string, maxLen = 16): string {
  return text.length > maxLen ? `${text.slice(0, maxLen - 1)}…` : text;
}

function deltaPct(current: number, baseline: number): { text: string; diff: number } | null {
  if (!baseline || baseline <= 0) return null;
  const pct = ((current - baseline) / baseline) * 100;
  return { text: `${pct >= 0 ? "+" : "−"}${fmtNumber(Math.abs(pct))} % vs. media`, diff: pct };
}

/** Width of a chart's box, so SVG units ≈ CSS pixels and labels keep a readable size on a phone. */
function useBoxWidth(min: number, max: number): [(el: HTMLDivElement | null) => void, number] {
  const [el, setEl] = useState<HTMLDivElement | null>(null);
  const [w, setW] = useState(max);
  useEffect(() => {
    if (!el) return;
    const update = () => setW(Math.round(Math.min(max, Math.max(min, el.clientWidth || max))));
    update();
    const ro = new ResizeObserver(update);
    ro.observe(el);
    return () => ro.disconnect();
  }, [el, min, max]);
  return [setEl, w];
}

/** One warm palette shared with the Vida charts: theme variables, so both themes work. */
const MACRO_COLORS: Record<string, string> = {
  "Gastos Fijos": "var(--accent-terracotta)",
  "Gastos Variables": "var(--accent-amber)",
  "Inversión y Ahorro": "var(--ink-emerald)",
  "Ahorro Líquido": "var(--ink-cyan)",
  Ingresos: "var(--ink-amber)",
};
const FALLBACK_COLOR = "var(--text-muted)";

const DeltaChip: React.FC<{ delta: { text: string; diff: number } | null; lowerIsBetter?: boolean }> = ({ delta, lowerIsBetter }) => {
  if (!delta) return null;
  const good = lowerIsBetter ? delta.diff <= 0 : delta.diff >= 0;
  return (
    <span
      className={`text-[10.5px] font-medium px-1.5 py-0.5 rounded-md whitespace-nowrap ${
        good ? "bg-emerald-500/12 text-ink-emerald" : "bg-rose-500/12 text-ink-rose"
      }`}
    >
      {delta.text}
    </span>
  );
};

const Kpi: React.FC<{ label: string; value: string; caption: string; chip?: React.ReactNode; muted?: boolean }> = ({
  label,
  value,
  caption,
  chip,
  muted,
}) => (
  <Card className="p-4 min-w-0 flex flex-col gap-1.5">
    <SectionLabel right={chip}>{label}</SectionLabel>
    <p className={`font-display text-xl sm:text-2xl font-semibold tabular-nums leading-tight ${muted ? "text-fg-3" : "text-fg"}`}>{value}</p>
    <p className="text-xs text-fg-2 leading-snug">{caption}</p>
  </Card>
);

/** Flow: income (or the month's spending) → macro groups → categories. */
const SankeyChart: React.FC<{ data: FinancesDashboardResponse }> = ({ data }) => {
  const [activeIdx, setActiveIdx] = useState<number | null>(null);
  const { nodes, links } = data.sankey;
  const [boxRef, boxW] = useBoxWidth(320, 560);

  const layout = useMemo(() => {
    if (!nodes.length || !links.length) return null;

    const width = boxW;
    const height = 280;
    const padY = 14;
    const usableH = height - padY * 2;
    const colX = [8, Math.round(width * 0.33), Math.round(width * 0.66)];
    const nodeW = 10;

    const cols: Record<number, typeof nodes> = { 0: [], 1: [], 2: [] };
    for (const n of nodes) (cols[n.column] || (cols[n.column] = [])).push(n);

    const nodeValue = new Map<string, number>();
    for (const l of links) {
      if (l.source === "Ingresos") nodeValue.set("Ingresos", (nodeValue.get("Ingresos") || 0) + l.value);
      nodeValue.set(l.target, (nodeValue.get(l.target) || 0) + l.value);
    }

    const totalIncome = Math.max(1, nodeValue.get("Ingresos") || 0);
    const maxColSum = Math.max(1, ...[0, 1, 2].map((c) => cols[c].reduce((acc, n) => acc + (nodeValue.get(n.id) || 0), 0)));

    const nodePos = new Map<string, { x: number; y: number; h: number; color: string; val: number; label: string; column: number }>();
    for (const colIdx of [0, 1, 2]) {
      const list = cols[colIdx];
      const gap = list.length > 1 ? 7 : 0;
      const scale = (usableH - gap * Math.max(0, list.length - 1)) / maxColSum;
      let curY = padY;
      for (const n of list) {
        const val = nodeValue.get(n.id) || 0;
        const h = Math.max(6, val * scale);
        const color =
          MACRO_COLORS[n.id] || MACRO_COLORS[links.find((lk) => lk.target === n.id)?.source || ""] || FALLBACK_COLOR;
        nodePos.set(n.id, { x: colX[colIdx], y: curY, h, color, val, label: n.label, column: colIdx });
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
        const thicknessSrc = (lk.value / Math.max(1, src.val)) * src.h;
        const thicknessTgt = (lk.value / Math.max(1, tgt.val)) * tgt.h;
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
          sourceLabel: src.label,
          targetLabel: tgt.label,
          pct: fmtNumber((lk.value / totalIncome) * 100, 1),
        };
      })
      .filter((x): x is NonNullable<typeof x> => x !== null);

    // Labels never overlap: within a column each sits at least 16 units below the previous one.
    const labelY = new Map<string, number>();
    let bottom = height;
    for (const colIdx of [0, 1, 2]) {
      let prev = -Infinity;
      for (const n of cols[colIdx]) {
        const pos = nodePos.get(n.id);
        if (!pos) continue;
        const y = Math.max(pos.y + pos.h / 2, prev + 16);
        labelY.set(n.id, y);
        prev = y;
        bottom = Math.max(bottom, y + 10);
      }
    }

    return { width, height: bottom, nodeW, nodePos: Array.from(nodePos.entries()), labelY, computedLinks };
  }, [nodes, links, boxW]);

  if (!layout) return <EmptyState title="Aún no hay movimientos este mes" />;

  const active = activeIdx !== null ? layout.computedLinks.find((l) => l.idx === activeIdx) || null : null;

  return (
    <div ref={boxRef} className="space-y-2">
      <p className="min-h-[18px] text-xs text-fg-2">
        {active ? (
          <>
            {active.sourceLabel} → {active.targetLabel}: <span className="text-fg font-medium tabular-nums">{eur(active.lk.value)}</span> ({active.pct} %)
          </>
        ) : (
          "Pasa el dedo o el ratón por un flujo para ver el importe."
        )}
      </p>
      <svg viewBox={`0 0 ${layout.width} ${layout.height}`} className="w-full h-auto" role="img" aria-label="Diagrama de flujo del dinero del mes">
        {layout.computedLinks.map((item) => {
          const isSelected = activeIdx === item.idx;
          const isDimmed = activeIdx !== null && !isSelected;
          return (
            <path
              key={`${item.lk.source}-${item.lk.target}`}
              d={item.pathD}
              style={{ fill: item.color }}
              fillOpacity={isSelected ? 0.6 : isDimmed ? 0.08 : 0.28}
              tabIndex={0}
              role="button"
              aria-label={`${item.sourceLabel} hacia ${item.targetLabel}: ${eur(item.lk.value)} (${item.pct} %)`}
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
              <title>{`${item.sourceLabel} → ${item.targetLabel}: ${eur(item.lk.value)} (${item.pct} %)`}</title>
            </path>
          );
        })}
        {layout.nodePos.map(([id, n]) => (
          <g key={id}>
            <rect x={n.x} y={n.y} width={layout.nodeW} height={n.h} rx={3} style={{ fill: n.color }} />
            <text
              x={n.x + layout.nodeW + 6}
              y={layout.labelY.get(id) ?? n.y + n.h / 2}
              dominantBaseline="middle"
              style={{ fill: "var(--chart-label)", fontSize: 12 }}
              className="font-medium"
            >
              <title>{`${n.label} (${eur(n.val)})`}</title>
              {truncateLabel(n.label, layout.width < 400 ? 11 : n.column === 2 ? 14 : 16)}
              <tspan style={{ fill: "var(--chart-tick)" }}> {eur0(n.val)}</tspan>
            </text>
          </g>
        ))}
      </svg>
    </div>
  );
};

/** Cumulative spend of the month vs. the historical average, with daily spend as soft bars. */
const CumulativeChart: React.FC<{ data: FinancesDashboardResponse }> = ({ data }) => {
  const [activeDay, setActiveDay] = useState<number | null>(null);
  const pts = data.daily_timeline;
  const [boxRef, boxW] = useBoxWidth(320, 560);

  const chart = useMemo(() => {
    if (!pts.length) return null;
    const width = boxW;
    const height = 220;
    const padL = 56;
    const padR = 12;
    const padT = 14;
    const padB = 26;
    const plotW = width - padL - padR;
    const plotH = height - padT - padB;
    const maxY = Math.max(100, ...pts.map((p) => Math.max(p.cumulative_spend ?? 0, p.hist_avg_cumulative)));
    const maxDaily = Math.max(10, ...pts.map((p) => p.daily_spend));
    const xForDay = (day: number) => padL + ((day - 1) / Math.max(1, pts.length - 1)) * plotW;
    const yForVal = (val: number) => padT + plotH - (val / maxY) * plotH;
    const histPath = pts.map((p, i) => `${i === 0 ? "M" : "L"} ${xForDay(p.day).toFixed(1)} ${yForVal(p.hist_avg_cumulative).toFixed(1)}`).join(" ");
    const curPts = pts.filter((p) => p.cumulative_spend !== null);
    const curPath = curPts.map((p, i) => `${i === 0 ? "M" : "L"} ${xForDay(p.day).toFixed(1)} ${yForVal(p.cumulative_spend!).toFixed(1)}`).join(" ");
    const areaPath =
      curPts.length > 0
        ? `${curPath} L ${xForDay(curPts[curPts.length - 1].day).toFixed(1)} ${(padT + plotH).toFixed(1)} L ${xForDay(curPts[0].day).toFixed(1)} ${(padT + plotH).toFixed(1)} Z`
        : "";
    return { width, height, padL, padR, padT, plotH, maxY, maxDaily, histPath, curPts, curPath, areaPath, xForDay, yForVal };
  }, [pts, boxW]);

  if (!chart) return <EmptyState title="Sin datos diarios" />;

  const hovered = activeDay !== null ? pts.find((p) => p.day === activeDay) || null : null;
  const shown = hovered || chart.curPts[chart.curPts.length - 1] || pts[0];

  return (
    <div ref={boxRef} className="space-y-2">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-fg-2">
        <span className="flex items-center gap-1.5">
          <span className="w-3 h-0.5 rounded-full inline-block" style={{ backgroundColor: "var(--accent-amber)" }} aria-hidden="true" /> Este mes
        </span>
        <span className="flex items-center gap-1.5">
          <span className="w-3 border-t border-dashed border-fg-3 inline-block" aria-hidden="true" /> Media habitual
        </span>
        <span className="flex items-center gap-1.5">
          <span className="w-2 h-2.5 rounded-sm inline-block" style={{ backgroundColor: "color-mix(in srgb, var(--accent-terracotta) 45%, transparent)" }} aria-hidden="true" /> Gasto del día
        </span>
      </div>
      {shown && (
        <p className="text-xs text-fg-2 min-h-[18px]">
          Día {shown.day}: <span className="text-fg font-medium tabular-nums">{eur(shown.daily_spend)}</span> · acumulado{" "}
          <span className="text-fg font-medium tabular-nums">{shown.cumulative_spend !== null ? eur(shown.cumulative_spend) : "—"}</span> (media{" "}
          <span className="tabular-nums">{eur(shown.hist_avg_cumulative)}</span>)
        </p>
      )}

      <svg viewBox={`0 0 ${chart.width} ${chart.height}`} className="w-full h-auto" role="img" aria-label="Gasto acumulado del mes frente a la media habitual">
        <defs>
          <linearGradient id="finCumArea" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" style={{ stopColor: "var(--accent-amber)", stopOpacity: 0.28 }} />
            <stop offset="100%" style={{ stopColor: "var(--accent-amber)", stopOpacity: 0 }} />
          </linearGradient>
        </defs>

        {[0, 0.5, 1].map((frac) => {
          const val = chart.maxY * frac;
          const y = chart.yForVal(val);
          return (
            <g key={frac}>
              <line x1={chart.padL} y1={y} x2={chart.width - chart.padR} y2={y} style={{ stroke: "var(--chart-grid)" }} />
              <text x={chart.padL - 8} y={y} textAnchor="end" dominantBaseline="middle" style={{ fill: "var(--chart-tick)", fontSize: 12 }} className="font-mono-tabular">
                {eur0(val)}
              </text>
            </g>
          );
        })}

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
              style={{ fill: "color-mix(in srgb, var(--accent-terracotta) 45%, transparent)" }}
            />
          );
        })}

        {chart.areaPath && <path d={chart.areaPath} fill="url(#finCumArea)" />}
        <path d={chart.histPath} fill="none" style={{ stroke: "var(--chart-tick)" }} strokeWidth="1.5" strokeDasharray="4 4" />
        {chart.curPath && <path d={chart.curPath} fill="none" style={{ stroke: "var(--accent-amber)" }} strokeWidth="2.5" strokeLinecap="round" />}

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
              {isActive && <line x1={x} y1={chart.padT} x2={x} y2={chart.padT + chart.plotH} style={{ stroke: "var(--chart-tick)" }} strokeDasharray="3 3" />}
              {isActive && p.cumulative_spend !== null && (
                <circle cx={x} cy={chart.yForVal(p.cumulative_spend)} r={4.5} style={{ fill: "var(--accent-amber)" }} />
              )}
              {(p.day === 1 || (p.day % 5 === 0 && pts.length - p.day >= 2) || p.day === pts.length) && (
                <text x={x} y={chart.height - 6} textAnchor="middle" style={{ fill: "var(--chart-tick)", fontSize: 12 }} className="font-mono-tabular">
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

const TX_PREVIEW = 12;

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
  const [showAllTx, setShowAllTx] = useState(false);

  const k = data?.kpis;
  const topCats = (data?.category_comparison || []).slice(0, 8);
  const maxCatVal = Math.max(1, ...topCats.map((c) => Math.max(c.month_total, c.hist_avg)));
  const monthInProgress = Boolean(k && k.elapsed_days && k.days_in_month && k.elapsed_days < k.days_in_month);
  const hasIncome = Boolean(k && k.total_income > 0);
  // Mes en curso sin ingresos: la nómina suele llegar al final; "-100 %" asustaría sin motivo.
  const incomeDelta = k && !(monthInProgress && k.total_income <= 0) ? deltaPct(k.total_income, k.hist_avg_income) : null;
  const consumptionBaseline = k && monthInProgress && k.hist_consumption_to_date ? k.hist_consumption_to_date : k?.hist_avg_consumption ?? 0;
  const consumptionDelta = k ? deltaPct(k.total_consumption, consumptionBaseline) : null;
  const dailyDelta = k ? deltaPct(k.daily_avg, k.hist_avg_daily) : null;
  const recentTx = useMemo(() => data?.recent_transactions || [], [data]);
  const txCategories = useMemo(() => Array.from(new Set(recentTx.map((t) => t.categoria).filter(Boolean))), [recentTx]);
  const filteredTx = useMemo(() => {
    const q = txQuery.trim().toLowerCase();
    return recentTx.filter((t) => {
      if (txCategory && t.categoria !== txCategory) return false;
      if (!q) return true;
      return t.concepto.toLowerCase().includes(q) || t.categoria.toLowerCase().includes(q) || (t.metodo || "").toLowerCase().includes(q);
    });
  }, [recentTx, txQuery, txCategory]);
  const filteredTxTotal = useMemo(
    () => filteredTx.reduce((acc, t) => acc + (t.tipo?.toLowerCase().includes("ingreso") ? t.importe : -t.importe), 0),
    [filteredTx],
  );
  const visibleTx = showAllTx ? filteredTx : filteredTx.slice(0, TX_PREVIEW);
  const month = selectedMonth || data?.selected_month || "";

  return (
    <DrawerShell open={open} onClose={onClose} labelledBy="finances-drawer-title" maxWidthClass="max-w-5xl">
      <DrawerHeader
        id="finances-drawer-title"
        icon={Wallet}
        tint="emerald"
        title="Finanzas"
        subtitle={data?.mode === "mock" ? "Simulador" : "Google Sheets · solo lectura"}
        onRefresh={onRefresh}
        refreshing={loading}
        onClose={onClose}
        actions={
          (data?.available_months?.length || 0) > 0 ? (
            <select
              aria-label="Mes"
              value={month}
              onChange={(e) => onChangeMonth(e.target.value)}
              className={`bg-popover border border-line rounded-xl px-2.5 min-h-[38px] text-[13px] text-fg mr-1 ${FOCUS}`}
            >
              {(data?.available_months || []).map((m) => (
                <option key={m} value={m} style={{ backgroundColor: "var(--surface-select)" }}>
                  {monthLabel(m)}
                </option>
              ))}
            </select>
          ) : null
        }
      />

      <div className="flex-1 overflow-y-auto px-4 sm:px-6 py-4 sm:py-5">
        {loading && !data ? (
          <div className="space-y-3 animate-pulse" aria-live="polite" aria-label="Cargando finanzas…">
            <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
              {Array.from({ length: 4 }).map((_, i) => (
                <div key={i} className="h-24 rounded-2xl border border-line bg-surface" />
              ))}
            </div>
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
              <div className="h-72 rounded-2xl border border-line bg-surface" />
              <div className="h-72 rounded-2xl border border-line bg-surface" />
            </div>
          </div>
        ) : !data || !k ? (
          <EmptyState icon={Wallet} title="No hay datos de finanzas" hint="Revisa la conexión con la hoja de cálculo en Ajustes." />
        ) : (
          <div className={`space-y-3 sm:space-y-4 transition-opacity duration-150 ${loading ? "opacity-65" : "opacity-100"}`}>
            <h3 className="font-display text-lg font-semibold text-fg first-letter:uppercase">
              {monthLabel(data.selected_month)}
              {monthInProgress && k.elapsed_days ? (
                <span className="ml-2 font-sans text-xs font-normal text-fg-3">
                  día {k.elapsed_days} de {k.days_in_month}
                </span>
              ) : null}
            </h3>

            <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
              <Kpi
                label="Ingresos"
                value={eur(k.total_income)}
                muted={!hasIncome}
                caption={hasIncome ? `Media: ${eur(k.hist_avg_income)}` : `Aún no han entrado este mes · media ${eur0(k.hist_avg_income)}`}
                chip={<DeltaChip delta={incomeDelta} />}
              />
              <Kpi
                label="Gasto"
                value={eur(k.total_consumption)}
                caption={
                  monthInProgress && k.hist_consumption_to_date
                    ? `A estas alturas sueles llevar ${eur0(k.hist_consumption_to_date)}`
                    : `Media: ${eur(k.hist_avg_consumption)}`
                }
                chip={<DeltaChip delta={consumptionDelta} lowerIsBetter />}
              />
              <Kpi
                label="Ahorro"
                value={hasIncome ? `${fmtNumber(k.savings_rate_pct, 1)} %` : "—"}
                muted={!hasIncome}
                caption={
                  hasIncome
                    ? `${eur(k.net_savings)} ahorrados${k.total_investment ? ` · ${eur(k.total_investment)} invertidos` : ""}`
                    : "Se calcula cuando entren los ingresos"
                }
              />
              <Kpi
                label="Por día"
                value={eur(k.daily_avg)}
                caption={`Lo habitual: ${eur(k.hist_avg_daily)} al día`}
                chip={<DeltaChip delta={dailyDelta} lowerIsBetter />}
              />
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-2 gap-3 items-start">
              <Card className="p-4 space-y-3 min-w-0">
                <SectionLabel>{hasIncome ? "De dónde viene y a dónde va" : "En qué se ha ido el dinero"}</SectionLabel>
                <SankeyChart data={data} />
              </Card>

              <Card className="p-4 space-y-3 min-w-0">
                <SectionLabel>Gasto acumulado del mes</SectionLabel>
                <CumulativeChart data={data} />
              </Card>

              <Card className="p-4 space-y-3 min-w-0">
                <SectionLabel right={<span className="text-[11px] text-fg-3">barra fina: media</span>}>Por categoría</SectionLabel>
                {topCats.length === 0 ? (
                  <EmptyState title="Sin gastos por categoría" />
                ) : (
                  <ul className="space-y-2.5">
                    {topCats.map((cat) => {
                      const monthRatio = Math.min(1, Math.max(0, cat.month_total / maxCatVal));
                      const histRatio = Math.min(1, Math.max(0, cat.hist_avg / maxCatVal));
                      return (
                        <li key={cat.category} className="space-y-1">
                          <div className="flex items-center justify-between text-xs gap-2">
                            <span className="text-fg font-medium truncate">{cat.category}</span>
                            <span className="text-fg-2 shrink-0 tabular-nums">
                              <span className="text-fg">{eur(cat.month_total)}</span> · {fmtNumber(cat.pct_of_total, 1)} %
                            </span>
                          </div>
                          <div className="h-1.5 rounded-full overflow-hidden" style={{ backgroundColor: "var(--chart-bar-track)" }}>
                            <div
                              className="h-full w-full rounded-full transition-transform duration-200"
                              style={{
                                transform: `scaleX(${monthRatio})`,
                                transformOrigin: "left center",
                                transitionTimingFunction: "var(--ease-out)",
                                backgroundColor: MACRO_COLORS[cat.macro_group] || "var(--accent-amber)",
                              }}
                            />
                          </div>
                          <div className="h-[3px] rounded-full overflow-hidden" style={{ backgroundColor: "var(--chart-bar-track)" }}>
                            <div
                              className="h-full w-full rounded-full bg-fg-3/60 transition-transform duration-200"
                              style={{ transform: `scaleX(${histRatio})`, transformOrigin: "left center", transitionTimingFunction: "var(--ease-out)" }}
                            />
                          </div>
                        </li>
                      );
                    })}
                  </ul>
                )}
              </Card>

              <Card className="p-4 space-y-4 min-w-0">
                <SectionLabel>Cuándo gastas</SectionLabel>
                <div className="space-y-3">
                  {[
                    { bucket: data.weekly_rhythm.weekday, color: "var(--accent-amber)" },
                    { bucket: data.weekly_rhythm.weekend, color: "var(--accent-terracotta)" },
                  ].map(({ bucket, color }) => (
                    <div key={bucket.label} className="space-y-1.5">
                      <div className="flex items-center justify-between text-xs gap-2">
                        <span className="text-fg">{bucket.label}</span>
                        <span className="text-fg-2 shrink-0 tabular-nums">
                          <span className="text-fg">{eur(bucket.total)}</span> · {fmtNumber(bucket.pct)} %
                        </span>
                      </div>
                      <div className="h-2 rounded-full overflow-hidden" style={{ backgroundColor: "var(--chart-bar-track)" }}>
                        <div
                          className="h-full w-full rounded-full transition-transform duration-200"
                          style={{
                            transform: `scaleX(${Math.min(1, Math.max(0, bucket.pct / 100))})`,
                            transformOrigin: "left center",
                            transitionTimingFunction: "var(--ease-out)",
                            backgroundColor: color,
                          }}
                        />
                      </div>
                      <p className="text-[11px] text-fg-2">
                        {plural(bucket.count, "movimiento", "movimientos")} · ticket medio {eur(bucket.avg_ticket)}
                      </p>
                    </div>
                  ))}
                </div>
                <div className="grid grid-cols-2 gap-3 pt-3 border-t border-line">
                  <div>
                    <p className="text-xs text-fg-2">Días sin gastar</p>
                    <p className="font-display text-xl font-semibold text-fg tabular-nums mt-0.5">
                      {data.weekly_rhythm.no_spend_days} <span className="font-sans text-xs font-normal text-fg-3">de {data.weekly_rhythm.total_days}</span>
                    </p>
                  </div>
                  <div>
                    <p className="text-xs text-fg-2">Días con gasto</p>
                    <p className="font-display text-xl font-semibold text-fg tabular-nums mt-0.5">
                      {data.weekly_rhythm.spend_days} <span className="font-sans text-xs font-normal text-fg-3">de {data.weekly_rhythm.total_days}</span>
                    </p>
                  </div>
                </div>
              </Card>
            </div>

            {recentTx.length > 0 && (
              <Card className="p-4 space-y-3 min-w-0">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <SectionLabel
                    right={
                      <span className="text-xs text-fg-2 tabular-nums">
                        neto {filteredTxTotal >= 0 ? "+" : ""}
                        {eur(filteredTxTotal)}
                      </span>
                    }
                  >
                    Movimientos · {filteredTx.length}
                    {filteredTx.length !== recentTx.length ? ` de ${recentTx.length}` : ""}
                  </SectionLabel>
                </div>
                <div className="flex flex-col sm:flex-row gap-2">
                  <label className="relative flex-1">
                    <span className="sr-only">Buscar movimientos</span>
                    <Search className="w-3.5 h-3.5 text-fg-3 absolute left-3 top-1/2 -translate-y-1/2" aria-hidden="true" />
                    <input
                      type="search"
                      value={txQuery}
                      onChange={(e) => setTxQuery(e.target.value)}
                      placeholder="Buscar concepto o método…"
                      className={`w-full pl-8 ${INPUT}`}
                    />
                  </label>
                  <select
                    aria-label="Filtrar por categoría"
                    value={txCategory}
                    onChange={(e) => setTxCategory(e.target.value)}
                    className={`sm:w-52 bg-popover border border-line rounded-xl px-3 min-h-[38px] text-[13px] text-fg ${FOCUS}`}
                  >
                    <option value="">Todas las categorías</option>
                    {txCategories.map((c) => (
                      <option key={c} value={c} style={{ backgroundColor: "var(--surface-select)" }}>
                        {c}
                      </option>
                    ))}
                  </select>
                </div>

                <table className="w-full text-[13px]">
                  <thead>
                    <tr className="text-left text-xs text-fg-3 border-b border-line">
                      <th scope="col" className="py-2 pr-3 font-medium">Fecha</th>
                      <th scope="col" className="py-2 pr-3 font-medium">Concepto</th>
                      <th scope="col" className="py-2 pr-3 font-medium hidden sm:table-cell">Categoría</th>
                      <th scope="col" className="py-2 pr-3 font-medium hidden md:table-cell">Método</th>
                      <th scope="col" className="py-2 pl-2 text-right font-medium">Importe</th>
                    </tr>
                  </thead>
                  <tbody>
                    {filteredTx.length === 0 ? (
                      <tr>
                        <td colSpan={5} className="py-6 text-center text-fg-2">
                          Ningún movimiento coincide con el filtro.
                        </td>
                      </tr>
                    ) : (
                      visibleTx.map((tx, idx) => {
                        const isIncome = tx.tipo?.toLowerCase().includes("ingreso");
                        return (
                          <tr key={`${tx.fecha}-${tx.concepto}-${idx}`} className="border-b border-line last:border-0 align-top">
                            <td className="py-2 pr-3 text-fg-2 whitespace-nowrap tabular-nums">{tx.fecha ? fmtDate(tx.fecha) : "—"}</td>
                            <td className="py-2 pr-3 text-fg min-w-0">
                              <span className="line-clamp-2 break-words">{tx.concepto}</span>
                              <span className="sm:hidden block text-[11px] text-fg-3 mt-0.5">{tx.categoria}</span>
                            </td>
                            <td className="py-2 pr-3 whitespace-nowrap hidden sm:table-cell">
                              <span className="text-[11px] px-2 py-0.5 rounded-md bg-fg/[0.05] text-fg-2">{tx.categoria}</span>
                            </td>
                            <td className="py-2 pr-3 text-fg-2 whitespace-nowrap hidden md:table-cell">{tx.metodo || "—"}</td>
                            <td className={`py-2 pl-2 text-right whitespace-nowrap font-medium tabular-nums ${isIncome ? "text-ink-emerald" : "text-fg"}`}>
                              {isIncome ? "+" : ""}
                              {eur(tx.importe)}
                            </td>
                          </tr>
                        );
                      })
                    )}
                  </tbody>
                </table>
                {filteredTx.length > TX_PREVIEW && (
                  <div className="flex justify-center">
                    <Button size="sm" variant="ghost" onClick={() => setShowAllTx((v) => !v)}>
                      {showAllTx ? "Ver menos" : `Ver los ${filteredTx.length}`}
                    </Button>
                  </div>
                )}
              </Card>
            )}
          </div>
        )}
      </div>
    </DrawerShell>
  );
};
