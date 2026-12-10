import React, { useEffect, useId, useState } from "react";
import mermaid from "mermaid";
import { useDocumentTheme } from "../../hooks/useDocumentTheme";

interface MermaidArtifactProps {
  code: string;
  title?: string;
}

export const MermaidArtifact: React.FC<MermaidArtifactProps> = ({ code, title }) => {
  const theme = useDocumentTheme();
  const uid = useId().replace(/[^a-zA-Z0-9_-]/g, "");
  const [svgMarkup, setSvgMarkup] = useState<string>("");
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    const cleanCode = (code || "").trim();
    if (!cleanCode) return undefined;

    const isLight = theme === "light";
    mermaid.initialize({
      startOnLoad: false,
      securityLevel: "strict",
      theme: "base",
      themeVariables: {
        fontFamily: '"Plus Jakarta Sans", system-ui, sans-serif',
        fontSize: "13px",
        background: "transparent",
        primaryColor: isLight ? "#f4ebe0" : "#1f1c26",
        primaryTextColor: isLight ? "#1c1917" : "#f6f1e7",
        primaryBorderColor: isLight ? "#c27422" : "#e89b48",
        secondaryColor: isLight ? "#ede5d8" : "#282433",
        secondaryTextColor: isLight ? "#1c1917" : "#f6f1e7",
        secondaryBorderColor: isLight ? "#c25338" : "#df6c4f",
        tertiaryColor: isLight ? "#faf7f0" : "#18161e",
        lineColor: isLight ? "#57534e" : "#b9b0a2",
        textColor: isLight ? "#1c1917" : "#f6f1e7",
        nodeBkg: isLight ? "#f4ebe0" : "#1f1c26",
        nodeBorder: isLight ? "#c27422" : "#e89b48",
        clusterBkg: isLight ? "rgba(28,25,23,0.03)" : "rgba(246,241,231,0.03)",
        clusterBorder: isLight ? "rgba(28,25,23,0.16)" : "rgba(246,241,231,0.16)",
      },
    });

    const renderId = `ian-mmd-${uid}-${theme}`;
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
  }, [code, theme, uid]);

  if (errorMsg) {
    return (
      <div className="p-3.5 space-y-2 text-xs">
        <p className="text-amber-200 font-medium">Diagrama Mermaid {title ? `(${title})` : ""}</p>
        <p className="text-rose-300">{errorMsg}</p>
        <pre className="p-2.5 rounded-lg bg-black/30 border border-white/10 overflow-x-auto text-[11px] font-mono text-slate-300">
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
