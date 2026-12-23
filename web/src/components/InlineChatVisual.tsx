import React, { useEffect, useRef, useState } from "react";
import { Download, Maximize2 } from "lucide-react";
import type { VisualArtifactItem } from "../types";
import { useDocumentTheme } from "../hooks/useDocumentTheme";
import { ArtifactRenderer } from "./artifacts/ArtifactRenderer";
import { sanitizeSvg } from "../utils/sanitize";
import { artifactAgentKey, artifactAuthor } from "../utils/artifactAuthor";
import { loadDeferredArtifact } from "../utils/deferredArtifact";

interface InlineChatVisualProps {
  artifact: VisualArtifactItem;
  onExpand: (artifact: VisualArtifactItem) => void;
}

function withInjectedTheme(html: string, theme: "dark" | "light"): string {
  if (!html) return html;
  return html.replace(/<html\b([^>]*)>/i, (_m, attrs: string) => {
    const cleaned = attrs.replace(/\s*data-theme=["'][^"']*["']/gi, "");
    return `<html${cleaned} data-theme="${theme}">`;
  });
}

function kindBadgeLabel(kind: string, specType?: string): string {
  const clean = (specType || kind || "").trim().toLowerCase();
  if (clean === "map") return "Mapa interactivo";
  if (clean === "analysis") return "Análisis de datos";
  if (clean === "table") return "Tabla interactiva";
  if (clean === "kpi" || clean === "kpi_grid") return "Indicadores";
  if (clean === "image") return "Imagen";
  if (clean === "screenshot") return "Captura del navegador";
  if (clean === "audio") return "Audio · voz nativa";
  if (clean === "diagram" || clean === "mermaid") return "Diagrama";
  if (clean === "html_widget") return "Widget interactivo";
  if (clean === "code" || clean === "code_diff") return "Código · Diff";
  return "Gráfica interactiva";
}

/**
 * Renders Natalia/Ian visual artifacts natively inside the assistant chat stream
 * (Gemini / ChatGPT Canvas style) with auto-sizing iframe height and dark/light sync.
 */
export const InlineChatVisual: React.FC<InlineChatVisualProps> = React.memo(({ artifact, onExpand }) =>
  artifact.deferred_url ? (
    <DeferredVisual artifact={artifact} url={artifact.deferred_url} onExpand={onExpand} />
  ) : (
    <LoadedVisual artifact={artifact} onExpand={onExpand} />
  ),
);

/** Hueco del tamaño de la captura: la pide cuando está a punto de verse. */
const DeferredVisual: React.FC<InlineChatVisualProps & { url: string }> = ({ artifact, url, onExpand }) => {
  const box = useRef<HTMLDivElement | null>(null);
  const [near, setNear] = useState(false);
  const [full, setFull] = useState<VisualArtifactItem | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    const el = box.current;
    if (!el || near) return;
    if (typeof IntersectionObserver === "undefined") return setNear(true);
    const io = new IntersectionObserver((entries) => entries.some((e) => e.isIntersecting) && setNear(true), {
      root: el.closest(".chat-scroll"),
      rootMargin: "500px 0px",
    });
    io.observe(el);
    return () => io.disconnect();
  }, [near]);

  useEffect(() => {
    if (!near || full || failed) return;
    let alive = true;
    loadDeferredArtifact(url).then(
      (art) => alive && setFull(art),
      () => alive && setFailed(true),
    );
    return () => {
      alive = false;
    };
  }, [near, full, failed, url]);

  if (full) return <LoadedVisual artifact={full} onExpand={onExpand} />;
  return (
    <div
      ref={box}
      data-agent={artifactAgentKey(artifact)}
      aria-busy={!failed}
      className="art-card mt-3 rounded-2xl overflow-hidden border border-fg/10 w-full h-[420px] flex flex-col items-center justify-center gap-3 px-4 text-center text-xs text-fg-2"
    >
      <span className="font-medium">{artifact.title || kindBadgeLabel(artifact.kind)}</span>
      {failed ? (
        <button type="button" onClick={() => setFailed(false)} className="pressable ui-btn px-3 py-1.5 rounded-lg border border-line text-fg">
          No se ha podido cargar. Reintentar
        </button>
      ) : (
        <span>Cargando…</span>
      )}
    </div>
  );
};

