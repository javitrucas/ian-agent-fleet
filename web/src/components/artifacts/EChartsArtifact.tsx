import React, { useEffect, useMemo, useRef } from "react";
import * as echarts from "echarts";
import { Download } from "lucide-react";
import { useDocumentTheme, useDocumentThemeKey } from "../../hooks/useDocumentTheme";
import { readCssVar } from "../../utils/design";
import { prefersReducedMotion, sanitizeChartOption } from "../../utils/sanitize";

const TEATRO_PALETTE = ["#e89b48", "#df6c4f", "#e6ba73", "#63a389", "#8b7eb8", "#788496"];

let themesRegistered = false;
export function ensureTeatroThemes(): void {
  if (themesRegistered) return;
  themesRegistered = true;

  const baseFont = '"Plus Jakarta Sans", system-ui, sans-serif';
  echarts.registerTheme("ian-teatro-dark", {
    color: TEATRO_PALETTE,
    backgroundColor: "transparent",
    textStyle: { color: "#f6f1e7", fontFamily: baseFont },
    title: { textStyle: { color: "#f6f1e7" }, subtextStyle: { color: "#b9b0a2" } },
    legend: { textStyle: { color: "#b9b0a2", fontSize: 11 } },
    tooltip: {
      backgroundColor: "rgba(24, 22, 30, 0.96)",
      borderColor: "rgba(246, 241, 231, 0.16)",
      borderWidth: 1,
      textStyle: { color: "#f6f1e7", fontSize: 12, fontFamily: baseFont },
    },
    categoryAxis: {
      axisLine: { lineStyle: { color: "rgba(246, 241, 231, 0.16)" } },
      axisTick: { show: false },
      axisLabel: { color: "#b9b0a2", fontSize: 11 },
      splitLine: { lineStyle: { color: "rgba(246, 241, 231, 0.07)" } },
    },
    valueAxis: {
      axisLine: { show: false },
      axisTick: { show: false },
      axisLabel: { color: "#b9b0a2", fontSize: 11 },
      splitLine: { lineStyle: { color: "rgba(246, 241, 231, 0.07)", type: "dashed" } },
    },
  });

  echarts.registerTheme("ian-teatro-light", {
    color: ["#c27422", "#c25338", "#b38333", "#2b7a5b", "#645896", "#57534e"],
    backgroundColor: "transparent",
    textStyle: { color: "#1c1917", fontFamily: baseFont },
    title: { textStyle: { color: "#1c1917" }, subtextStyle: { color: "#57534e" } },
    legend: { textStyle: { color: "#57534e", fontSize: 11 } },
    tooltip: {
      backgroundColor: "rgba(255, 252, 246, 0.97)",
      borderColor: "rgba(28, 25, 23, 0.16)",
      borderWidth: 1,
      textStyle: { color: "#1c1917", fontSize: 12, fontFamily: baseFont },
    },
    categoryAxis: {
      axisLine: { lineStyle: { color: "rgba(28, 25, 23, 0.18)" } },
      axisTick: { show: false },
      axisLabel: { color: "#57534e", fontSize: 11 },
      splitLine: { lineStyle: { color: "rgba(28, 25, 23, 0.09)" } },
    },
    valueAxis: {
      axisLine: { show: false },
      axisTick: { show: false },
      axisLabel: { color: "#57534e", fontSize: 11 },
      splitLine: { lineStyle: { color: "rgba(28, 25, 23, 0.09)", type: "dashed" } },
    },
  });
}

/**
 * Nombre del tema de ECharts para el diseño/tema activo. Teatro conserva sus dos temas registrados
 * tal cual; el resto se genera una vez por tema leyendo los tokens CSS (`--chart-*`, `--text-*`…).
 */
export function echartsThemeName(themeKey: string, scheme: "light" | "dark"): string {
  if (themeKey.startsWith("teatro:")) {
    ensureTeatroThemes();
    return scheme === "light" ? "ian-teatro-light" : "ian-teatro-dark";
  }
  const name = `ian-${themeKey.replace(":", "-")}`;
  if (registeredTokenThemes.has(name)) return name;
  registeredTokenThemes.add(name);
  const ink = readCssVar("--chart-label", "#f6f1e7");
  const tick = readCssVar("--chart-tick", "#b9b0a2");
  const grid = readCssVar("--chart-grid", "rgba(246, 241, 231, 0.07)");
  const axis = readCssVar("--border-strong", "rgba(246, 241, 231, 0.16)");
  const font = readCssVar("--font-ui", '"Plus Jakarta Sans", system-ui, sans-serif');
  echarts.registerTheme(name, {
    color: [1, 2, 3, 4, 5, 6].map((i) => readCssVar(`--chart-${i}`, TEATRO_PALETTE[i - 1])),
    backgroundColor: "transparent",
    textStyle: { color: ink, fontFamily: font },
    title: { textStyle: { color: ink }, subtextStyle: { color: tick } },
    legend: { textStyle: { color: tick, fontSize: 11 } },
    tooltip: {
      backgroundColor: readCssVar("--surface-select", "#18161e"),
      borderColor: axis,
      borderWidth: 1,
      textStyle: { color: ink, fontSize: 12, fontFamily: font },
    },
    categoryAxis: {
      axisLine: { lineStyle: { color: axis } },
      axisTick: { show: false },
      axisLabel: { color: tick, fontSize: 11 },
      splitLine: { lineStyle: { color: grid } },
    },
    valueAxis: {
      axisLine: { show: false },
      axisTick: { show: false },
      axisLabel: { color: tick, fontSize: 11 },
      splitLine: { lineStyle: { color: grid, type: "dashed" } },
    },
  });
  return name;
}
const registeredTokenThemes = new Set<string>();

