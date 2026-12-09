import React, { useEffect, useMemo, useRef, useState } from "react";
import { RotateCcw, ZoomIn, ZoomOut } from "lucide-react";
import type { NoteGraphEdge, NoteGraphNode, NotesGraphResponse } from "../types";

interface NotesGraphViewProps {
  graph: NotesGraphResponse | null;
  selectedNotePath: string | null;
  onSelectNote: (path: string) => void;
}

interface PositionedNode extends NoteGraphNode {
  x: number;
  y: number;
}

const FOLDER_COLORS: Record<string, string> = {
  "00_Inbox": "#38BDF8",
  "01_Proyectos": "#FBBF24",
  "02_Areas": "#34D399",
  "03_Diario": "#A78BFA",
  Recetas: "#FB923C",
  Gimnasio: "#F472B6",
  Ideas: "#2DD4BF",
  Recordatorios: "#F87171",
};

const DYNAMIC_PALETTE = ["#38BDF8", "#FB923C", "#F472B6", "#2DD4BF", "#A78BFA", "#34D399", "#FBBF24", "#818CF8"];

function folderColor(folder: string): string {
  if (FOLDER_COLORS[folder]) return FOLDER_COLORS[folder];
  let hash = 0;
  for (let i = 0; i < folder.length; i++) {
    hash = (hash * 31 + folder.charCodeAt(i)) >>> 0;
  }
  return DYNAMIC_PALETTE[hash % DYNAMIC_PALETTE.length];
}

