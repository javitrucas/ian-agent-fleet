import React, { useEffect, useMemo, useRef, useState } from "react";
import { Check, Copy } from "lucide-react";
import { useDocumentTheme, useDocumentThemeKey } from "../../hooks/useDocumentTheme";
import { readCssVar } from "../../utils/design";

interface HtmlWidgetArtifactProps {
  payload: Record<string, unknown>;
  title: string;
  height?: number;
}

const RESIZE_OBSERVER_SCRIPT = `<script>
(function(){
  function sendHeight(){
    try {
      var h = Math.max(document.documentElement.scrollHeight || 0, document.body ? document.body.scrollHeight : 0);
      parent.postMessage({ type: "ian-visual-height", height: h }, "*");
    } catch (_) {}
  }
  window.addEventListener("load", sendHeight);
  if (typeof ResizeObserver !== "undefined") {
    new ResizeObserver(sendHeight).observe(document.documentElement);
  }
  setTimeout(sendHeight, 60);
})();
</script>`;

/** Teatro conserva sus valores fijos; los demás diseños prestan sus tokens al documento del widget. */
function buildThemeCss(theme: "dark" | "light", themeKey: string): string {
  const isLight = theme === "light";
  const teatro = themeKey.startsWith("teatro:");
  const v = (name: string, fallback: string) => (teatro ? fallback : readCssVar(name, fallback));
  return `<style id="ian-theme-vars">
:root {
  color-scheme: ${theme};
  --bg: ${v("--artifact-canvas", isLight ? "#faf7f0" : "#14121a")};
  --surface: ${v("--surface-select", isLight ? "#f2ece1" : "#1c1924")};
  --text: ${v("--text-primary", isLight ? "#1c1917" : "#f6f1e7")};
  --muted: ${v("--text-secondary", isLight ? "#57534e" : "#b9b0a2")};
  --accent: ${v("--accent-amber", isLight ? "#c27422" : "#e89b48")};
  --border: ${v("--border-strong", isLight ? "rgba(28, 25, 23, 0.14)" : "rgba(246, 241, 231, 0.12)")};
  --font-sans: ${teatro ? '"Plus Jakarta Sans", system-ui, sans-serif' : v("--font-ui", "system-ui, sans-serif")};
  --font-mono: ${teatro ? '"JetBrains Mono", ui-monospace, monospace' : v("--font-mono", "ui-monospace, monospace")};
}
html, body {
  margin: 0;
  background: var(--bg);
  color: var(--text);
  font-family: var(--font-sans);
}
</style>`;
}

function prepareWidgetHtml(rawHtml: string, theme: "dark" | "light", themeKey: string): string {
  const cssBlock = buildThemeCss(theme, themeKey);
  let html = (rawHtml || "").trim();
  if (!/<html\b/i.test(html)) {
    return `<!doctype html><html data-theme="${theme}"><head><meta charset="utf-8">${cssBlock}</head><body>${html}${RESIZE_OBSERVER_SCRIPT}</body></html>`;
  }
  html = html.replace(/<html\b([^>]*)>/i, (_m, attrs: string) => {
    const cleaned = attrs.replace(/\s*data-theme=["'][^"']*["']/gi, "");
    return `<html${cleaned} data-theme="${theme}">`;
  });
  if (/<\/head>/i.test(html)) {
    html = html.replace(/<\/head>/i, `${cssBlock}</head>`);
  } else {
    html = cssBlock + html;
  }
  if (!html.includes("ian-visual-height")) {
    html = /<\/body>/i.test(html)
      ? html.replace(/<\/body>/i, `${RESIZE_OBSERVER_SCRIPT}</body>`)
      : `${html}${RESIZE_OBSERVER_SCRIPT}`;
  }
  return html;
}

export const HtmlWidgetArtifact: React.FC<HtmlWidgetArtifactProps> = ({
  payload,
  title,
  height,
}) => {
  const theme = useDocumentTheme();
  const themeKey = useDocumentThemeKey();
  const iframeRef = useRef<HTMLIFrameElement | null>(null);
  const columns = Array.isArray(payload.columns) ? (payload.columns as unknown[]).map(String) : null;
  const rows = Array.isArray(payload.rows)
    ? (payload.rows as unknown[][]).map((r) => (Array.isArray(r) ? r.map(String) : []))
    : null;
  const [copiedCsv, setCopiedCsv] = useState(false);

  const initialHeight = Number(height || payload.height || 340);
  const [frameHeight, setFrameHeight] = useState<number>(initialHeight);

  useEffect(() => {
    setFrameHeight(initialHeight);
  }, [initialHeight, payload.html]);

  useEffect(() => {
    const onMessage = (event: MessageEvent) => {
      if (!iframeRef.current || event.source !== iframeRef.current.contentWindow) return;
      if (event.data && event.data.type === "ian-visual-height") {
        const nextH = Number(event.data.height);
        if (Number.isFinite(nextH) && nextH > 60) {
          setFrameHeight(Math.max(160, Math.min(680, Math.ceil(nextH) + 8)));
        }
      }
    };
    window.addEventListener("message", onMessage);
    return () => window.removeEventListener("message", onMessage);
  }, []);

  const srcDoc = useMemo(
    () => prepareWidgetHtml(String(payload.html || ""), theme, themeKey),
    [payload.html, theme, themeKey],
  );

  if (columns && rows && columns.length > 0 && rows.length > 0) {
    const copyCsv = () => {
      const esc = (v: string) => `"${v.replace(/"/g, '""')}"`;
      const csv = [columns.map(esc).join(","), ...rows.map((r) => r.map(esc).join(","))].join("\n");
      navigator.clipboard?.writeText(csv).then(() => {
        setCopiedCsv(true);
        setTimeout(() => setCopiedCsv(false), 1800);
      });
    };

    return (
      <div className="p-3 sm:p-4 space-y-2.5">
        <div className="flex items-center justify-between gap-2">
          <span className="font-mono-tabular text-[11px] text-fg-2">
            {rows.length} filas · {columns.length} columnas
          </span>
          <button
            type="button"
            onClick={copyCsv}
            className="art-action pressable inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-[11px] font-medium bg-fg/[0.05] hover:bg-fg/[0.1] border border-fg/10 text-fg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75"
          >
            {copiedCsv ? <Check className="w-3 h-3 text-ink-emerald" aria-hidden="true" /> : <Copy className="w-3 h-3" aria-hidden="true" />}
            {copiedCsv ? "CSV copiado" : "Copiar CSV"}
          </button>
        </div>
        <div className="art-table overflow-x-auto rounded-xl border border-fg/10">
          <table className="w-full text-left border-collapse text-xs">
            <thead>
              <tr className="bg-fg/[0.04] border-b border-fg/10">
                {columns.map((col, idx) => (
                  <th key={idx} className="px-3 py-2 font-semibold text-ink-amber whitespace-nowrap">
                    {col}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((row, rIdx) => (
                <tr key={rIdx} className="border-b border-fg/[0.06] last:border-b-0 hover:bg-fg/[0.025]">
                  {columns.map((_c, cIdx) => (
                    <td key={cIdx} className="px-3 py-2 text-fg font-mono-tabular whitespace-nowrap">
                      {row[cIdx] ?? "—"}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    );
  }

  return (
    <iframe
      ref={iframeRef}
      title={title}
      sandbox="allow-scripts"
      srcDoc={srcDoc}
      style={{ height: `${frameHeight}px` }}
      className="w-full border-0 block"
    />
  );
};

export default HtmlWidgetArtifact;
