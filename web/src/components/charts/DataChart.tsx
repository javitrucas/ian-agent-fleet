import React, { useEffect, useRef, useState } from "react";
import * as echarts from "echarts";
import { Table2 } from "lucide-react";
import { useDocumentTheme } from "../../hooks/useDocumentTheme";
import { ensureTeatroThemes } from "../artifacts/EChartsArtifact";
import { prefersReducedMotion } from "../../utils/sanitize";

/**
 * Chart colours, validated with the dataviz validator against this app's chart surfaces
 * (dark #14121a, light #faf7f0): slots 1-3 pass band / chroma / CVD (ΔE ≥ 12.6) / normal-vision
 * in both modes. Light slots 2-3 sit below 3:1 contrast, so every chart ships a table view.
 * Order is fixed: colour follows the series, never its rank.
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
}

const DARK: ChartPalette = {
  series: ["#338ced", "#e76624", "#00a888"],
  muted: "#8a8494",
  critical: "#dc3c3d",
  ink: "#f6f1e7",
  inkSecondary: "#b9b0a2",
  grid: "rgba(246, 241, 231, 0.07)",
  surface: "#14121a",
};

const LIGHT: ChartPalette = {
  series: ["#257de0", "#f47230", "#00b894"],
  muted: "#8f877c",
  critical: "#dc3c3d",
  ink: "#1c1917",
  inkSecondary: "#57534e",
  grid: "rgba(28, 25, 23, 0.09)",
  surface: "#faf7f0",
};

export function useChartPalette(): ChartPalette {
  return useDocumentTheme() === "light" ? LIGHT : DARK;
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
  const hostRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<echarts.ECharts | null>(null);
  const [showTable, setShowTable] = useState(false);

  useEffect(() => {
    const el = hostRef.current;
    if (!el || showTable) return;
    ensureTeatroThemes();
    const instance = echarts.init(el, theme === "light" ? "ian-teatro-light" : "ian-teatro-dark");
    chartRef.current = instance;
    const observer = new ResizeObserver(() => instance.resize());
    observer.observe(el);
    return () => {
      observer.disconnect();
      instance.dispose();
      chartRef.current = null;
    };
  }, [theme, showTable]);

  useEffect(() => {
    const instance = chartRef.current;
    if (!instance) return;
    instance.setOption({ animation: !prefersReducedMotion(), ...option } as echarts.EChartsCoreOption, true);
  }, [option, theme, showTable]);

  return (
    <figure className={`min-w-0 ${className}`}>
      <figcaption className="flex items-start justify-between gap-2">
        <span className="min-w-0">
          <span className="block text-[12px] font-medium text-slate-200">{title}</span>
          {subtitle && <span className="block text-[11px] text-slate-400">{subtitle}</span>}
        </span>
        <button
          type="button"
          onClick={() => setShowTable((v) => !v)}
          aria-pressed={showTable}
          className="pressable shrink-0 inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10.5px] text-slate-400 hover:text-slate-200 hover:bg-white/[0.06] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/70"
        >
          <Table2 className="w-3 h-3" aria-hidden="true" />
          {showTable ? "Gráfica" : "Tabla"}
        </button>
      </figcaption>
      {showTable ? (
        <div className="mt-2 max-h-[240px] overflow-auto rounded-xl border border-white/[0.06]">
          <table className="w-full text-[11px] font-mono-tabular">
            <thead className="sticky top-0 bg-slate-900/90 text-slate-400">
              <tr>
                {table.columns.map((c) => (
                  <th key={c} scope="col" className="text-left font-medium px-2 py-1">
                    {c}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="text-slate-200">
              {table.rows.map((row, i) => (
                <tr key={i} className="border-t border-white/[0.04]">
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
  const [, m, d] = iso.split("-").map(Number);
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
    axisLabel: { color: p.inkSecondary, fontSize: 10, ...(formatter ? { formatter } : {}) },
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