function computeForceLayout(nodes: NoteGraphNode[], edges: NoteGraphEdge[]): Map<string, { x: number; y: number }> {
  const width = 760;
  const height = 480;
  const cx = width / 2;
  const cy = height / 2;

  const coords = new Map<string, { x: number; y: number; vx: number; vy: number }>();
  const n = Math.max(1, nodes.length);

  // Deterministic circular seed grouped loosely by folder
  nodes.forEach((node, idx) => {
    const angle = (idx / n) * Math.PI * 2;
    const r = 115 + (idx % 3) * 38;
    coords.set(node.id, {
      x: cx + Math.cos(angle) * r,
      y: cy + Math.sin(angle) * r,
      vx: 0,
      vy: 0,
    });
  });

  if (nodes.length <= 1) {
    if (nodes.length === 1) coords.set(nodes[0].id, { x: cx, y: cy, vx: 0, vy: 0 });
    return new Map(Array.from(coords.entries()).map(([id, p]) => [id, { x: p.x, y: p.y }]));
  }

  const iterations = 110;
  const repulsion = 4200;
  const springLen = 135;
  const springK = 0.045;
  const gravity = 0.022;

  for (let step = 0; step < iterations; step++) {
    // Pairwise repulsion
    for (let i = 0; i < nodes.length; i++) {
      const a = coords.get(nodes[i].id)!;
      for (let j = i + 1; j < nodes.length; j++) {
        const b = coords.get(nodes[j].id)!;
        const dx = a.x - b.x || 0.01;
        const dy = a.y - b.y || 0.01;
        const distSq = Math.max(400, dx * dx + dy * dy);
        const dist = Math.sqrt(distSq);
        const force = repulsion / distSq;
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
      const desired = Math.max(85, springLen - edge.weight * 12);
      const force = (dist - desired) * springK;
      const fx = (dx / dist) * force;
      const fy = (dy / dist) * force;
      a.vx += fx;
      a.vy += fy;
      b.vx -= fx;
      b.vy -= fy;
    }

    // Gentle gravity + damping + bounds clamp
    for (const node of nodes) {
      const p = coords.get(node.id)!;
      p.vx = (p.vx + (cx - p.x) * gravity) * 0.78;
      p.vy = (p.vy + (cy - p.y) * gravity) * 0.78;
      p.x = Math.max(52, Math.min(width - 52, p.x + p.vx));
      p.y = Math.max(44, Math.min(height - 44, p.y + p.vy));
    }
  }

  return new Map(Array.from(coords.entries()).map(([id, p]) => [id, { x: p.x, y: p.y }]));
}

export const NotesGraphView: React.FC<NotesGraphViewProps> = ({
  graph,
  selectedNotePath,
  onSelectNote,
}) => {
  const [hoveredId, setHoveredId] = useState<string | null>(null);
  const [activeTag, setActiveTag] = useState<string | null>(null);
  const [customPositions, setCustomPositions] = useState<Record<string, { x: number; y: number }>>({});
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });

  const svgRef = useRef<SVGSVGElement | null>(null);
  const draggingNodeRef = useRef<{ id: string; moved: boolean } | null>(null);
  const panningRef = useRef<{ startX: number; startY: number; origPanX: number; origPanY: number } | null>(null);

  const basePositions = useMemo(() => {
    if (!graph) return new Map<string, { x: number; y: number }>();
    return computeForceLayout(graph.nodes, graph.edges);
  }, [graph]);

  useEffect(() => {
    setCustomPositions({});
  }, [graph]);

  const positionedNodes: PositionedNode[] = useMemo(() => {
    if (!graph) return [];
    return graph.nodes.map((n) => {
      const pos = customPositions[n.id] || basePositions.get(n.id) || { x: 380, y: 240 };
      return { ...n, x: pos.x, y: pos.y };
    });
  }, [graph, customPositions, basePositions]);

  const nodeMap = useMemo(() => new Map(positionedNodes.map((n) => [n.id, n])), [positionedNodes]);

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

  const clientToSvgCoords = (clientX: number, clientY: number) => {
    const rect = svgRef.current?.getBoundingClientRect();
    if (!rect) return { x: 380, y: 240 };
    const normX = ((clientX - rect.left) / rect.width) * 760;
    const normY = ((clientY - rect.top) / rect.height) * 480;
    return {
      x: (normX - 380 - pan.x) / zoom + 380,
      y: (normY - 240 - pan.y) / zoom + 240,
    };
  };

  const handlePointerMove = (e: React.PointerEvent<SVGSVGElement>) => {
    if (draggingNodeRef.current) {
      draggingNodeRef.current.moved = true;
      const pt = clientToSvgCoords(e.clientX, e.clientY);
      const id = draggingNodeRef.current.id;
      setCustomPositions((prev) => ({
        ...prev,
        [id]: {
          x: Math.max(30, Math.min(730, pt.x)),
          y: Math.max(30, Math.min(450, pt.y)),
        },
      }));
      return;
    }
    if (panningRef.current) {
      const dx = e.clientX - panningRef.current.startX;
      const dy = e.clientY - panningRef.current.startY;
      setPan({ x: panningRef.current.origPanX + dx, y: panningRef.current.origPanY + dy });
    }
  };

  const handlePointerUp = () => {
    draggingNodeRef.current = null;
    panningRef.current = null;
  };

  const hoveredNode = hoveredId ? nodeMap.get(hoveredId) : null;

  return (
    <div className="flex flex-col h-full min-h-[380px]">
      {/* Tag cluster filter strip + Zoom controls */}
      <div className="px-4 py-2.5 border-b border-white/8 flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-1.5 min-w-0">
          <span className="text-[10px] uppercase tracking-wider text-slate-400 mr-1">Etiquetas:</span>
          {graph.tags.slice(0, 10).map((item) => {
            const selected = activeTag === item.tag;
            return (
              <button
                key={item.tag}
                type="button"
                onClick={() => setActiveTag((cur) => (cur === item.tag ? null : item.tag))}
                className={`px-2 py-0.5 rounded-full text-[11px] border transition ${
                  selected
                    ? "bg-amber-500/25 border-amber-400/50 text-amber-100"
                    : "bg-white/[0.03] border-white/10 text-slate-300 hover:border-white/25"
                }`}
              >
                #{item.tag} <span className="text-slate-400 font-mono-tabular">({item.count})</span>
              </button>
            );
          })}
        </div>

        <div className="flex items-center gap-1 shrink-0">
          <button
            type="button"
            onClick={() => setZoom((z) => Math.min(2.2, Number((z + 0.2).toFixed(2))))}
            className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-white/5"
            title="Acercar"
          >
            <ZoomIn className="w-3.5 h-3.5" />
          </button>
          <button
            type="button"
            onClick={() => setZoom((z) => Math.max(0.55, Number((z - 0.2).toFixed(2))))}
            className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-white/5"
            title="Alejar"
          >
            <ZoomOut className="w-3.5 h-3.5" />
          </button>
          <button
            type="button"
            onClick={() => {
              setZoom(1);
              setPan({ x: 0, y: 0 });
              setCustomPositions({});
              setActiveTag(null);
            }}
            className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-white/5"
            title="Centrar grafo"
          >
            <RotateCcw className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>

      {/* Interactive SVG graph canvas */}
      <div className="relative flex-1 min-h-[320px] bg-black/20 overflow-hidden select-none">
        <svg
          ref={svgRef}
          viewBox="0 0 760 480"
          className="w-full h-full cursor-grab active:cursor-grabbing"
          onPointerDown={(e) => {
            if (e.target === svgRef.current) {
              panningRef.current = { startX: e.clientX, startY: e.clientY, origPanX: pan.x, origPanY: pan.y };
            }
          }}
          onPointerMove={handlePointerMove}
          onPointerUp={handlePointerUp}
          onPointerLeave={handlePointerUp}
          onWheel={(e) => {
            e.preventDefault();
            const delta = e.deltaY < 0 ? 0.1 : -0.1;
            setZoom((z) => Math.max(0.55, Math.min(2.2, Number((z + delta).toFixed(2)))));
          }}
        >
          <g transform={`translate(${380 + pan.x}, ${240 + pan.y}) scale(${zoom}) translate(-380, -240)`}>
            {/* Edges */}
            {graph.edges.map((edge, idx) => {
              const a = nodeMap.get(edge.source);
              const b = nodeMap.get(edge.target);
              if (!a || !b) return null;

              const matchesTag = activeTag ? edge.shared_tags.includes(activeTag) : false;
              const matchesFocus = focusNodeId ? edge.source === focusNodeId || edge.target === focusNodeId : false;
              const dimmed = Boolean((activeTag && !matchesTag) || (hoveredId && !matchesFocus));

              const mx = (a.x + b.x) / 2;
              const my = (a.y + b.y) / 2;

              return (
                <g key={`${edge.source}-${edge.target}-${idx}`} opacity={dimmed ? 0.12 : matchesFocus || matchesTag ? 0.95 : 0.42}>
                  <line
                    x1={a.x}
                    y1={a.y}
                    x2={b.x}
                    y2={b.y}
                    stroke={edge.kind === "wikilink" ? "#FBBF24" : matchesTag || matchesFocus ? "#38BDF8" : "#64748B"}
                    strokeWidth={matchesFocus || matchesTag ? 2 : Math.min(2.2, 0.8 + edge.weight * 0.4)}
                    strokeDasharray={edge.kind === "wikilink" ? undefined : "4 3"}
                  />
                  {(matchesFocus || matchesTag) && edge.shared_tags.length > 0 && (
                    <text
                      x={mx}
                      y={my - 4}
                      textAnchor="middle"
                      fill="#CBD5E1"
                      fontSize="9"
                      className="pointer-events-none"
                    >
                      {edge.shared_tags.slice(0, 2).map((t) => `#${t}`).join(" ")}
                    </text>
                  )}
                </g>
              );
            })}

            {/* Nodes */}
            {positionedNodes.map((node) => {
              const color = folderColor(node.folder);
              const isSelected = selectedNotePath === node.id;
              const isHovered = hoveredId === node.id;
              const hasActiveTag = activeTag ? node.tags.includes(activeTag) : false;
              const isNeighbor = hoveredId ? connectedIds.has(node.id) : true;
              const dimmed = Boolean((activeTag && !hasActiveTag) || (hoveredId && !isNeighbor));
              const radius = Math.min(18, 8 + node.degree * 1.6);

              return (
                <g
                  key={node.id}
                  transform={`translate(${node.x}, ${node.y})`}
                  opacity={dimmed ? 0.22 : 1}
                  className="cursor-pointer transition-opacity duration-150"
                  onPointerEnter={() => setHoveredId(node.id)}
                  onPointerLeave={() => setHoveredId(null)}
                  onPointerDown={(e) => {
                    e.stopPropagation();
                    draggingNodeRef.current = { id: node.id, moved: false };
                  }}
                  onClick={(e) => {
                    e.stopPropagation();
                    if (!draggingNodeRef.current?.moved) {
                      onSelectNote(node.id);
                    }
                  }}
                >
                  {(isSelected || isHovered || hasActiveTag) && (
                    <circle r={radius + 6} fill="none" stroke={color} strokeWidth={1.5} opacity={0.65} />
                  )}
                  <circle
                    r={radius}
                    fill={color}
                    fillOpacity={isSelected ? 0.95 : 0.78}
                    stroke="#0F172A"
                    strokeWidth={1.5}
                  />
                  <text
                    y={radius + 13}
                    textAnchor="middle"
                    fill={isSelected || isHovered ? "#F8FAFC" : "#CBD5E1"}
                    fontSize={isSelected || isHovered ? "11" : "10"}
                    fontWeight={isSelected ? "600" : "400"}
                    className="pointer-events-none"
                  >
                    {node.title.length > 22 ? `${node.title.slice(0, 20)}…` : node.title}
                  </text>
                </g>
              );
            })}
          </g>
        </svg>

        {/* Legend + hover info */}
        <div className="pointer-events-none absolute bottom-3 left-3 right-3 flex flex-wrap items-center justify-between gap-2 text-[11px]">
          <div className="glass-pill px-3 py-1 rounded-full flex items-center gap-3">
            {Object.entries(FOLDER_COLORS).map(([folder, col]) => (
              <span key={folder} className="flex items-center gap-1.5 text-slate-300">
                <span className="w-2 h-2 rounded-full" style={{ backgroundColor: col }} />
                {folder}
              </span>
            ))}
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
