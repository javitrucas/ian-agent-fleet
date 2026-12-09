import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { RotateCcw, ZoomIn, ZoomOut } from "lucide-react";
import type { NoteGraphEdge, NoteGraphNode, NotesGraphResponse } from "../types";
import { useReducedMotion } from "./uiMotion";

interface NotesGraphViewProps {
  graph: NotesGraphResponse | null;
  selectedNotePath: string | null;
  searchQuery?: string;
  onSelectNote: (path: string) => void;
}

interface PositionedNode extends NoteGraphNode {
  x: number;
  y: number;
}

const VIEW_W = 760;
const VIEW_H = 480;
const CX = VIEW_W / 2;
const CY = VIEW_H / 2;

const FOLDER_COLORS: Record<string, string> = {
  "00_Inbox": "#60A5FA",
  "01_Proyectos": "#E89B48",
  "02_Areas": "#63A389",
  "03_Diario": "#A78BFA",
  Recetas: "#DF6C4F",
  Gimnasio: "#F472B6",
  Ideas: "#2DD4BF",
  Recordatorios: "#E6BA73",
};

const DYNAMIC_PALETTE = [
  "#E89B48",
  "#60A5FA",
  "#63A389",
  "#DF6C4F",
  "#A78BFA",
  "#E6BA73",
  "#2DD4BF",
  "#F472B6",
];

function folderColor(folder: string): string {
  if (FOLDER_COLORS[folder]) return FOLDER_COLORS[folder];
  let hash = 0;
  for (let i = 0; i < folder.length; i++) {
    hash = (hash * 31 + folder.charCodeAt(i)) >>> 0;
  }
  return DYNAMIC_PALETTE[hash % DYNAMIC_PALETTE.length];
}

function computeForceLayout(
  nodes: NoteGraphNode[],
  edges: NoteGraphEdge[],
): Map<string, { x: number; y: number }> {
  const coords = new Map<string, { x: number; y: number; vx: number; vy: number }>();
  const n = Math.max(1, nodes.length);

  // Deterministic folder-clustered circular seed
  const uniqueFolders = Array.from(new Set(nodes.map((nd) => nd.folder || "Raíz")));
  const folderAngle = new Map<string, number>(
    uniqueFolders.map((f, idx) => [f, (idx / Math.max(1, uniqueFolders.length)) * Math.PI * 2]),
  );

  nodes.forEach((node, idx) => {
    const fAng = folderAngle.get(node.folder || "Raíz") ?? 0;
    const spread = ((idx % 5) - 2) * 0.28 + (idx / n) * 0.35;
    const angle = fAng + spread;
    const r = nodes.length <= 4 ? 105 : 120 + (idx % 3) * 34;
    coords.set(node.id, {
      x: CX + Math.cos(angle) * r,
      y: CY + Math.sin(angle) * r,
      vx: 0,
      vy: 0,
    });
  });

  if (nodes.length <= 1) {
    if (nodes.length === 1) coords.set(nodes[0].id, { x: CX, y: CY, vx: 0, vy: 0 });
    return new Map(Array.from(coords.entries()).map(([id, p]) => [id, { x: p.x, y: p.y }]));
  }

  const iterations = 120;
  const repulsion = 5200;
  const springLen = 142;
  const springK = 0.042;
  const gravity = 0.018;
  const minCollisionDist = 72;

  for (let step = 0; step < iterations; step++) {
    // Pairwise repulsion + label-aware collision separation
    for (let i = 0; i < nodes.length; i++) {
      const a = coords.get(nodes[i].id)!;
      for (let j = i + 1; j < nodes.length; j++) {
        const b = coords.get(nodes[j].id)!;
        const dx = a.x - b.x || 0.01;
        const dy = a.y - b.y || 0.01;
        const distSq = Math.max(480, dx * dx + dy * dy);
        const dist = Math.sqrt(distSq);
        let force = repulsion / distSq;
        if (dist < minCollisionDist) {
          force += (minCollisionDist - dist) * 0.16;
        }
        const fx = (dx / dist) * force;
        const fy = (dy / dist) * force;
        a.vx += fx;
        a.vy += fy;
        b.vx -= fx;
        b.vy -= fy;
      }
    }

    // Spring attraction along edges
    for (const edge of edges) {
      const a = coords.get(edge.source);
      const b = coords.get(edge.target);
      if (!a || !b) continue;
      const dx = b.x - a.x;
      const dy = b.y - a.y;
      const dist = Math.max(1, Math.sqrt(dx * dx + dy * dy));
      const desired = Math.max(94, springLen - edge.weight * 10);
      const force = (dist - desired) * springK;
      const fx = (dx / dist) * force;
      const fy = (dy / dist) * force;
      a.vx += fx;
      a.vy += fy;
      b.vx -= fx;
      b.vy -= fy;
    }

    // Mild folder cohesion + center gravity + damping + bounds
    for (const node of nodes) {
      const p = coords.get(node.id)!;
      const fAng = folderAngle.get(node.folder || "Raíz") ?? 0;
      const anchorX = CX + Math.cos(fAng) * 45;
      const anchorY = CY + Math.sin(fAng) * 32;
      p.vx = (p.vx + (CX - p.x) * gravity + (anchorX - p.x) * 0.008) * 0.76;
      p.vy = (p.vy + (CY - p.y) * gravity + (anchorY - p.y) * 0.008) * 0.76;
      p.x = Math.max(64, Math.min(VIEW_W - 64, p.x + p.vx));
      p.y = Math.max(48, Math.min(VIEW_H - 52, p.y + p.vy));
    }
  }

  return new Map(Array.from(coords.entries()).map(([id, p]) => [id, { x: p.x, y: p.y }]));
}

