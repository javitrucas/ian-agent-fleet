import React, { useEffect, useMemo, useRef, useState } from "react";
import * as maplibregl from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
// MapLibre 6 resuelve su worker como `./maplibre-gl-worker.mjs` junto al bundle, fichero que Vite
// no emite: sin esto el mapa queda en blanco ("Worker failed to load"). Lo emitimos como asset.
import maplibreWorkerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?url";
import { ExternalLink, MapPin, Mountain, Navigation } from "lucide-react";
import { useDocumentTheme } from "../../hooks/useDocumentTheme";

maplibregl.setWorkerUrl(maplibreWorkerUrl);

interface MapMarkerItem {
  name: string;
  lat: number;
  lon: number;
  role?: "origin" | "stop" | "destination" | string;
  detail?: string;
}

interface ElevationPoint {
  km?: number;
  ele_m?: number;
}

interface MapLibreArtifactProps {
  payload: Record<string, unknown>;
  title: string;
  height?: number;
}

const CARTO_DARK_STYLE = "https://basemaps.cartocdn.com/gl/dark-matter-gl-style/style.json";
const CARTO_LIGHT_STYLE = "https://basemaps.cartocdn.com/gl/positron-gl-style/style.json";

function roleColor(role?: string): string {
  const r = (role || "stop").toLowerCase();
  if (r === "origin") return "#34d399";
  if (r === "destination") return "#df6c4f";
  return "#e89b48";
}

