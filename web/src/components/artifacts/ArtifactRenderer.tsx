import React, { Component, Suspense, lazy } from "react";
import type { ArtifactSpec } from "../../types";

const EChartsArtifact = lazy(() => import("./EChartsArtifact"));
const MapLibreArtifact = lazy(() => import("./MapLibreArtifact"));
const MermaidArtifact = lazy(() => import("./MermaidArtifact"));
const HtmlWidgetArtifact = lazy(() => import("./HtmlWidgetArtifact"));
const KpiGridArtifact = lazy(() => import("./KpiGridArtifact"));
const CodeDiffArtifact = lazy(() => import("./CodeDiffArtifact"));
const AnalysisArtifact = lazy(() => import("./AnalysisArtifact"));

interface BoundaryState {
  hasError: boolean;
}

class ArtifactErrorBoundary extends Component<
  { fallback?: React.ReactNode; children: React.ReactNode },
  BoundaryState
> {
  state: BoundaryState = { hasError: false };

  static getDerivedStateFromError(): BoundaryState {
    return { hasError: true };
  }

  render() {
    if (this.state.hasError) {
      return (
        this.props.fallback ?? (
          <div className="p-4 text-xs text-slate-400">
            No se pudo cargar el renderizador nativo del artefacto.
          </div>
        )
      );
    }
    return this.props.children;
  }
}

interface ArtifactRendererProps {
  spec: ArtifactSpec;
  height?: number;
  fallback?: React.ReactNode;
}

export const ArtifactRenderer: React.FC<ArtifactRendererProps> = ({
  spec,
  height,
  fallback,
}) => {
  const loadingFallback = (
    <div className="p-6 flex items-center justify-center text-xs text-slate-400">
      Cargando visualización...
    </div>
  );

  return (
    <ArtifactErrorBoundary fallback={fallback}>
      <Suspense fallback={loadingFallback}>
        {spec.type === "chart" && (
          <EChartsArtifact payload={spec.payload} title={spec.title} height={height} />
        )}
        {spec.type === "map" && (
          <MapLibreArtifact payload={spec.payload} title={spec.title} height={height} />
        )}
        {spec.type === "mermaid" && (
          <MermaidArtifact code={String(spec.payload.code || "")} title={spec.title} />
        )}
        {spec.type === "kpi_grid" && <KpiGridArtifact payload={spec.payload} />}
        {spec.type === "html_widget" && (
          <HtmlWidgetArtifact payload={spec.payload} title={spec.title} height={height} />
        )}
        {spec.type === "analysis" && (
          <AnalysisArtifact payload={spec.payload} title={spec.title} height={height} />
        )}
        {spec.type === "code_diff" && (
          <CodeDiffArtifact payload={spec.payload} actions={spec.actions} />
        )}
      </Suspense>
    </ArtifactErrorBoundary>
  );
};

export default ArtifactRenderer;
