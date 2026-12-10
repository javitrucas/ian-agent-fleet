import React, { useEffect, useMemo, useRef } from "react";
import * as echarts from "echarts";
import { Download } from "lucide-react";
import { useDocumentTheme } from "../../hooks/useDocumentTheme";

const TEATRO_PALETTE = ["#e89b48", "#df6c4f", "#e6ba73", "#63a389", "#8b7eb8", "#788496"];

let themesRegistered = false;
function ensureTeatroThemes(): void {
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
      axisLabel: { color: "#b9b0a2", fontSize: 11, fontFamily: '"JetBrains Mono", monospace' },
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
      axisLabel: { color: "#57534e", fontSize: 11, fontFamily: '"JetBrains Mono", monospace' },
      splitLine: { lineStyle: { color: "rgba(28, 25, 23, 0.09)", type: "dashed" } },
    },
  });
}

interface EChartsArtifactProps {
  payload: Record<string, unknown>;
  title: string;
  height?: number;
}

export const EChartsArtifact: React.FC<EChartsArtifactProps> = ({
  payload,
  title,
  height = 330,
}) => {
  const theme = useDocumentTheme();
  const hostRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<echarts.ECharts | null>(null);

  const normalizedOption = useMemo(() => {
    const raw = (payload.option as Record<string, unknown> | undefined) ?? payload;
    const opt: Record<string, unknown> = { ...raw };
    const unit = String(payload.unit ?? raw._unit ?? "").trim();
    delete opt._unit;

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
    ensureTeatroThemes();

    const instance = echarts.init(el, theme === "light" ? "ian-teatro-light" : "ian-teatro-dark");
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
  }, [normalizedOption, theme]);

  const handleDownloadPng = () => {
    const instance = chartRef.current;
    if (!instance) return;
    const dataUrl = instance.getDataURL({
      type: "png",
      pixelRatio: 2,
      backgroundColor: theme === "light" ? "#faf7f0" : "#14121a",
    });
    const a = document.createElement("a");
    a.href = dataUrl;
    a.download = `${title.toLowerCase().replace(/[^a-z0-9]+/gi, "-") || "grafica"}.png`;
    a.click();
  };

  return (
    <div className="relative w-full p-3 sm:p-4">
      <button
        type="button"
        onClick={handleDownloadPng}
        aria-label="Exportar gráfica como PNG"
        title="Descargar PNG de alta resolución"
        className="pressable absolute top-2.5 right-3 z-10 inline-flex items-center gap-1 px-2 py-1 rounded-lg text-[10.5px] font-medium bg-white/[0.06] hover:bg-white/[0.12] border border-white/10 text-slate-300 hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75"
      >
        <Download className="w-3 h-3" aria-hidden="true" />
        PNG
      </button>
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
