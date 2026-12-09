import React, { useState } from "react";
import { Download, Maximize2, Minimize2, X } from "lucide-react";
import type { VisualArtifactItem } from "../types";

interface VisualArtifactModalProps {
  artifact: VisualArtifactItem | null;
  onClose: () => void;
}

export const VisualArtifactModal: React.FC<VisualArtifactModalProps> = ({ artifact, onClose }) => {
  const [expanded, setExpanded] = useState(false);
  const [viewMode, setViewMode] = useState<"interactive" | "svg">("interactive");

  if (!artifact) return null;

  const downloadSvg = () => {
    const blob = new Blob([artifact.svg || artifact.html], {
      type: artifact.svg ? "image/svg+xml" : "text/html",
    });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${artifact.artifact_id}.${artifact.svg ? "svg" : "html"}`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/65 backdrop-blur-sm" onClick={onClose}>
      <div
        className={`${
          expanded ? "w-[95vw] h-[90vh]" : "w-full max-w-3xl max-h-[85vh]"
        } glass-drawer rounded-3xl border border-rose-400/25 shadow-2xl flex flex-col overflow-hidden transition-all duration-300`}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between px-5 py-4 border-b border-white/10 gap-3">
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <span className="w-2.5 h-2.5 rounded-full bg-rose-400 shrink-0" />
              <h2 className="text-sm sm:text-base font-semibold text-white truncate">{artifact.title}</h2>
              <span className="text-[11px] px-2 py-0.5 rounded-full bg-rose-500/15 text-rose-200 border border-rose-400/30">
                Natalia · Grafista
              </span>
            </div>
            {artifact.summary && <p className="text-xs text-slate-400 mt-0.5 truncate">{artifact.summary}</p>}
          </div>

          <div className="flex items-center gap-1.5 shrink-0">
            {artifact.svg && (
              <div className="glass-pill rounded-lg p-0.5 flex text-[11px]">
                <button
                  type="button"
                  onClick={() => setViewMode("interactive")}
                  className={`px-2 py-1 rounded-md transition ${
                    viewMode === "interactive" ? "bg-rose-500/25 text-white" : "text-slate-400"
                  }`}
                >
                  Interactivo
                </button>
                <button
                  type="button"
                  onClick={() => setViewMode("svg")}
                  className={`px-2 py-1 rounded-md transition ${
                    viewMode === "svg" ? "bg-rose-500/25 text-white" : "text-slate-400"
                  }`}
                >
                  SVG
                </button>
              </div>
            )}

            <button
              type="button"
              onClick={downloadSvg}
              className="p-2 rounded-lg text-slate-400 hover:text-white hover:bg-white/10 transition"
              title="Descargar visualización"
            >
              <Download className="w-4 h-4" />
            </button>
            <button
              type="button"
              onClick={() => setExpanded((v) => !v)}
              className="p-2 rounded-lg text-slate-400 hover:text-white hover:bg-white/10 transition"
              title={expanded ? "Reducir" : "Ampliar"}
            >
              {expanded ? <Minimize2 className="w-4 h-4" /> : <Maximize2 className="w-4 h-4" />}
            </button>
            <button
              type="button"
              onClick={onClose}
              className="p-2 rounded-lg text-slate-400 hover:text-white hover:bg-white/10 transition"
              title="Cerrar"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>

        <div className="flex-1 bg-[#0b101b] overflow-auto">
          {viewMode === "interactive" && artifact.html ? (
            <iframe
              title={artifact.title}
              sandbox="allow-scripts"
              srcDoc={artifact.html}
              className="w-full h-full min-h-[420px] border-0"
            />
          ) : (
            <div
              className="p-6 flex items-center justify-center min-h-[380px]"
              dangerouslySetInnerHTML={{ __html: artifact.svg }}
            />
          )}
        </div>
      </div>
    </div>
  );
};
