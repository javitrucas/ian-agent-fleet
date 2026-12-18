import React, { useEffect, useMemo, useRef, useState } from "react";
import * as echarts from "echarts";
import { Table2 } from "lucide-react";
import { useDocumentTheme, useDocumentThemeKey } from "../../hooks/useDocumentTheme";
import { echartsThemeName } from "../artifacts/EChartsArtifact";
import { prefersReducedMotion } from "../../utils/sanitize";

/**
 * One warm palette for every app-built chart (Vida, Finanzas): the series read the theme's CSS
 * variables at draw time (accent amber, terracotta, sand), so dark and light stay right without
 * per-theme hex values. Order is fixed: colour follows the series, never its rank. Every chart
 * also ships a table view, so colour is never the only way to read it.
 */
export interface ChartPalette {
  series: [string, string, string];
  /** Comparison / baseline series (e.g. "mes anterior"): recessive secondary ink. */
  muted: string;
  /** Reserved status colour for errors: always paired with the "Errores" label. */
  critical: string;
  ink: string;
  inkSecondary: string;
  grid: string;
  surface: string;
  /** Soft fill under a series (bar tracks, hover shadow). */
  track: string;
}

/** Read a theme variable now (charts must re-read it when the theme changes). */
export function cssVar(name: string, fallback: string): string {
  if (typeof document === "undefined") return fallback;
  const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return v || fallback;
}

/** Current warm palette from the theme tokens. */
export function readChartPalette(): ChartPalette {
  return {
    series: [
      cssVar("--accent-amber", "#e89b48"),
      cssVar("--accent-terracotta", "#df6c4f"),
      cssVar("--ink-amber", "#fde68a"),
    ],
    muted: cssVar("--text-muted", "#8a8174"),
    critical: cssVar("--ink-rose", "#fda4af"),
    ink: cssVar("--chart-label", "#f6f1e7"),
    inkSecondary: cssVar("--chart-tick", "#b9b0a2"),
    grid: cssVar("--chart-grid", "rgba(246, 241, 231, 0.07)"),
    surface: cssVar("--surface-select", "#18161e"),
    track: cssVar("--chart-bar-track", "rgba(246, 241, 231, 0.08)"),
  };
}

/** The palette for the current theme; recomputed when `<html data-design | data-theme>` changes. */
export function useChartPalette(): ChartPalette {
  const themeKey = useDocumentThemeKey();
  // eslint-disable-next-line react-hooks/exhaustive-deps
  return useMemo(() => readChartPalette(), [themeKey]);
}

export interface ChartTable {
  columns: string[];
  rows: Array<Array<string | number | null | undefined>>;
}

interface DataChartProps {
  /** What the chart shows (not a conclusion). Also the accessible name. */
  title: string;
  subtitle?: string;
  option: echarts.EChartsCoreOption;
  table: ChartTable;
  height?: number;
  className?: string;
}

