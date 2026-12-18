import React, { Suspense, lazy, useMemo, useState } from "react";
import { Info } from "lucide-react";
import { useDocumentTheme, useDocumentThemeKey } from "../../hooks/useDocumentTheme";
import { readCssVar } from "../../utils/design";

const EChartsArtifact = lazy(() => import("./EChartsArtifact"));

/**
 * Natalia (Analista de datos): native analysis card.
 *
 * The backend sends data, not pictures: KPI chips, ECharts options, compact tables and notes.
 * Colours arrive as tokens ("$c0", "$muted", "$diverging"…) and are resolved here for the active
 * theme, so every chart uses the app's "Teatro" palette and follows the light/dark switch.
 */

interface AnalysisKpi {
  label: string;
  value: string;
  unit?: string;
  hint?: string;
  tone?: "pos" | "neg" | "warn" | "";
}

interface AnalysisChart {
  title: string;
  option: Record<string, unknown>;
  height?: number;
}

interface AnalysisTable {
  title: string;
  columns: string[];
  rows: (string | number)[][];
}

interface AnalysisPayload {
  label?: string;
  subtitle?: string;
  kpis?: AnalysisKpi[];
  charts?: AnalysisChart[];
  tables?: AnalysisTable[];
  notes?: string[];
}

const TOKENS = {
  dark: {
    series: ["#e89b48", "#df6c4f", "#e6ba73", "#63a389", "#8b7eb8", "#788496"],
    soft: "rgba(232, 155, 72, 0.22)",
    muted: "rgba(246, 241, 231, 0.42)",
    text: "#f6f1e7",
    surface: "#14121a",
    diverging: ["#8b7eb8", "#2c2833", "#e89b48"],
    sequential: ["#231f2a", "#8a5a2c", "#e89b48", "#f4c686"],
  },
  light: {
    series: ["#c27422", "#c25338", "#b38333", "#2b7a5b", "#645896", "#57534e"],
    soft: "rgba(194, 116, 34, 0.18)",
    muted: "rgba(28, 25, 23, 0.38)",
    text: "#1c1917",
    surface: "#faf7f0",
    diverging: ["#645896", "#ece5d8", "#c27422"],
    sequential: ["#f3ede2", "#e2b77c", "#c27422", "#8a4f12"],
  },
} as const;

interface ThemeTokens {
  series: readonly string[];
  soft: string;
  muted: string;
  text: string;
  surface: string;
  diverging: readonly string[];
  sequential: readonly string[];
}

