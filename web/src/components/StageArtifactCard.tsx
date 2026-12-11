import React, { useEffect, useState } from "react";
import { Download, Maximize2, X } from "lucide-react";
import type { VisualArtifactItem } from "../types";
import { sanitizeSvg } from "../utils/sanitize";
import { artifactAuthor } from "../utils/artifactAuthor";

interface StageArtifactCardProps {
  artifact: VisualArtifactItem;
  onExpand: () => void;
  onClose: () => void;
}

function useActiveTheme(): "dark" | "light" {
  const [theme, setTheme] = useState<"dark" | "light">(() =>
    typeof document !== "undefined" && document.documentElement.dataset.theme === "light"
      ? "light"
      : "dark",
  );
  useEffect(() => {
    const el = document.documentElement;
    const sync = () => setTheme(el.dataset.theme === "light" ? "light" : "dark");
    sync();
    const obs = new MutationObserver(sync);
    obs.observe(el, { attributes: true, attributeFilter: ["data-theme"] });
    return () => obs.disconnect();
  }, []);
  return theme;
}

function withInjectedTheme(html: string, theme: "dark" | "light"): string {
  if (!html) return html;
  return html.replace(/<html\b([^>]*)>/i, (_m, attrs: string) => {
    const cleaned = attrs.replace(/\s*data-theme=["'][^"']*["']/gi, "");
    return `<html${cleaned} data-theme="${theme}">`;
  });
}

/**
 * Live interactive stage card displaying Natalia/Jaime HTML or SVG visual
 * artifacts directly beside the active agent rather than hiding them in a modal.
 */
export const StageArtifactCard: React.FC<StageArtifactCardProps> = ({
  artifact,
  onExpand,
  onClose,
}) => {
  const [viewMode, setViewMode] = useState<"interactive" | "svg">(
    artifact.html ? "interactive" : "svg",
  );
  const activeTheme = useActiveTheme();

  useEffect(() => {
    setViewMode(artifact.html ? "interactive" : "svg");
  }, [artifact.artifact_id, artifact.html]);

  const themedHtml = withInjectedTheme(artifact.html, activeTheme);

  const downloadArtifact = () => {
    const content = viewMode === "svg" && artifact.svg ? artifact.svg : themedHtml || artifact.svg;
    const isSvg = viewMode === "svg" && Boolean(artifact.svg);
    const blob = new Blob([content], { type: isSvg ? "image/svg+xml" : "text/html" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${artifact.artifact_id}.${isSvg ? "svg" : "html"}`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const downloadPng = () => {
    if (!artifact.png_b64) return;
    const bin = atob(artifact.png_b64);
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    const blob = new Blob([bytes], { type: "image/png" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${artifact.artifact_id}.png`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <section
      aria-label={`Visualización en escena: ${artifact.title}`}
      className="animate-specialist-enter glass-pill rounded-3xl border border-white/10 shadow-2xl flex flex-col overflow-hidden w-full h-[380px] sm:h-[440px] lg:h-[490px]"
    >
      <div className="flex items-center justify-between px-4 py-3 border-b border-white/10 gap-2">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <span aria-hidden="true" className="w-2 h-2 rounded-full bg-amber-400 shrink-0" />
            <h2 className="font-display text-sm sm:text-base font-medium text-white truncate">
              {artifact.title}
            </h2>
            <span className="hidden sm:inline-flex text-[10px] px-2 py-0.5 rounded-full bg-white/5 text-slate-300 border border-white/10 shrink-0">
              {artifactAuthor(artifact)} · En escena
            </span>
          </div>
          {artifact.summary && (
            <p className="text-[11px] text-slate-400 truncate mt-0.5">{artifact.summary}</p>
          )}
        </div>

        <div className="flex items-center gap-1 shrink-0">
          {artifact.svg && artifact.html && (
            <div className="glass-pill rounded-lg p-0.5 flex text-[11px]">
              <button
                type="button"
                aria-pressed={viewMode === "interactive"}
                onClick={() => setViewMode("interactive")}
                className={`pressable px-2 py-1 rounded-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/70 ${
                  viewMode === "interactive" ? "bg-amber-500/20 text-white" : "text-slate-400 hover:text-white"
                }`}
              >
                Interactivo
              </button>
              <button
                type="button"
                aria-pressed={viewMode === "svg"}
                onClick={() => setViewMode("svg")}
                className={`pressable px-2 py-1 rounded-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/70 ${
                  viewMode === "svg" ? "bg-amber-500/20 text-white" : "text-slate-400 hover:text-white"
                }`}
              >
                SVG
              </button>
            </div>
          )}

          {artifact.png_b64 && (
            <button
              type="button"
              onClick={downloadPng}
              aria-label="Descargar imagen PNG"
              className="pressable px-2 py-1 rounded-lg text-[10px] font-medium text-slate-300 hover:text-white hover:bg-white/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-400/70"
              title="Descargar PNG"
            >
              PNG
            </button>
          )}
          <button
            type="button"
            onClick={downloadArtifact}
            aria-label={`Descargar visualización (${viewMode === "svg" && artifact.svg ? "SVG" : "HTML"})`}
            className="pressable p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-white/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-400/70"
            title={viewMode === "svg" && artifact.svg ? "Descargar SVG" : "Descargar HTML"}
          >
            <Download className="w-3.5 h-3.5" aria-hidden="true" />
          </button>
          <button
            type="button"
            onClick={onExpand}
            aria-label="Ampliar visualización a pantalla completa"
            className="pressable p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-white/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-400/70"
            title="Ampliar"
          >
            <Maximize2 className="w-3.5 h-3.5" aria-hidden="true" />
          </button>
          <button
            type="button"
            onClick={onClose}
            aria-label="Retirar visualización de la escena"
            className="pressable p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-white/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-400/70"
            title="Cerrar"
          >
            <X className="w-3.5 h-3.5" aria-hidden="true" />
          </button>
        </div>
      </div>

      <div className="flex-1 min-h-0 overflow-auto" style={{ backgroundColor: "var(--artifact-canvas)" }}>
        {viewMode === "interactive" && artifact.html ? (
          <iframe
            title={artifact.title}
            sandbox="allow-scripts"
            srcDoc={themedHtml}
            className="w-full h-full border-0"
          />
        ) : (
          <div
            className="p-4 flex items-center justify-center min-h-full"
            dangerouslySetInnerHTML={{ __html: sanitizeSvg(artifact.svg) }}
          />
        )}
      </div>
    </section>
  );
};
