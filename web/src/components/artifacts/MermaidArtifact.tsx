import React, { useEffect, useId, useState } from "react";
import mermaid from "mermaid";
import { useDocumentTheme, useDocumentThemeKey } from "../../hooks/useDocumentTheme";
import { readCssVar } from "../../utils/design";

interface MermaidArtifactProps {
  code: string;
  title?: string;
}

export const MermaidArtifact: React.FC<MermaidArtifactProps> = ({ code, title }) => {
  const theme = useDocumentTheme();
  const themeKey = useDocumentThemeKey();
  const uid = useId().replace(/[^a-zA-Z0-9_-]/g, "");
  const [svgMarkup, setSvgMarkup] = useState<string>("");
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    const cleanCode = (code || "").trim();
    if (!cleanCode) return undefined;

    const isLight = theme === "light";
    const teatro = themeKey.startsWith("teatro:");
    const v = (name: string, fallback: string) => (teatro ? fallback : readCssVar(name, fallback));
    const ink = v("--text-primary", isLight ? "#1c1917" : "#f6f1e7");
    const node = v("--surface-select", isLight ? "#f4ebe0" : "#1f1c26");
    const accent = v("--accent-amber", isLight ? "#c27422" : "#e89b48");
    const accent2 = v("--accent-terracotta", isLight ? "#c25338" : "#df6c4f");
    mermaid.initialize({
      startOnLoad: false,
      securityLevel: "strict",
      theme: "base",
      themeVariables: {
        fontFamily: teatro ? '"Plus Jakarta Sans", system-ui, sans-serif' : v("--font-ui", "system-ui, sans-serif"),
        fontSize: "13px",
        background: "transparent",
        primaryColor: node,
        primaryTextColor: ink,
        primaryBorderColor: accent,
        secondaryColor: v("--surface-select", isLight ? "#ede5d8" : "#282433"),
        secondaryTextColor: ink,
        secondaryBorderColor: accent2,
        tertiaryColor: v("--artifact-canvas", isLight ? "#faf7f0" : "#18161e"),
        lineColor: v("--text-secondary", isLight ? "#57534e" : "#b9b0a2"),
        textColor: ink,
        nodeBkg: node,
        nodeBorder: accent,
        clusterBkg: isLight ? "rgba(28,25,23,0.03)" : "rgba(246,241,231,0.03)",
        clusterBorder: v("--border-strong", isLight ? "rgba(28,25,23,0.16)" : "rgba(246,241,231,0.16)"),
      },
    });

    const renderId = `ian-mmd-${uid}-${themeKey.replace(":", "-")}`;
    mermaid
      .render(renderId, cleanCode)
      .then(({ svg }) => {
        if (!cancelled) {
          setSvgMarkup(svg);
          setErrorMsg(null);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setErrorMsg(err instanceof Error ? err.message : "No se pudo renderizar el diagrama Mermaid.");
        }
      });

    return () => {
      cancelled = true;
    };
  }, [code, theme, themeKey, uid]);

  if (errorMsg) {
    return (
      <div className="p-3.5 space-y-2 text-xs">
        <p className="text-ink-amber font-medium">Diagrama Mermaid {title ? `(${title})` : ""}</p>
        <p className="text-ink-rose">{errorMsg}</p>
        <pre className="p-2.5 rounded-lg bg-well border border-fg/10 overflow-x-auto text-[11px] font-mono text-fg-2">
          {code}
        </pre>
      </div>
    );
  }

  return (
    <div
      role="img"
      aria-label={title || "Diagrama Mermaid"}
      className="w-full p-4 overflow-x-auto flex items-center justify-center [&_svg]:max-w-full [&_svg]:h-auto"
      dangerouslySetInnerHTML={{ __html: svgMarkup }}
    />
  );
};

export default MermaidArtifact;