function clampZoom(z: number): number {
  return Math.max(0.55, Math.min(2.4, Math.round(z * 100) / 100));
}

function buildCurvedEdgePath(
  ax: number,
  ay: number,
  bx: number,
  by: number,
  idx: number,
): { d: string; labelX: number; labelY: number } {
  const dx = bx - ax;
  const dy = by - ay;
  const dist = Math.max(1, Math.hypot(dx, dy));
  const bow = ((idx % 2 === 0 ? 1 : -1) * Math.min(22, dist * 0.1));
  const nx = -dy / dist;
  const ny = dx / dist;
  const cx = (ax + bx) / 2 + nx * bow;
  const cy = (ay + by) / 2 + ny * bow;
  return {
    d: `M ${ax.toFixed(1)} ${ay.toFixed(1)} Q ${cx.toFixed(1)} ${cy.toFixed(1)} ${bx.toFixed(1)} ${by.toFixed(1)}`,
    labelX: (ax + 2 * cx + bx) / 4,
    labelY: (ay + 2 * cy + by) / 4,
  };
}

export const NotesGraphView: React.FC<NotesGraphViewProps> = ({
  graph,
  selectedNotePath,
  searchQuery = "",
  onSelectNote,
}) => {
  const [hoveredId, setHoveredId] = useState<string | null>(null);
  const [activeTag, setActiveTag] = useState<string | null>(null);
  const [activeFolderFilter, setActiveFolderFilter] = useState<string | null>(null);
  const [customPositions, setCustomPositions] = useState<Record<string, { x: number; y: number }>>({});
  const [zoomPct, setZoomPct] = useState(100);
  const reducedMotion = useReducedMotion();

  const svgRef = useRef<SVGSVGElement | null>(null);
  const worldGroupRef = useRef<SVGGElement | null>(null);
  const viewRef = useRef({ zoom: 1, panX: 0, panY: 0 });
  const resetAnimRafRef = useRef<number>(0);
  const dragRafRef = useRef<number>(0);
  const pendingDragPosRef = useRef<{ id: string; x: number; y: number } | null>(null);
  const draggingNodeRef = useRef<{ id: string; moved: boolean } | null>(null);
  const wasNodeDraggedRef = useRef(false);
  const hasGraph = Boolean(graph && graph.nodes.length > 0);
  const panningRef = useRef<{
    startClientX: number;
    startClientY: number;
    origPanX: number;
    origPanY: number;
  } | null>(null);

  const applyCameraTransform = useCallback(() => {
    const g = worldGroupRef.current;
    if (!g) return;
    const { zoom, panX, panY } = viewRef.current;
    g.setAttribute(
      "transform",
      `translate(${(CX + panX).toFixed(2)}, ${(CY + panY).toFixed(2)}) scale(${zoom.toFixed(3)}) translate(${-CX}, ${-CY})`,
    );
  }, []);

  const syncZoomIndicator = useCallback(() => {
    const pct = Math.round(viewRef.current.zoom * 100);
    setZoomPct((cur) => (cur === pct ? cur : pct));
  }, []);

  const basePositions = useMemo(() => {
    if (!graph) return new Map<string, { x: number; y: number }>();
    return computeForceLayout(graph.nodes, graph.edges);
  }, [graph]);

  useEffect(() => {
    setCustomPositions({});
    setActiveFolderFilter(null);
  }, [graph]);

  useEffect(() => {
    applyCameraTransform();
  }, [applyCameraTransform, graph]);

  useEffect(() => {
    return () => {
      if (resetAnimRafRef.current) window.cancelAnimationFrame(resetAnimRafRef.current);
      if (dragRafRef.current) window.cancelAnimationFrame(dragRafRef.current);
    };
  }, []);

  // Non-passive wheel listener anchored to cursor SVG coordinates
  useEffect(() => {
    const svg = svgRef.current;
    if (!svg || !hasGraph) return;
    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      if (resetAnimRafRef.current) window.cancelAnimationFrame(resetAnimRafRef.current);
      const rect = svg.getBoundingClientRect();
      if (!rect.width || !rect.height) return;

      const factor = e.deltaY < 0 ? 1.12 : 0.89;
      const oldZoom = viewRef.current.zoom;
      const newZoom = clampZoom(oldZoom * factor);
      if (newZoom === oldZoom) return;

      const svgX = ((e.clientX - rect.left) / rect.width) * VIEW_W;
      const svgY = ((e.clientY - rect.top) / rect.height) * VIEW_H;
      const ratio = newZoom / oldZoom;

      viewRef.current.panX = svgX - CX - (svgX - CX - viewRef.current.panX) * ratio;
      viewRef.current.panY = svgY - CY - (svgY - CY - viewRef.current.panY) * ratio;
      viewRef.current.zoom = newZoom;
      applyCameraTransform();
      syncZoomIndicator();
    };
    svg.addEventListener("wheel", onWheel, { passive: false });
    return () => svg.removeEventListener("wheel", onWheel);
  }, [applyCameraTransform, syncZoomIndicator, hasGraph]);

  const positionedNodes: PositionedNode[] = useMemo(() => {
    if (!graph) return [];
    return graph.nodes.map((n) => {
      const pos = customPositions[n.id] || basePositions.get(n.id) || { x: CX, y: CY };
      return { ...n, x: pos.x, y: pos.y };
    });
  }, [graph, customPositions, basePositions]);

  const nodeMap = useMemo(() => new Map(positionedNodes.map((n) => [n.id, n])), [positionedNodes]);

  // Derive folder legend strictly from folders actually present in the vault graph
  const presentFolders = useMemo(() => {
    if (!graph) return [];
    const counts = new Map<string, number>();
    for (const node of graph.nodes) {
      const key = node.folder || "Raíz";
      counts.set(key, (counts.get(key) || 0) + 1);
    }
    return Array.from(counts.entries())
      .sort((a, b) => a[0].localeCompare(b[0]))
      .map(([folder, count]) => ({ folder, count, color: folderColor(folder) }));
  }, [graph]);

  const normalizedQuery = searchQuery.trim().toLowerCase();

  const focusNodeId = hoveredId || selectedNotePath;
  const connectedIds = useMemo(() => {
    const set = new Set<string>();
    if (!focusNodeId || !graph) return set;
    set.add(focusNodeId);
    for (const e of graph.edges) {
      if (e.source === focusNodeId) set.add(e.target);
      if (e.target === focusNodeId) set.add(e.source);
    }
    return set;
  }, [focusNodeId, graph]);

  if (!graph || graph.nodes.length === 0) {
    return (
      <div className="h-full flex items-center justify-center text-xs text-slate-400 p-6">
        No hay notas suficientes para construir el grafo.
      </div>
    );
  }

  const clientToWorldCoords = (clientX: number, clientY: number) => {
    const rect = svgRef.current?.getBoundingClientRect();
    if (!rect || !rect.width || !rect.height) return { x: CX, y: CY };
    const normX = ((clientX - rect.left) / rect.width) * VIEW_W;
    const normY = ((clientY - rect.top) / rect.height) * VIEW_H;
    const { zoom, panX, panY } = viewRef.current;
    return {
      x: (normX - CX - panX) / zoom + CX,
      y: (normY - CY - panY) / zoom + CY,
    };
  };

  const handlePointerMove = (e: React.PointerEvent<SVGSVGElement>) => {
    if (draggingNodeRef.current) {
      draggingNodeRef.current.moved = true;
      wasNodeDraggedRef.current = true;
      const pt = clientToWorldCoords(e.clientX, e.clientY);
      pendingDragPosRef.current = {
        id: draggingNodeRef.current.id,
        x: Math.max(36, Math.min(VIEW_W - 36, pt.x)),
        y: Math.max(32, Math.min(VIEW_H - 36, pt.y)),
      };
      if (!dragRafRef.current) {
        dragRafRef.current = window.requestAnimationFrame(() => {
          dragRafRef.current = 0;
          const next = pendingDragPosRef.current;
          if (!next) return;
          setCustomPositions((prev) => ({
            ...prev,
            [next.id]: { x: next.x, y: next.y },
          }));
        });
      }
      return;
    }

    if (panningRef.current && svgRef.current) {
      const rect = svgRef.current.getBoundingClientRect();
      const scaleX = rect.width ? VIEW_W / rect.width : 1;
      const scaleY = rect.height ? VIEW_H / rect.height : 1;
      const dx = (e.clientX - panningRef.current.startClientX) * scaleX;
      const dy = (e.clientY - panningRef.current.startClientY) * scaleY;
      viewRef.current.panX = panningRef.current.origPanX + dx;
      viewRef.current.panY = panningRef.current.origPanY + dy;
      applyCameraTransform();
    }
  };

  const handlePointerUp = (e: React.PointerEvent<SVGSVGElement>) => {
    draggingNodeRef.current = null;
    panningRef.current = null;
    window.setTimeout(() => {
      wasNodeDraggedRef.current = false;
    }, 0);
    if (svgRef.current?.hasPointerCapture(e.pointerId)) {
      svgRef.current.releasePointerCapture(e.pointerId);
    }
  };

  const stepZoom = (delta: number) => {
    if (resetAnimRafRef.current) window.cancelAnimationFrame(resetAnimRafRef.current);
    viewRef.current.zoom = clampZoom(viewRef.current.zoom + delta);
    applyCameraTransform();
    syncZoomIndicator();
  };

  const resetCamera = () => {
    setCustomPositions({});
    setActiveTag(null);
    setActiveFolderFilter(null);
    if (resetAnimRafRef.current) window.cancelAnimationFrame(resetAnimRafRef.current);

    if (reducedMotion) {
      viewRef.current = { zoom: 1, panX: 0, panY: 0 };
      applyCameraTransform();
      syncZoomIndicator();
      return;
    }

    const startZoom = viewRef.current.zoom;
    const startPanX = viewRef.current.panX;
    const startPanY = viewRef.current.panY;
    const startAt = performance.now();
    const duration = 220;

    const tick = (now: number) => {
      const t = Math.min(1, (now - startAt) / duration);
      const eased = 1 - Math.pow(1 - t, 3);
      viewRef.current.zoom = startZoom + (1 - startZoom) * eased;
      viewRef.current.panX = startPanX * (1 - eased);
      viewRef.current.panY = startPanY * (1 - eased);
      applyCameraTransform();
      if (t < 1) {
        resetAnimRafRef.current = window.requestAnimationFrame(tick);
      } else {
        viewRef.current = { zoom: 1, panX: 0, panY: 0 };
        applyCameraTransform();
        syncZoomIndicator();
      }
    };
    resetAnimRafRef.current = window.requestAnimationFrame(tick);
  };

  const nodeMatchesFilter = (node: NoteGraphNode): boolean => {
    if (activeTag && !node.tags.includes(activeTag)) return false;
    if (activeFolderFilter && (node.folder || "Raíz") !== activeFolderFilter) return false;
    if (normalizedQuery) {
      const hay = `${node.title} ${node.id} ${node.summary} ${node.tags.join(" ")}`.toLowerCase();
      if (!hay.includes(normalizedQuery)) return false;
    }
    return true;
  };

  const hasAnyFilter = Boolean(activeTag || activeFolderFilter || normalizedQuery);
  const hoveredNode = hoveredId ? nodeMap.get(hoveredId) : null;

  return (
    <div className="flex flex-col h-full min-h-[380px]">
      {/* Tag cluster filter strip + Zoom controls */}
      <div className="px-4 py-2.5 border-b border-white/10 flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-1.5 min-w-0">
          <span className="text-[10px] uppercase tracking-wider text-slate-400 mr-1">Etiquetas:</span>
          {graph.tags.slice(0, 10).map((item) => {
            const selected = activeTag === item.tag;
            return (
              <button
                key={item.tag}
                type="button"
                aria-pressed={selected}
                onClick={() => setActiveTag((cur) => (cur === item.tag ? null : item.tag))}
                className={`pressable px-2.5 py-0.5 rounded-full text-[11px] border transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75 ${
                  selected
                    ? "bg-amber-500/20 border-amber-400/50 text-amber-200 font-medium"
                    : "bg-white/[0.025] border-white/10 text-slate-300 hover:border-white/25 hover:text-white"
                }`}
              >
                #{item.tag} <span className="text-slate-400 font-mono-tabular">({item.count})</span>
              </button>
            );
          })}
        </div>

        <div className="flex items-center gap-1 shrink-0">
          <span className="font-mono-tabular text-[10px] text-slate-400 mr-1 hidden sm:inline">
            {zoomPct}%
          </span>
          <button
            type="button"
            onClick={() => stepZoom(0.2)}
            aria-label="Acercar grafo"
            className="pressable p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-white/5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75"
            title="Acercar"
          >
            <ZoomIn className="w-3.5 h-3.5" aria-hidden="true" />
          </button>
          <button
            type="button"
            onClick={() => stepZoom(-0.2)}
            aria-label="Alejar grafo"
            className="pressable p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-white/5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75"
            title="Alejar"
          >
            <ZoomOut className="w-3.5 h-3.5" aria-hidden="true" />
          </button>
          <button
            type="button"
            onClick={resetCamera}
            aria-label="Centrar grafo y restablecer filtros"
            className="pressable p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-white/5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75"
            title="Centrar grafo"
          >
            <RotateCcw className="w-3.5 h-3.5" aria-hidden="true" />
          </button>
        </div>
      </div>

      {/* Interactive SVG graph canvas synced with dark/light Teatro theme */}
      <div
        className="relative flex-1 min-h-[320px] overflow-hidden select-none"
        style={{ backgroundColor: "var(--artifact-canvas)" }}
      >
        <svg
          ref={svgRef}
          viewBox={`0 0 ${VIEW_W} ${VIEW_H}`}
          role="region"
          aria-label="Mapa visual de notas y conexiones"
          className="w-full h-full cursor-grab active:cursor-grabbing touch-none"
          onPointerDown={(e) => {
            if (e.button !== 0) return;
            panningRef.current = {
              startClientX: e.clientX,
              startClientY: e.clientY,
              origPanX: viewRef.current.panX,
              origPanY: viewRef.current.panY,
            };
            e.currentTarget.setPointerCapture(e.pointerId);
          }}
          onPointerMove={handlePointerMove}
          onPointerUp={handlePointerUp}
          onPointerCancel={handlePointerUp}
        >
          <g ref={worldGroupRef}>
            {/* Curved semantic edges */}
            {graph.edges.map((edge, idx) => {
              const a = nodeMap.get(edge.source);
              const b = nodeMap.get(edge.target);
              if (!a || !b) return null;

              const srcMatch = nodeMatchesFilter(a);
              const dstMatch = nodeMatchesFilter(b);
              const matchesTag = activeTag ? edge.shared_tags.includes(activeTag) : true;
              const matchesFocus = focusNodeId ? edge.source === focusNodeId || edge.target === focusNodeId : false;
              const filterPass = hasAnyFilter ? srcMatch && dstMatch && matchesTag : true;
              const dimmed = Boolean((hasAnyFilter && !filterPass) || (hoveredId && !matchesFocus));

              const { d, labelX, labelY } = buildCurvedEdgePath(a.x, a.y, b.x, b.y, idx);

              return (
                <g
                  key={`${edge.source}-${edge.target}-${idx}`}
                  opacity={dimmed ? 0.1 : matchesFocus ? 0.92 : 0.45}
                  style={{
                    transition: reducedMotion ? "none" : "opacity 160ms var(--ease-out)",
                  }}
                >
                  <path
                    d={d}
                    fill="none"
                    stroke={
                      edge.kind === "wikilink"
                        ? "var(--accent-amber)"
                        : matchesFocus
                          ? "var(--ink-sky)"
                          : "var(--text-muted)"
                    }
                    strokeWidth={matchesFocus ? 2.1 : Math.min(2.2, 0.9 + edge.weight * 0.35)}
                    strokeDasharray={edge.kind === "wikilink" ? undefined : "4 3"}
                  />
                  {(matchesFocus || (activeTag && matchesTag)) && edge.shared_tags.length > 0 && (
                    <text
                      x={labelX}
                      y={labelY - 4}
                      textAnchor="middle"
                      fill="var(--chart-tick)"
                      fontSize="9"
                      className="pointer-events-none"
                    >
                      {edge.shared_tags.slice(0, 2).map((t) => `#${t}`).join(" ")}
                    </text>
                  )}
                </g>
              );
            })}

            {/* Interactive, keyboard-accessible nodes */}
            {positionedNodes.map((node) => {
              const color = folderColor(node.folder);
              const isSelected = selectedNotePath === node.id;
              const isHovered = hoveredId === node.id;
              const matchesFilter = nodeMatchesFilter(node);
              const isNeighbor = hoveredId ? connectedIds.has(node.id) : true;
              const dimmed = Boolean((hasAnyFilter && !matchesFilter) || (hoveredId && !isNeighbor));
              const radius = Math.min(18, 8.5 + node.degree * 1.5);

              return (
                <g
                  key={node.id}
                  transform={`translate(${node.x.toFixed(1)}, ${node.y.toFixed(1)})`}
                  opacity={dimmed ? 0.2 : 1}
                  role="button"
                  tabIndex={0}
                  aria-pressed={isSelected}
                  aria-label={`${node.title} · carpeta ${node.folder || "Raíz"}`}
                  className="cursor-pointer focus:outline-none"
                  style={{
                    transition: reducedMotion ? "none" : "opacity 160ms var(--ease-out)",
                  }}
                  onPointerEnter={() => setHoveredId(node.id)}
                  onPointerLeave={() => setHoveredId((cur) => (cur === node.id ? null : cur))}
                  onFocus={() => setHoveredId(node.id)}
                  onBlur={() => setHoveredId((cur) => (cur === node.id ? null : cur))}
                  onPointerDown={(e) => {
                    e.stopPropagation();
                    wasNodeDraggedRef.current = false;
                    draggingNodeRef.current = { id: node.id, moved: false };
                    svgRef.current?.setPointerCapture(e.pointerId);
                  }}
                  onClick={(e) => {
                    e.stopPropagation();
                    if (!wasNodeDraggedRef.current) {
                      onSelectNote(node.id);
                    }
                  }}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === " ") {
                      e.preventDefault();
                      onSelectNote(node.id);
                    }
                  }}
                >
                  {(isSelected || isHovered || (hasAnyFilter && matchesFilter)) && (
                    <circle
                      r={radius + 5.5}
                      fill="none"
                      stroke={color}
                      strokeWidth={1.6}
                      opacity={isSelected || isHovered ? 0.85 : 0.45}
                    />
                  )}
                  <circle
                    r={radius}
                    fill={color}
                    fillOpacity={isSelected ? 0.96 : 0.84}
                    stroke="var(--orb-bg)"
                    strokeWidth={2}
                  />
                  <text
                    y={radius + 14}
                    textAnchor="middle"
                    fill={isSelected || isHovered ? "var(--chart-label)" : "var(--chart-tick)"}
                    fontSize={isSelected || isHovered ? "11" : "10"}
                    fontWeight={isSelected ? "600" : "500"}
                    className="pointer-events-none"
                  >
                    {node.title.length > 22 ? `${node.title.slice(0, 20)}…` : node.title}
                  </text>
                </g>
              );
            })}
          </g>
        </svg>

        {/* Interactive folder legend (derived from present folders) + hover status */}
        <div className="pointer-events-none absolute bottom-3 left-3 right-3 flex flex-wrap items-center justify-between gap-2 text-[11px]">
          <div className="pointer-events-auto glass-pill px-2.5 py-1 rounded-full flex flex-wrap items-center gap-1.5">
            {presentFolders.map((item) => {
              const active = activeFolderFilter === item.folder;
              return (
                <button
                  key={item.folder}
                  type="button"
                  aria-pressed={active}
                  onClick={() => setActiveFolderFilter((cur) => (cur === item.folder ? null : item.folder))}
                  className={`pressable px-2 py-0.5 rounded-full flex items-center gap-1.5 transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75 ${
                    active ? "bg-white/15 text-slate-100 font-medium" : "text-slate-300 hover:text-white"
                  }`}
                >
                  <span
                    aria-hidden="true"
                    className="w-2 h-2 rounded-full shrink-0"
                    style={{ backgroundColor: item.color }}
                  />
                  <span>{item.folder}</span>
                </button>
              );
            })}
          </div>

          {hoveredNode && (
            <div className="glass-pill px-3 py-1 rounded-full text-slate-200 max-w-xs truncate">
              {hoveredNode.title} · {hoveredNode.tags.map((t) => `#${t}`).join(" ") || "sin etiquetas"}
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