function hexToRgb(hex: string): [number, number, number] | null {
  const m = /^#([0-9a-f]{6})$/i.exec(hex.trim());
  if (!m) return null;
  const n = parseInt(m[1], 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}

/** `a` mezclado con `b` (t = peso de `a`), en hex; si no son hex, devuelve `a`. */
function mixHex(a: string, b: string, t: number): string {
  const ra = hexToRgb(a);
  const rb = hexToRgb(b);
  if (!ra || !rb) return a;
  const c = ra.map((v, i) => Math.round(v * t + rb[i] * (1 - t)));
  return `#${c.map((v) => v.toString(16).padStart(2, "0")).join("")}`;
}

/** Teatro conserva su paleta exacta; los demás diseños leen los tokens del tema activo. */
function tokensFor(themeKey: string, scheme: "light" | "dark"): ThemeTokens {
  if (themeKey.startsWith("teatro:")) return TOKENS[scheme];
  const series = [1, 2, 3, 4, 5, 6].map((i) => readCssVar(`--chart-${i}`, TOKENS[scheme].series[i - 1]));
  const surface = readCssVar("--artifact-canvas", TOKENS[scheme].surface);
  const text = readCssVar("--chart-label", TOKENS[scheme].text);
  const rgb = hexToRgb(series[0]);
  return {
    series,
    soft: rgb ? `rgba(${rgb[0]}, ${rgb[1]}, ${rgb[2]}, 0.2)` : TOKENS[scheme].soft,
    muted: readCssVar("--chart-tick", TOKENS[scheme].muted),
    text,
    surface,
    diverging: [series[4], mixHex(surface, text, 0.9), series[0]],
    sequential: [mixHex(surface, series[0], 0.9), mixHex(surface, series[0], 0.55), series[0], mixHex(series[0], text, 0.7)],
  };
}

function resolveTokens(value: unknown, t: ThemeTokens): unknown {
  if (typeof value === "string" && value.startsWith("$")) {
    const key = value.slice(1);
    const slot = /^c(\d+)(soft)?$/.exec(key);
    if (slot) {
      if (slot[2]) return t.soft;
      return t.series[Number(slot[1]) % t.series.length];
    }
    if (key === "muted") return t.muted;
    if (key === "text") return t.text;
    if (key === "surface") return t.surface;
    if (key === "diverging") return [...t.diverging];
    if (key === "sequential") return [...t.sequential];
    return value;
  }
  if (Array.isArray(value)) return value.map((v) => resolveTokens(v, t));
  if (value && typeof value === "object") {
    const out: Record<string, unknown> = {};
    for (const [k, v] of Object.entries(value as Record<string, unknown>)) out[k] = resolveTokens(v, t);
    return out;
  }
  return value;
}

const TONE_CLASS: Record<string, string> = {
  pos: "text-ink-emerald",
  neg: "text-ink-rose",
  warn: "text-ink-amber",
};

const NUMERIC_CELL = /^[−\-+<>]?\s?[\d.,]+\s?%?$/;

const KpiStrip: React.FC<{ kpis: AnalysisKpi[] }> = ({ kpis }) => (
  <div
    className={`grid gap-2 px-3.5 pt-3 ${
      kpis.length >= 4 ? "grid-cols-2 sm:grid-cols-4" : kpis.length === 3 ? "grid-cols-3" : "grid-cols-2"
    }`}
  >
    {kpis.slice(0, kpis.length > 4 ? 4 : kpis.length).map((k, i) => (
      <div
        key={`${k.label}-${i}`}
        className="art-kpi rounded-xl px-3 py-2 border border-fg/8 bg-fg/[0.03] min-w-0"
        title={k.hint || undefined}
      >
        <div className="text-[10px] uppercase tracking-[0.08em] text-fg-2 truncate">{k.label}</div>
        <div className={`font-mono-tabular text-[17px] leading-tight font-semibold mt-0.5 truncate ${TONE_CLASS[k.tone || ""] || "text-fg"}`}>
          {k.value}
          {k.unit ? <span className="text-[11px] font-normal text-ink-amber ml-1">{k.unit}</span> : null}
        </div>
        {k.hint ? <div className="text-[10.5px] text-fg-3 truncate mt-0.5">{k.hint}</div> : null}
      </div>
    ))}
  </div>
);

const CompactTable: React.FC<{ table: AnalysisTable }> = ({ table }) => {
  const [open, setOpen] = useState(false);
  const limit = 6;
  const rows = open ? table.rows : table.rows.slice(0, limit);
  const numericCols = useMemo(
    () =>
      table.columns.map((_, ci) => {
        const vals = table.rows.map((r) => String(r[ci] ?? "").trim()).filter((v) => v && v !== "—");
        return ci > 0 && vals.length > 0 && vals.every((v) => NUMERIC_CELL.test(v));
      }),
    [table],
  );
  return (
    <div className="px-3.5 pt-3">
      <div className="text-[10.5px] uppercase tracking-[0.08em] text-fg-2 mb-1.5">{table.title}</div>
      <div className="rounded-xl border border-fg/8 overflow-x-auto">
        <table className="w-full text-[12px] border-collapse">
          <thead>
            <tr className="bg-fg/[0.03]">
              {table.columns.map((c, i) => (
                <th
                  key={`${c}-${i}`}
                  scope="col"
                  className={`px-2.5 py-1.5 font-medium text-fg-2 whitespace-nowrap ${numericCols[i] ? "text-right" : "text-left"}`}
                >
                  {c}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row, ri) => (
              <tr key={ri} className="border-t border-fg/[0.06]">
                {row.map((cell, ci) => {
                  const txt = String(cell ?? "—");
                  const numeric = numericCols[ci];
                  return (
                    <td
                      key={ci}
                      className={`px-2.5 py-1.5 whitespace-nowrap ${
                        ci === 0 ? "text-fg" : "text-fg-2"
                      } ${numeric ? "text-right font-mono-tabular" : "text-left"}`}
                    >
                      {txt}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {table.rows.length > limit && (
        <button
          type="button"
          onClick={() => setOpen((v) => !v)}
          className="pressable mt-1.5 text-[11px] text-ink-amber/90 hover:text-ink-amber focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/70 rounded"
        >
          {open ? "Ver menos" : `Ver las ${table.rows.length} filas`}
        </button>
      )}
    </div>
  );
};

interface AnalysisArtifactProps {
  payload: Record<string, unknown>;
  title: string;
  /** Larger charts when shown in the fullscreen modal. */
  height?: number;
}

export const AnalysisArtifact: React.FC<AnalysisArtifactProps> = ({ payload, title, height }) => {
  const theme = useDocumentTheme();
  const themeKey = useDocumentThemeKey();
  const data = payload as AnalysisPayload;
  const charts = Array.isArray(data.charts) ? data.charts : [];
  const kpis = Array.isArray(data.kpis) ? data.kpis : [];
  const tables = Array.isArray(data.tables) ? data.tables : [];
  const notes = Array.isArray(data.notes) ? data.notes : [];
  const [tab, setTab] = useState(0);
  const active = charts[Math.min(tab, Math.max(0, charts.length - 1))];

  const resolved = useMemo(
    () => (active ? (resolveTokens(active.option, tokensFor(themeKey, theme)) as Record<string, unknown>) : null),
    [active, theme, themeKey],
  );
  const chartHeight = height ? Math.max(active?.height ?? 320, height - 120) : active?.height ?? 320;
  const tabsId = useMemo(() => `ana-${Math.random().toString(36).slice(2, 8)}`, []);

  return (
    <div className="w-full pb-3.5">
      {data.subtitle ? (
        <div className="px-3.5 pt-2.5 text-[11px] text-fg-2 truncate">{data.subtitle}</div>
      ) : null}

      {kpis.length > 0 && <KpiStrip kpis={kpis} />}

      {charts.length > 1 && (
        <div role="tablist" aria-label={`Gráficas de ${title}`} className="flex gap-1 px-3.5 pt-3 overflow-x-auto no-scrollbar">
          {charts.map((c, i) => {
            const selected = i === tab;
            return (
              <button
                key={`${c.title}-${i}`}
                type="button"
                role="tab"
                id={`${tabsId}-tab-${i}`}
                aria-selected={selected}
                aria-controls={`${tabsId}-panel`}
                onClick={() => setTab(i)}
                className={`art-tab pressable shrink-0 px-2.5 py-1 rounded-lg text-[11.5px] border transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/70 ${
                  selected
                    ? "bg-amber-500/15 border-amber-400/30 text-fg"
                    : "border-transparent text-fg-2 hover:text-fg hover:bg-fg/[0.05]"
                }`}
              >
                {c.title}
              </button>
            );
          })}
        </div>
      )}

      {active && resolved && (
        <div
          role={charts.length > 1 ? "tabpanel" : undefined}
          id={`${tabsId}-panel`}
          aria-labelledby={charts.length > 1 ? `${tabsId}-tab-${tab}` : undefined}
        >
          <Suspense fallback={<div style={{ height: chartHeight }} className="flex items-center justify-center text-xs text-fg-3">Cargando gráfica…</div>}>
            <EChartsArtifact
              key={`${tab}-${themeKey}`}
              payload={{ option: resolved }}
              title={`${title} · ${active.title}`}
              height={chartHeight}
              showExport={false}
            />
          </Suspense>
        </div>
      )}

      {tables.map((t, i) => (
        <CompactTable key={`${t.title}-${i}`} table={t} />
      ))}

      {notes.length > 0 && (
        <div className="px-3.5 pt-3 flex flex-col gap-1">
          {notes.map((n, i) => (
            <p key={i} className="flex items-start gap-1.5 text-[11.5px] leading-snug text-fg-2">
              <Info className="w-3.5 h-3.5 mt-[1px] shrink-0 text-ink-amber/70" aria-hidden="true" />
              <span>{n}</span>
            </p>
          ))}
        </div>
      )}
    </div>
  );
};

export default AnalysisArtifact;