interface EChartsArtifactProps {
  payload: Record<string, unknown>;
  title: string;
  height?: number;
  /** Hide the PNG export button (embedded charts, e.g. analysis cards). */
  showExport?: boolean;
}

export const EChartsArtifact: React.FC<EChartsArtifactProps> = ({
  payload,
  title,
  height = 330,
  showExport = true,
}) => {
  const theme = useDocumentTheme();
  const themeKey = useDocumentThemeKey();
  const hostRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<echarts.ECharts | null>(null);

  const normalizedOption = useMemo(() => {
    const raw = sanitizeChartOption(
      ((payload.option as Record<string, unknown> | undefined) ?? payload) as Record<string, unknown>,
    );
    const opt: Record<string, unknown> = { ...raw };
    if (prefersReducedMotion()) opt.animation = false;
    const unit = String(payload.unit ?? raw._unit ?? "").trim();
    delete opt._unit;

    const isMoney = unit === "€" || unit.toUpperCase() === "EUR";
    const fmt = (val: unknown, axis = false) =>
      typeof val === "number"
        ? `${val.toLocaleString("es-ES", {
            minimumFractionDigits: isMoney && !axis && !Number.isInteger(val) ? 2 : 0,
            maximumFractionDigits: 2,
          })}${unit ? ` ${unit}` : ""}`
        : String(val ?? "");

    // Ejes de valor con formato español y unidad ("20 €", no "20").
    for (const axisKey of ["xAxis", "yAxis"] as const) {
      const axis = opt[axisKey] as Record<string, unknown> | undefined;
      if (axis && !Array.isArray(axis) && axis.type === "value") {
        opt[axisKey] = {
          ...axis,
          axisLabel: { ...((axis.axisLabel as Record<string, unknown>) ?? {}), formatter: (v: number) => fmt(v, true) },
        };
      }
    }

    // Barras con pocas categorías: valor visible al final de cada barra, sin tener que pasar el ratón.
    const series = Array.isArray(opt.series) ? (opt.series as Record<string, unknown>[]) : [];
    const isHorizontal = (opt.yAxis as Record<string, unknown> | undefined)?.type === "category";
    if (series.length === 1 && series[0].type === "bar" && !series[0].stack) {
      const points = Array.isArray(series[0].data) ? (series[0].data as unknown[]).length : 0;
      if (points > 0 && points <= 12 && !series[0].label) {
        opt.series = [
          {
            ...series[0],
            label: {
              show: true,
              position: isHorizontal ? "right" : "top",
              fontSize: 11,
              textBorderWidth: 0,
              formatter: (p: { value: unknown }) => fmt(p.value),
            },
          },
        ];
      }
    }

    // Etiquetas de datos en formato español (0,69, no 0.69) cuando no traen formatter propio.
    if (Array.isArray(opt.series)) {
      opt.series = (opt.series as Record<string, unknown>[]).map((s) => {
        const label = s.label as Record<string, unknown> | undefined;
        if (!label || !label.show || label.formatter) return s;
        return {
          ...s,
          label: {
            textBorderWidth: 0,
            ...label,
            formatter: (p: { value: unknown }) =>
              fmt(Array.isArray(p.value) ? p.value[p.value.length - 1] : p.value),
          },
        };
      });
    }

    if (unit) {
      const tooltip = (opt.tooltip as Record<string, unknown> | undefined) ?? {};
      opt.tooltip = {
        ...tooltip,
        valueFormatter: (val: unknown) =>
          typeof val === "number" ? `${val.toLocaleString("es-ES")} ${unit}`.trim() : String(val ?? ""),
      };
    }
    return opt;
  }, [payload]);

  useEffect(() => {
    const el = hostRef.current;
    if (!el) return;
    const instance = echarts.init(el, echartsThemeName(themeKey, theme));
    chartRef.current = instance;
    instance.setOption(normalizedOption as echarts.EChartsCoreOption, true);

    const observer = new ResizeObserver(() => {
      instance.resize();
    });
    observer.observe(el);

    return () => {
      observer.disconnect();
      instance.dispose();
      chartRef.current = null;
    };
  }, [normalizedOption, theme, themeKey]);

  const handleDownloadPng = () => {
    const instance = chartRef.current;
    if (!instance) return;
    const dataUrl = instance.getDataURL({
      type: "png",
      pixelRatio: 2,
      backgroundColor: readCssVar("--artifact-canvas", theme === "light" ? "#faf7f0" : "#14121a"),
    });
    const a = document.createElement("a");
    a.href = dataUrl;
    a.download = `${title.toLowerCase().replace(/[^a-z0-9]+/gi, "-") || "grafica"}.png`;
    a.click();
  };

  return (
    <div className={`relative w-full ${showExport ? "p-3 sm:p-4" : "px-2 pt-2 sm:px-3"}`}>
      {showExport && (
      <button
        type="button"
        onClick={handleDownloadPng}
        aria-label="Exportar gráfica como PNG"
        title="Descargar PNG de alta resolución"
        className="pressable absolute top-2.5 right-3 z-10 inline-flex items-center gap-1 px-2 py-1 rounded-lg text-[10.5px] font-medium bg-fg/[0.06] hover:bg-fg/[0.12] border border-fg/10 text-fg-2 hover:text-fg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75"
      >
        <Download className="w-3 h-3" aria-hidden="true" />
        PNG
      </button>
      )}
      <div
        ref={hostRef}
        role="img"
        aria-label={title}
        style={{ height: `${height}px`, width: "100%" }}
      />
    </div>
  );
};

export default EChartsArtifact;