const LoadedVisual: React.FC<InlineChatVisualProps> = ({ artifact, onExpand }) => {
  const activeTheme = useDocumentTheme();
  const iframeRef = useRef<HTMLIFrameElement | null>(null);
  const [viewMode, setViewMode] = useState<"interactive" | "svg">(
    artifact.html || artifact.spec ? "interactive" : "svg",
  );
  const [frameHeight, setFrameHeight] = useState<number>(380);

  const isPureImage =
    artifact.kind === "image" && Boolean(artifact.png_b64) && !artifact.html;

  useEffect(() => {
    setViewMode(artifact.html || artifact.spec ? "interactive" : "svg");
    setFrameHeight(380);
  }, [artifact.artifact_id, artifact.html]);

  useEffect(() => {
    const onMessage = (event: MessageEvent) => {
      if (!iframeRef.current || event.source !== iframeRef.current.contentWindow) return;
      if (event.data && event.data.type === "ian-visual-height") {
        const nextH = Number(event.data.height);
        if (Number.isFinite(nextH) && nextH > 80) {
          setFrameHeight(Math.max(220, Math.min(540, Math.ceil(nextH) + 6)));
        }
      }
    };
    window.addEventListener("message", onMessage);
    return () => window.removeEventListener("message", onMessage);
  }, []);

  const themedHtml = withInjectedTheme(artifact.html, activeTheme);
  // Gráficas y mapas se pintan de forma nativa (ECharts / MapLibre). Su SVG/PNG de servidor es solo
  // un marcador de respaldo, así que no ofrecemos "SVG", "PNG" ni descarga HTML que no muestran nada
  // útil (y la gráfica ya trae su propio botón PNG de alta resolución).
  const nativeSpec = artifact.spec?.type === "chart" || artifact.spec?.type === "map" || artifact.spec?.type === "analysis";
  const author = artifactAuthor(artifact);
  const agentKey = artifactAgentKey(artifact);
  const headerTitle =
    viewMode === "svg" ? artifact.title : artifact.spec?.title || kindBadgeLabel(artifact.kind, artifact.spec?.type);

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

  const downloadArtifact = () => {
    const isSvg = viewMode === "svg" && Boolean(artifact.svg);
    const content = isSvg ? artifact.svg : themedHtml || artifact.svg;
    const blob = new Blob([content], { type: isSvg ? "image/svg+xml" : "text/html" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${artifact.artifact_id}.${isSvg ? "svg" : "html"}`;
    a.click();
    URL.revokeObjectURL(url);
  };

  if (isPureImage && artifact.png_b64) {
    return (
      <figure data-agent={agentKey} className="art-card art-card--image mt-3 rounded-2xl overflow-hidden border border-fg/10 bg-fg/[0.02] group relative">
        <div className="relative flex justify-center" style={{ backgroundColor: "var(--artifact-canvas)" }}>
          <img
            src={`data:image/png;base64,${artifact.png_b64}`}
            alt={artifact.title}
            loading="lazy"
            onClick={() => onExpand(artifact)}
            className="w-full max-h-[420px] object-contain cursor-zoom-in transition-transform duration-200"
          />
          <div className="absolute top-2.5 right-2.5 flex items-center gap-1 opacity-90 sm:opacity-0 sm:group-hover:opacity-100 focus-within:opacity-100 transition-opacity">
            <button
              type="button"
              onClick={downloadPng}
              aria-label="Descargar imagen PNG"
              title="Descargar PNG"
              className="pressable glass-pill p-1.5 rounded-lg text-fg hover:text-fg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-400/75"
            >
              <Download className="w-3.5 h-3.5" aria-hidden="true" />
            </button>
            <button
              type="button"
              onClick={() => onExpand(artifact)}
              aria-label="Ampliar imagen"
              title="Ampliar"
              className="pressable glass-pill p-1.5 rounded-lg text-fg hover:text-fg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-400/75"
            >
              <Maximize2 className="w-3.5 h-3.5" aria-hidden="true" />
            </button>
          </div>
        </div>
        {(artifact.title || artifact.summary) && (
          <figcaption className="art-foot px-3.5 py-2 border-t border-fg/8 text-[11px] text-fg-2 flex items-center justify-between gap-2">
            <span className="truncate font-medium text-fg-2">{artifact.title}</span>
            {artifact.summary && <span className="truncate opacity-80">{artifact.summary}</span>}
          </figcaption>
        )}
      </figure>
    );
  }

  return (
    <div data-agent={agentKey} className="art-card mt-3 rounded-2xl overflow-hidden border border-fg/10 shadow-lg w-full">
      {/* Minimal integrated header bar (no duplicate giant heading when interactive HTML shows it) */}
      <div className="art-head px-3.5 py-2 border-b border-fg/8 flex items-center justify-between gap-2 bg-fg/[0.025]">
        <div className="flex items-center gap-2 min-w-0">
          <span
            aria-hidden="true"
            className={`art-dot w-2 h-2 rounded-full shrink-0 ${
              artifact.kind === "code" ? "bg-indigo-400" : "bg-rose-400"
            }`}
          />
          <span className="art-title text-[11px] font-medium text-fg-2 truncate" title={`${author} · ${headerTitle}`}>
            {author} · {headerTitle}
          </span>
        </div>

        <div className="flex items-center gap-1 shrink-0">
          {!nativeSpec && artifact.svg && artifact.html && (
            <div className="art-seg rounded-lg p-0.5 flex bg-fg/[0.04] border border-fg/8 text-[10.5px]">
              <button
                type="button"
                aria-pressed={viewMode === "interactive"}
                onClick={() => setViewMode("interactive")}
                className={`pressable px-2 py-0.5 rounded-md transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75 ${
                  viewMode === "interactive" ? "bg-amber-500/20 text-fg" : "text-fg-2 hover:text-fg"
                }`}
              >
                Interactivo
              </button>
              <button
                type="button"
                aria-pressed={viewMode === "svg"}
                onClick={() => setViewMode("svg")}
                className={`pressable px-2 py-0.5 rounded-md transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75 ${
                  viewMode === "svg" ? "bg-amber-500/20 text-fg" : "text-fg-2 hover:text-fg"
                }`}
              >
                SVG
              </button>
            </div>
          )}

          {!nativeSpec && artifact.png_b64 && (
            <button
              type="button"
              onClick={downloadPng}
              aria-label="Descargar PNG"
              title="Descargar PNG"
              className="pressable px-2 py-1 rounded-lg text-[10px] font-medium text-fg-2 hover:text-fg hover:bg-fg/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-400/70"
            >
              PNG
            </button>
          )}
          {!nativeSpec && (
          <button
            type="button"
            onClick={downloadArtifact}
            aria-label={`Descargar (${viewMode === "svg" && artifact.svg ? "SVG" : "HTML"})`}
            title={viewMode === "svg" && artifact.svg ? "Descargar SVG" : "Descargar HTML"}
            className="pressable p-1.5 rounded-lg text-fg-2 hover:text-fg hover:bg-fg/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-400/70"
          >
            <Download className="w-3.5 h-3.5" aria-hidden="true" />
          </button>
          )}
          <button
            type="button"
            onClick={() => onExpand(artifact)}
            aria-label="Ampliar visualización"
            title="Ampliar"
            className="pressable p-1.5 rounded-lg text-fg-2 hover:text-fg hover:bg-fg/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-400/70"
          >
            <Maximize2 className="w-3.5 h-3.5" aria-hidden="true" />
          </button>
        </div>
      </div>

      {/* Canvas body */}
      <div className="art-body w-full overflow-hidden" style={{ backgroundColor: "var(--artifact-canvas)" }}>
        {viewMode === "interactive" && artifact.spec ? (
          <ArtifactRenderer
            spec={artifact.spec}
            fallback={
              artifact.html ? (
                <iframe
                  ref={iframeRef}
                  title={artifact.title}
                  sandbox="allow-scripts"
                  srcDoc={themedHtml}
                  style={{ height: `${frameHeight}px` }}
                  className="w-full border-0 block transition-[height] duration-150 ease-out"
                />
              ) : undefined
            }
          />
        ) : viewMode === "interactive" && artifact.html ? (
          <iframe
            ref={iframeRef}
            title={artifact.title}
            sandbox="allow-scripts"
            srcDoc={themedHtml}
            style={{ height: `${frameHeight}px` }}
            className="w-full border-0 block transition-[height] duration-150 ease-out"
          />
        ) : (
          <div
            className="p-4 flex items-center justify-center overflow-x-auto [&_svg]:max-w-full [&_svg]:h-auto"
            dangerouslySetInnerHTML={{ __html: sanitizeSvg(artifact.svg) }}
          />
        )}
      </div>
    </div>
  );
};
