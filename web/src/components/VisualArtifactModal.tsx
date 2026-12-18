import React, { useEffect, useState } from "react";
import { Download, Maximize2, Minimize2, X } from "lucide-react";
import type { VisualArtifactItem } from "../types";
import { useDocumentTheme } from "../hooks/useDocumentTheme";
import { ArtifactRenderer } from "./artifacts/ArtifactRenderer";
import { ModalShell } from "./uiMotion";
import { sanitizeSvg } from "../utils/sanitize";
import { artifactAgentKey, artifactAuthorWithRole } from "../utils/artifactAuthor";

interface VisualArtifactModalProps {
  artifact: VisualArtifactItem | null;
  onClose: () => void;
}

export const VisualArtifactModal: React.FC<VisualArtifactModalProps> = ({ artifact, onClose }) => {
  const [expanded, setExpanded] = useState(false);
  const [viewMode, setViewMode] = useState<"interactive" | "svg">("interactive");
  const activeTheme = useDocumentTheme();

  useEffect(() => {
    setViewMode("interactive");
  }, [artifact?.artifact_id]);

  const themedHtml = artifact?.html
    ? artifact.html.replace(/<html\b([^>]*)>/i, (_m, attrs: string) => {
        const cleaned = attrs.replace(/\s*data-theme=["'][^"']*["']/gi, "");
        return `<html${cleaned} data-theme="${activeTheme}">`;
      })
    : "";

  const downloadArtifact = () => {
    if (!artifact) return;
    const isSvg = viewMode === "svg" && Boolean(artifact.svg);
    const content = isSvg ? artifact.svg : themedHtml || artifact.svg;
    const blob = new Blob([content], {
      type: isSvg ? "image/svg+xml" : "text/html",
    });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${artifact.artifact_id}.${isSvg ? "svg" : "html"}`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const downloadPng = () => {
    if (!artifact?.png_b64) return;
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
    <ModalShell
      open={Boolean(artifact)}
      onClose={onClose}
      labelledBy="visual-artifact-title"
      backdropClassName="bg-black/65 backdrop-blur-sm"
      panelClassName={`${
        expanded ? "w-[95vw] h-[90vh]" : "w-full max-w-3xl max-h-[85vh]"
      } art-card art-modal glass-drawer rounded-3xl border border-rose-400/25 shadow-2xl flex flex-col overflow-hidden`}
    >
      {artifact && (
        <div data-agent={artifactAgentKey(artifact)} className="art-agent contents">
          <div className="art-head flex items-center justify-between px-5 py-4 border-b border-fg/10 gap-3">
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <span aria-hidden="true" className="art-dot w-2.5 h-2.5 rounded-full bg-rose-400 shrink-0" />
                <h2 id="visual-artifact-title" className="art-title text-sm sm:text-base font-semibold text-fg truncate">
                  {artifact.title}
                </h2>
                <span className="art-role text-[11px] px-2 py-0.5 rounded-full bg-rose-500/15 text-ink-rose border border-rose-400/30 shrink-0">
                  {artifactAuthorWithRole(artifact)}
                </span>
              </div>
              {artifact.summary && <p className="text-xs text-fg-2 mt-0.5 truncate">{artifact.summary}</p>}
            </div>

            <div className="flex items-center gap-1.5 shrink-0">
              {artifact.svg && (
                <div className="art-seg glass-pill rounded-lg p-0.5 flex text-[11px]">
                  <button
                    type="button"
                    aria-pressed={viewMode === "interactive"}
                    onClick={() => setViewMode("interactive")}
                    className={`pressable px-2 py-1 rounded-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-400/70 ${
                      viewMode === "interactive" ? "bg-rose-500/25 text-fg" : "text-fg-2 hover:text-fg"
                    }`}
                  >
                    Interactivo
                  </button>
                  <button
                    type="button"
                    aria-pressed={viewMode === "svg"}
                    onClick={() => setViewMode("svg")}
                    className={`pressable px-2 py-1 rounded-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-400/70 ${
                      viewMode === "svg" ? "bg-rose-500/25 text-fg" : "text-fg-2 hover:text-fg"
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
                  className="pressable px-2.5 py-1.5 rounded-lg text-[11px] font-medium text-fg-2 hover:text-fg hover:bg-fg/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-400/70"
                  title="Descargar PNG"
                >
                  PNG
                </button>
              )}
              <button
                type="button"
                onClick={downloadArtifact}
                aria-label={`Descargar visualización (${viewMode === "svg" && artifact.svg ? "SVG" : "HTML"})`}
                className="pressable p-2 rounded-lg text-fg-2 hover:text-fg hover:bg-fg/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-400/70"
                title={viewMode === "svg" && artifact.svg ? "Descargar SVG" : "Descargar HTML"}
              >
                <Download className="w-4 h-4" aria-hidden="true" />
              </button>
              <button
                type="button"
                onClick={() => setExpanded((v) => !v)}
                aria-label={expanded ? "Reducir visualización" : "Ampliar visualización"}
                className="pressable p-2 rounded-lg text-fg-2 hover:text-fg hover:bg-fg/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-400/70"
                title={expanded ? "Reducir" : "Ampliar"}
              >
                {expanded ? <Minimize2 className="w-4 h-4" aria-hidden="true" /> : <Maximize2 className="w-4 h-4" aria-hidden="true" />}
              </button>
              <button
                type="button"
                onClick={onClose}
                aria-label="Cerrar visualización"
                className="pressable p-2 rounded-lg text-fg-2 hover:text-fg hover:bg-fg/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-400/70"
                title="Cerrar (Esc)"
              >
                <X className="w-4 h-4" aria-hidden="true" />
              </button>
            </div>
          </div>

          <div className="art-body flex-1 overflow-auto" style={{ backgroundColor: "var(--artifact-canvas)" }}>
            {viewMode === "interactive" && artifact.spec ? (
              <ArtifactRenderer
                spec={artifact.spec}
                height={expanded ? 540 : 420}
                fallback={
                  artifact.html ? (
                    <iframe
                      title={artifact.title}
                      sandbox="allow-scripts"
                      srcDoc={themedHtml}
                      className="w-full h-full min-h-[420px] border-0"
                    />
                  ) : undefined
                }
              />
            ) : viewMode === "interactive" && artifact.html ? (
              <iframe
                title={artifact.title}
                sandbox="allow-scripts"
                srcDoc={themedHtml}
                className="w-full h-full min-h-[420px] border-0"
              />
            ) : (
              <div
                className="p-6 flex items-center justify-center min-h-[380px]"
                dangerouslySetInnerHTML={{ __html: sanitizeSvg(artifact.svg) }}
              />
            )}
          </div>
        </div>
      )}
    </ModalShell>
  );
};