function escapeHtml(text: string): string {
  return text
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function buildElevationSvgPath(points: ElevationPoint[]): { line: string; area: string; minM: number; maxM: number } | null {
  const valid = points.filter((p) => typeof p.ele_m === "number" && Number.isFinite(p.ele_m));
  if (valid.length < 2) return null;
  const eles = valid.map((p) => Number(p.ele_m));
  const minM = Math.min(...eles);
  const maxM = Math.max(...eles);
  const span = Math.max(10, maxM - minM);
  const w = 320;
  const h = 44;
  const coords = valid.map((p, idx) => {
    const x = (idx / (valid.length - 1)) * w;
    const y = h - 4 - ((Number(p.ele_m) - minM) / span) * (h - 10);
    return [x.toFixed(1), y.toFixed(1)];
  });
  const line = coords.map((c, i) => `${i === 0 ? "M" : "L"}${c[0]},${c[1]}`).join(" ");
  const area = `${line} L${w},${h} L0,${h} Z`;
  return { line, area, minM: Math.round(minM), maxM: Math.round(maxM) };
}

export const MapLibreArtifact: React.FC<MapLibreArtifactProps> = ({
  payload,
  title,
  height = 320,
}) => {
  const theme = useDocumentTheme();
  const containerRef = useRef<HTMLDivElement | null>(null);
  const [mapError, setMapError] = useState<string | null>(null);

  const geojson = useMemo(
    () =>
      (payload.geojson as GeoJSON.FeatureCollection | undefined) ?? {
        type: "FeatureCollection" as const,
        features: [],
      },
    [payload.geojson],
  );
  const markers = useMemo(
    () => (Array.isArray(payload.markers) ? (payload.markers as MapMarkerItem[]) : []),
    [payload.markers],
  );
  const bounds = useMemo(() => {
    if (Array.isArray(payload.bounds) && payload.bounds.length === 2) {
      return payload.bounds as [[number, number], [number, number]];
    }
    return null;
  }, [payload.bounds]);
  const center = useMemo<[number, number]>(() => {
    if (Array.isArray(payload.center) && payload.center.length >= 2) {
      return [Number(payload.center[0]), Number(payload.center[1])];
    }
    if (markers.length > 0) return [Number(markers[0].lon), Number(markers[0].lat)];
    return [-3.7038, 40.4168];
  }, [payload.center, markers]);

  const distanceKm = Number(payload.distance_km ?? 0);
  const durationText = String(payload.duration_text ?? "").trim();
  const mode = String(payload.mode ?? "driving");
  const modeLabel =
    ({ driving: "En coche", car: "En coche", foot: "A pie", walking: "A pie", cycling: "En bici", bike: "En bici" } as Record<string, string>)[
      mode.toLowerCase()
    ] ?? mode;
  const mapUrl = String(payload.map_url ?? "").trim();
  const elevationPoints = Array.isArray(payload.elevation_profile)
    ? (payload.elevation_profile as ElevationPoint[])
    : [];
  const elevationSvg = useMemo(() => buildElevationSvgPath(elevationPoints), [elevationPoints]);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;

    let map: maplibregl.Map | null = null;
    const activeMarkers: maplibregl.Marker[] = [];

    try {
      map = new maplibregl.Map({
        container: el,
        style: theme === "light" ? CARTO_LIGHT_STYLE : CARTO_DARK_STYLE,
        center,
        zoom: 12,
        attributionControl: { compact: true },
      });
      map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");

      const addOverlay = () => {
        if (!map) return;
        if (!map.getSource("ian-route-source")) {
          map.addSource("ian-route-source", {
            type: "geojson",
            data: geojson,
          });
        }
        if (!map.getLayer("ian-route-casing")) {
          map.addLayer({
            id: "ian-route-casing",
            type: "line",
            source: "ian-route-source",
            filter: ["==", ["geometry-type"], "LineString"],
            layout: { "line-join": "round", "line-cap": "round" },
            paint: {
              "line-color": theme === "light" ? "#1c1917" : "#100f14",
              "line-opacity": 0.45,
              "line-width": 7,
            },
          });
        }
        if (!map.getLayer("ian-route-line")) {
          map.addLayer({
            id: "ian-route-line",
            type: "line",
            source: "ian-route-source",
            filter: ["==", ["geometry-type"], "LineString"],
            layout: { "line-join": "round", "line-cap": "round" },
            paint: {
              "line-color": "#e89b48",
              "line-width": 4,
              "line-opacity": 0.95,
            },
          });
        }

        if (bounds) {
          map.fitBounds(bounds, { padding: 44, maxZoom: 15, duration: 0 });
        }
      };

      map.on("load", addOverlay);
      map.on("error", () => {
        // Ignore single tile errors if map already initialized
      });

      for (const m of markers) {
        const dot = document.createElement("button");
        dot.type = "button";
        dot.ariaLabel = m.name;
        dot.style.width = "14px";
        dot.style.height = "14px";
        dot.style.borderRadius = "9999px";
        dot.style.backgroundColor = roleColor(m.role);
        dot.style.border = "2px solid #f6f1e7";
        dot.style.boxShadow = "0 2px 8px rgba(0,0,0,0.45)";
        dot.style.cursor = "pointer";

        const popupHtml = `<div style="font-family:var(--font-sans,system-ui,sans-serif);color:#1c1917;font-size:12px;line-height:1.35">
          <strong>${escapeHtml(m.name)}</strong>
          ${m.detail ? `<div style="color:#57534e;margin-top:2px">${escapeHtml(m.detail)}</div>` : ""}
        </div>`;

        const marker = new maplibregl.Marker({ element: dot })
          .setLngLat([Number(m.lon), Number(m.lat)])
          .setPopup(new maplibregl.Popup({ offset: 14, closeButton: false }).setHTML(popupHtml))
          .addTo(map);
        activeMarkers.push(marker);
      }

      // El contenedor cambia de tamaño tras montar (carga perezosa, burbuja del chat que crece):
      // reencuadramos la ruta mientras el usuario no haya movido el mapa a mano.
      let userMoved = false;
      map.on("dragstart", () => {
        userMoved = true;
      });
      map.on("zoomstart", (e) => {
        if ((e as { originalEvent?: Event }).originalEvent) userMoved = true;
      });
      const observer = new ResizeObserver(() => {
        if (!map) return;
        map.resize();
        if (bounds && !userMoved) map.fitBounds(bounds, { padding: 44, maxZoom: 15, duration: 0 });
      });
      observer.observe(el);

      return () => {
        observer.disconnect();
        activeMarkers.forEach((mk) => mk.remove());
        map?.remove();
      };
    } catch (err) {
      setMapError(err instanceof Error ? err.message : "WebGL no disponible para el mapa interactivo.");
      return undefined;
    }
  }, [bounds, center, geojson, markers, theme]);

  return (
    <div className="w-full flex flex-col">
      <div className="px-3.5 py-2.5 border-b border-white/8 flex flex-wrap items-center justify-between gap-2 text-xs bg-white/[0.02]">
        <div className="flex flex-wrap items-center gap-3">
          {distanceKm > 0 && (
            <span className="inline-flex items-center gap-1.5 font-mono-tabular text-slate-200 font-medium">
              <Navigation className="w-3.5 h-3.5 text-amber-300" aria-hidden="true" />
              {distanceKm.toLocaleString("es-ES", { maximumFractionDigits: 1 })} km
            </span>
          )}
          {durationText && (
            <span className="font-mono-tabular text-slate-300">{durationText}</span>
          )}
          <span className="px-2 py-0.5 rounded-full text-[10.5px] font-medium bg-amber-500/15 text-amber-200 border border-amber-400/25">
            {modeLabel}
          </span>
        </div>

        {mapUrl && (
          <a
            href={mapUrl}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1 text-[11px] text-sky-300 hover:text-sky-200 underline underline-offset-2"
          >
            OpenStreetMap
            <ExternalLink className="w-3 h-3" aria-hidden="true" />
          </a>
        )}
      </div>

      {mapError ? (
        <div className="p-4 text-xs text-slate-300 space-y-2">
          <p className="text-amber-200 font-medium">{title}</p>
          <p className="text-slate-400">No se pudo iniciar WebGL en este navegador ({mapError}).</p>
          {markers.length > 0 && (
            <ul className="space-y-1">
              {markers.map((m, idx) => (
                <li key={`${m.name}-${idx}`} className="flex items-center gap-1.5">
                  <MapPin className="w-3.5 h-3.5 text-amber-300 shrink-0" aria-hidden="true" />
                  <span>{m.name}</span>
                  {m.detail && <span className="text-slate-400">· {m.detail}</span>}
                </li>
              ))}
            </ul>
          )}
        </div>
      ) : (
        <div
          ref={containerRef}
          aria-label={`Mapa interactivo: ${title}`}
          style={{ height: `${height}px`, width: "100%" }}
          className="relative"
        />
      )}

      {markers.length > 0 && (
        <div className="px-3.5 py-2 border-t border-white/8 flex flex-wrap gap-2 text-[11px] text-slate-300 bg-white/[0.015]">
          {markers.map((m, idx) => (
            <span
              key={`${m.name}-${idx}`}
              className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-md bg-white/[0.04] border border-white/8"
            >
              <span
                aria-hidden="true"
                className="w-2 h-2 rounded-full shrink-0"
                style={{ backgroundColor: roleColor(m.role) }}
              />
              <span className="truncate max-w-[180px]">{m.name}</span>
            </span>
          ))}
        </div>
      )}

      {elevationSvg && (
        <div className="px-3.5 py-2 border-t border-white/8 flex items-center gap-3 bg-white/[0.02]">
          <div className="flex items-center gap-1.5 text-[11px] text-slate-400 shrink-0">
            <Mountain className="w-3.5 h-3.5 text-amber-300" aria-hidden="true" />
            <span className="font-mono-tabular">
              {elevationSvg.minM}m – {elevationSvg.maxM}m
            </span>
          </div>
          <svg viewBox="0 0 320 44" className="w-full h-9 overflow-visible" aria-hidden="true">
            <path d={elevationSvg.area} fill="rgba(232, 155, 72, 0.16)" />
            <path d={elevationSvg.line} fill="none" stroke="#e89b48" strokeWidth="1.8" />
          </svg>
        </div>
      )}
    </div>
  );
};

export default MapLibreArtifact;