/** Trusted, app-built ECharts (the artifact renderer strips formatters for model-made charts). */
export const DataChart: React.FC<DataChartProps> = ({ title, subtitle, option, table, height = 180, className = "" }) => {
  const theme = useDocumentTheme();
  const themeKey = useDocumentThemeKey();
  const hostRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<echarts.ECharts | null>(null);
  const [showTable, setShowTable] = useState(false);

  useEffect(() => {
    const el = hostRef.current;
    if (!el || showTable) return;
    const instance = echarts.init(el, echartsThemeName(themeKey, theme));
    chartRef.current = instance;
    const observer = new ResizeObserver(() => instance.resize());
    observer.observe(el);
    return () => {
      observer.disconnect();
      instance.dispose();
      chartRef.current = null;
    };
  }, [theme, themeKey, showTable]);

  useEffect(() => {
    const instance = chartRef.current;
    if (!instance) return;
    instance.setOption({ animation: !prefersReducedMotion(), ...option } as echarts.EChartsCoreOption, true);
  }, [option, theme, themeKey, showTable]);

  return (
    <figure className={`min-w-0 ${className}`}>
      <figcaption className="flex items-start justify-between gap-2">
        <span className="min-w-0">
          <span className="block text-[12px] font-medium text-fg">{title}</span>
          {subtitle && <span className="block text-[11px] text-fg-2">{subtitle}</span>}
        </span>
        <button
          type="button"
          onClick={() => setShowTable((v) => !v)}
          aria-pressed={showTable}
          className="pressable shrink-0 inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10.5px] text-fg-2 hover:text-fg hover:bg-fg/[0.06] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70"
        >
          <Table2 className="w-3 h-3" aria-hidden="true" />
          {showTable ? "Gráfica" : "Tabla"}
        </button>
      </figcaption>
      {showTable ? (
        <div className="mt-2 max-h-[240px] overflow-auto rounded-xl border border-fg/[0.06]">
          <table className="w-full text-[11px] font-mono-tabular">
            <thead className="sticky top-0 bg-popover text-fg-2">
              <tr>
                {table.columns.map((c) => (
                  <th key={c} scope="col" className="text-left font-medium px-2 py-1">
                    {c}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="text-fg">
              {table.rows.map((row, i) => (
                <tr key={i} className="border-t border-fg/[0.04]">
                  {row.map((cell, j) => (
                    <td key={j} className="px-2 py-1 whitespace-nowrap">
                      {cell === null || cell === undefined || cell === "" ? "—" : cell}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div ref={hostRef} role="img" aria-label={title} style={{ height, width: "100%" }} className="mt-1" />
      )}
    </figure>
  );
};

// -- option helpers ----------------------------------------------------------------------------

const MONTHS = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"];

/** "2026-12-14" → "14 dic" (from the string itself, never a shifted Date). */
export function shortDay(iso: string): string {
  const [, m, d] = iso.slice(0, 10).split("-").map(Number);
  return `${d} ${MONTHS[(m || 1) - 1]}`;
}

export function fmtNumber(v: number, digits = 0): string {
  return v.toLocaleString("es-ES", { maximumFractionDigits: digits, minimumFractionDigits: 0 });
}

export function baseGrid(extra: Record<string, unknown> = {}): Record<string, unknown> {
  return { left: 12, right: 10, top: 14, bottom: 4, containLabel: true, ...extra };
}

/** Category x-axis with sparse, non-colliding labels. */
export function dayAxis(p: ChartPalette, labels: string[]): Record<string, unknown> {
  return {
    type: "category",
    data: labels,
    axisLabel: { color: p.inkSecondary, fontSize: 10, hideOverlap: true },
    axisLine: { lineStyle: { color: p.grid } },
    axisTick: { show: false },
  };
}

export function valueAxis(p: ChartPalette, formatter?: (v: number) => string): Record<string, unknown> {
  return {
    type: "value",
    splitNumber: 3,
    axisLabel: { color: p.inkSecondary, fontSize: 10, formatter: formatter ?? ((v: number) => fmtNumber(v)) },
    splitLine: { lineStyle: { color: p.grid, type: "dashed" } },
  };
}

/** Thin bars, 4 px rounded data-end, 2 px gap between neighbours. */
export function barSeries(name: string, data: Array<number | null>, color: string, extra: Record<string, unknown> = {}) {
  return {
    name,
    type: "bar",
    data,
    barMaxWidth: 18,
    barCategoryGap: "30%",
    itemStyle: { color, borderRadius: [4, 4, 0, 0] },
    emphasis: { focus: "none", itemStyle: { opacity: 0.85 } },
    ...extra,
  };
}

/** 2 px line, markers only on hover (≥ 8 px). */
export function lineSeries(name: string, data: Array<number | null>, color: string, extra: Record<string, unknown> = {}) {
  return {
    name,
    type: "line",
    data,
    smooth: false,
    connectNulls: false,
    symbol: "circle",
    symbolSize: 8,
    showSymbol: false,
    lineStyle: { width: 2, color },
    itemStyle: { color },
    emphasis: { focus: "none" },
    ...extra,
  };
}

export function axisTooltip(p: ChartPalette, valueFormatter?: (v: number) => string): Record<string, unknown> {
  return {
    trigger: "axis",
    axisPointer: { type: "line", lineStyle: { color: p.inkSecondary, width: 1, type: "dashed" } },
    ...(valueFormatter
      ? { valueFormatter: (v: unknown) => (typeof v === "number" ? valueFormatter(v) : "—") }
      : {}),
  };
}

export function legend(p: ChartPalette): Record<string, unknown> {
  return {
    top: 0,
    right: 0,
    itemWidth: 10,
    itemHeight: 10,
    icon: "roundRect",
    textStyle: { color: p.inkSecondary, fontSize: 10 },
  };
}
