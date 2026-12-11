import React, { useEffect, useMemo, useRef, useState } from "react";
import { Crosshair, Globe2, Info, Maximize2, Minus, Plus, Search, Sparkles } from "lucide-react";
import type { NoteGraphEdge, NoteGraphNode, NoteOrigin, NotesGraphResponse } from "../types";
import { AGENT_COLOR, ORIGIN_META, folderColor, folderLabel, originOf } from "../utils/notes";

interface NotesGraphViewProps {
  graph: NotesGraphResponse | null;
  selectedNotePath: string | null;
  onSelectNote: (path: string) => void;
}

type Scope = "local" | "global";
interface Pt {
  x: number;
  y: number;
}
interface View {
  k: number;
  x: number;
  y: number;
}

const VIEW_W = 1000;
const VIEW_H = 680;

function nodeRadius(n: NoteGraphNode, focus: boolean): number {
  return Math.min(18, 6.5 + Math.sqrt(n.degree) * 2.8) + (focus ? 3 : 0);
}

/** Deterministic force layout (Fruchterman–Reingold with cooling), seeded from cached positions
 *  so the graph does not jump around between selections. Folder anchors pull communities together. */
function layout(
  nodes: NoteGraphNode[],
  edges: NoteGraphEdge[],
  cache: Map<string, Pt>,
  pinned: string | null,
): Map<string, Pt> {
  const n = nodes.length;
  const pos = new Map<string, { x: number; y: number; dx: number; dy: number }>();
  if (n === 0) return new Map();
  const folders = Array.from(new Set(nodes.map((nd) => nd.folder)));
  const anchor = new Map(
    folders.map((f, i) => {
      const a = (i / Math.max(1, folders.length)) * Math.PI * 2;
      return [f, { x: VIEW_W / 2 + Math.cos(a) * 180, y: VIEW_H / 2 + Math.sin(a) * 140 }];
    }),
  );
  nodes.forEach((nd, i) => {
    const c = cache.get(nd.id);
    const an = anchor.get(nd.folder)!;
    const jitter = ((i * 9301 + 49297) % 233280) / 233280;
    pos.set(nd.id, {
      x: c ? c.x : an.x + Math.cos(jitter * 6.283) * 60,
      y: c ? c.y : an.y + Math.sin(jitter * 6.283) * 60,
      dx: 0,
      dy: 0,
    });
  });
  if (pinned && pos.has(pinned)) Object.assign(pos.get(pinned)!, { x: VIEW_W / 2, y: VIEW_H / 2 });
  if (n === 1) return new Map([[nodes[0].id, { x: VIEW_W / 2, y: VIEW_H / 2 }]]);

  const area = VIEW_W * VIEW_H;
  const L = Math.max(70, Math.min(170, Math.sqrt(area / n) * 0.75));
  const iterations = n <= 60 ? 320 : Math.max(90, Math.round(24000 / n));
  let temp = L * 1.4;
  const ids = nodes.map((nd) => nd.id);
  for (let it = 0; it < iterations; it++) {
    for (const id of ids) {
      const p = pos.get(id)!;
      p.dx = 0;
      p.dy = 0;
    }
    for (let i = 0; i < n; i++) {
      const a = pos.get(ids[i])!;
      for (let j = i + 1; j < n; j++) {
        const b = pos.get(ids[j])!;
        let dx = a.x - b.x;
        let dy = a.y - b.y;
        let d2 = dx * dx + dy * dy;
        if (d2 < 0.01) {
          dx = 0.1 * (i - j);
          dy = 0.1;
          d2 = dx * dx + dy * dy;
        }
        const d = Math.sqrt(d2);
        const f = (L * L) / d;
        a.dx += (dx / d) * f;
        a.dy += (dy / d) * f;
        b.dx -= (dx / d) * f;
        b.dy -= (dy / d) * f;
      }
    }
    for (const e of edges) {
      const a = pos.get(e.source);
      const b = pos.get(e.target);
      if (!a || !b) continue;
      const dx = a.x - b.x;
      const dy = a.y - b.y;
      const d = Math.max(0.1, Math.sqrt(dx * dx + dy * dy));
      const f = ((d * d) / L) * (e.kind === "agente" ? 0.6 : 1);
      a.dx -= (dx / d) * f;
      a.dy -= (dy / d) * f;
      b.dx += (dx / d) * f;
      b.dy += (dy / d) * f;
    }
    for (const nd of nodes) {
      const p = pos.get(nd.id)!;
      const an = anchor.get(nd.folder)!;
      p.dx += (an.x - p.x) * 0.9 + (VIEW_W / 2 - p.x) * 0.35;
      p.dy += (an.y - p.y) * 0.9 + (VIEW_H / 2 - p.y) * 0.35;
      if (nd.id === pinned) continue;
      const disp = Math.sqrt(p.dx * p.dx + p.dy * p.dy) || 1;
      const step = Math.min(disp, temp);
      p.x += (p.dx / disp) * step;
      p.y += (p.dy / disp) * step;
    }
    temp = Math.max(1.5, temp * 0.975);
  }
  const out = new Map<string, Pt>();
  pos.forEach((p, id) => out.set(id, { x: p.x, y: p.y }));
  return out;
}

function fitView(points: Pt[]): View {
  if (points.length === 0) return { k: 1, x: 0, y: 0 };
  const xs = points.map((p) => p.x);
  const ys = points.map((p) => p.y);
  const minX = Math.min(...xs) - 60;
  const maxX = Math.max(...xs) + 60;
  const minY = Math.min(...ys) - 50;
  const maxY = Math.max(...ys) + 60;
  const k = Math.max(0.35, Math.min(2.2, Math.min(VIEW_W / (maxX - minX), VIEW_H / (maxY - minY))));
  return { k, x: VIEW_W / 2 - ((minX + maxX) / 2) * k, y: VIEW_H / 2 - ((minY + maxY) / 2) * k };
}

const NodeShape: React.FC<{ node: NoteGraphNode; r: number; color: string; focus: boolean }> = ({ node, r, color, focus }) => {
  const origin = originOf(node.origin, node.id);
  if (origin === "agente") {
    const s = r * 0.95;
    return (
      <rect
        x={-s}
        y={-s}
        width={s * 2}
        height={s * 2}
        rx={2.5}
        transform="rotate(45)"
        fill={`${AGENT_COLOR}33`}
        stroke={AGENT_COLOR}
        strokeWidth={focus ? 2.5 : 1.5}
      />
    );
  }
  if (origin === "pedido") {
    return (
      <>
        <circle r={r} fill={`${color}55`} stroke={color} strokeWidth={focus ? 3 : 2} />
        <circle r={Math.max(1.8, r * 0.38)} fill={color} />
      </>
    );
  }
  return <circle r={r} fill={color} stroke={focus ? "#fff" : "rgba(10,12,20,0.85)"} strokeWidth={focus ? 2.5 : 1.5} />;
};

export const NotesGraphView: React.FC<NotesGraphViewProps> = ({ graph, selectedNotePath, onSelectNote }) => {
  const [scope, setScope] = useState<Scope>(selectedNotePath ? "local" : "global");
  const [depth, setDepth] = useState<1 | 2>(1);
  const [showAgentLinks, setShowAgentLinks] = useState(true);
  const [showAgentZone, setShowAgentZone] = useState(false);
  const [origins, setOrigins] = useState<Record<NoteOrigin, boolean>>({ personal: true, pedido: true, agente: true });
  const [hover, setHover] = useState<string | null>(null);
  const [hoverEdge, setHoverEdge] = useState<NoteGraphEdge | null>(null);
  const [query, setQuery] = useState("");
  const [view, setView] = useState<View>({ k: 1, x: 0, y: 0 });
  const [legendOpen, setLegendOpen] = useState(() => typeof window === "undefined" || window.innerWidth >= 700);
  // Screen pixels per viewBox unit: keeps labels/nodes readable on phones (viewBox 1000 → 390 px).
  const [screenScale, setScreenScale] = useState(1);
  const cacheRef = useRef(new Map<string, Pt>());
  const svgRef = useRef<SVGSVGElement | null>(null);
  const dragRef = useRef<{ x: number; y: number; vx: number; vy: number; moved: boolean } | null>(null);

  const userChoseScope = useRef(false);
  const chooseScope = (s: Scope) => {
    userChoseScope.current = true;
    setScope(s);
  };
  // Opening a note focuses the graph on it unless the user explicitly asked for the whole vault.
  useEffect(() => {
    if (selectedNotePath && !userChoseScope.current) setScope("local");
  }, [selectedNotePath]);
  const effectiveScope: Scope = scope === "local" && selectedNotePath ? "local" : "global";

  const nodeById = useMemo(() => new Map((graph?.nodes || []).map((n) => [n.id, n])), [graph]);

  const { nodes, edges } = useMemo(() => {
    if (!graph) return { nodes: [] as NoteGraphNode[], edges: [] as NoteGraphEdge[] };
    const allowed = (n: NoteGraphNode) => {
      const o = originOf(n.origin, n.id);
      if (n.id === selectedNotePath) return true;
      if (!showAgentZone && o === "agente") return false;
      return origins[o];
    };
    let ns = graph.nodes.filter(allowed);
    const ok = new Set(ns.map((n) => n.id));
    let es = graph.edges.filter(
      (e) => e.kind !== "tag" && ok.has(e.source) && ok.has(e.target) && (showAgentLinks || e.kind !== "agente"),
    );
    if (effectiveScope === "local" && selectedNotePath && ok.has(selectedNotePath)) {
      const keep = new Set([selectedNotePath]);
      let frontier = [selectedNotePath];
      for (let d = 0; d < depth; d++) {
        const next: string[] = [];
        for (const e of es) {
          for (const [a, b] of [
            [e.source, e.target],
            [e.target, e.source],
          ]) {
            if (frontier.includes(a) && !keep.has(b)) {
              keep.add(b);
              next.push(b);
            }
          }
        }
        frontier = next;
      }
      ns = ns.filter((n) => keep.has(n.id));
      es = es.filter((e) => keep.has(e.source) && keep.has(e.target));
    }
    // Recompute degree on the visible graph so sizes match what you see.
    const deg = new Map<string, number>();
    es.forEach((e) => {
      deg.set(e.source, (deg.get(e.source) || 0) + 1);
      deg.set(e.target, (deg.get(e.target) || 0) + 1);
    });
    return { nodes: ns.map((n) => ({ ...n, degree: deg.get(n.id) || 0 })), edges: es };
  }, [graph, selectedNotePath, effectiveScope, depth, showAgentLinks, showAgentZone, origins]);

  const positions = useMemo(() => {
    const pinned = effectiveScope === "local" ? selectedNotePath : null;
    const p = layout(nodes, edges, effectiveScope === "local" ? new Map() : cacheRef.current, pinned);
    if (effectiveScope === "global") p.forEach((v, k) => cacheRef.current.set(k, v));
    return p;
  }, [nodes, edges, effectiveScope, selectedNotePath]);

  useEffect(() => {
    setView(fitView(Array.from(positions.values())));
  }, [positions]);

  const neighbors = useMemo(() => {
    const m = new Map<string, Set<string>>();
    edges.forEach((e) => {
      if (!m.has(e.source)) m.set(e.source, new Set());
      if (!m.has(e.target)) m.set(e.target, new Set());
      m.get(e.source)!.add(e.target);
      m.get(e.target)!.add(e.source);
    });
    return m;
  }, [edges]);

  const hubCut = useMemo(() => {
    const degs = nodes.map((n) => n.degree).sort((a, b) => b - a);
    return degs[Math.min(degs.length - 1, 7)] ?? Infinity;
  }, [nodes]);

  const folderLegend = useMemo(() => {
    const counts = new Map<string, number>();
    nodes.forEach((n) => counts.set(n.folder, (counts.get(n.folder) || 0) + 1));
    return Array.from(counts.entries()).sort((a, b) => b[1] - a[1]);
  }, [nodes]);

  useEffect(() => {
    const svg = svgRef.current;
    if (!svg || typeof ResizeObserver === "undefined") return undefined;
    const ro = new ResizeObserver(() => {
      const r = svg.getBoundingClientRect();
      if (r.width > 0 && r.height > 0) setScreenScale(Math.min(r.width / VIEW_W, r.height / VIEW_H));
    });
    ro.observe(svg);
    return () => ro.disconnect();
  }, [graph]);

  // Wheel zoom around the cursor (non-passive listener so the drawer does not scroll).
  useEffect(() => {
    const svg = svgRef.current;
    if (!svg) return undefined;
    const onWheel = (ev: WheelEvent) => {
      ev.preventDefault();
      const rect = svg.getBoundingClientRect();
      const scale = Math.min(rect.width / VIEW_W, rect.height / VIEW_H);
      const offX = (rect.width - VIEW_W * scale) / 2;
      const offY = (rect.height - VIEW_H * scale) / 2;
      const mx = (ev.clientX - rect.left - offX) / scale;
      const my = (ev.clientY - rect.top - offY) / scale;
      setView((v) => {
        const k = Math.max(0.25, Math.min(4, v.k * Math.exp(-ev.deltaY * 0.0015)));
        return { k, x: mx - ((mx - v.x) / v.k) * k, y: my - ((my - v.y) / v.k) * k };
      });
    };
    svg.addEventListener("wheel", onWheel, { passive: false });
    return () => svg.removeEventListener("wheel", onWheel);
  }, []);

  const zoomBy = (f: number) =>
    setView((v) => {
      const k = Math.max(0.25, Math.min(4, v.k * f));
      const cx = VIEW_W / 2;
      const cy = VIEW_H / 2;
      return { k, x: cx - ((cx - v.x) / v.k) * k, y: cy - ((cy - v.y) / v.k) * k };
    });

  const matches = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q || !graph) return [];
    return graph.nodes
      .filter((n) => n.title.toLowerCase().includes(q) || n.tags.some((t) => t.includes(q)))
      .slice(0, 6);
  }, [graph, query]);

  if (!graph || graph.nodes.length === 0) {
    return (
      <div className="flex-1 flex items-center justify-center p-8 text-center text-sm text-slate-400">
        Aún no hay notas para dibujar el grafo.
      </div>
    );
  }

  const active = hover;
  const ek = Math.max(0.2, view.k * Math.min(1, screenScale * 1.15));
  const activeSet = active ? new Set([active, ...(neighbors.get(active) || [])]) : null;
  const showAllLabels = effectiveScope === "local" ? nodes.length <= 40 : nodes.length <= 30 || view.k >= 1.6;
  const hoveredNode = hover ? nodeById.get(hover) : null;
  const focusNode = selectedNotePath ? nodeById.get(selectedNotePath) : null;
  const agentEdgeCount = edges.filter((e) => e.kind === "agente").length;

  const chip = (on: boolean) =>
    `pressable min-h-[30px] px-2.5 rounded-full text-[11px] border inline-flex items-center gap-1.5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/70 ${
      on ? "bg-white/[0.08] border-white/20 text-slate-100" : "bg-transparent border-white/10 text-slate-500 hover:text-slate-300"
    }`;

  return (
    <div className="relative flex-1 min-h-[420px] flex flex-col">
      {/* Toolbar */}
      <div className="flex flex-wrap items-center gap-2 px-3 py-2 border-b border-white/8">
        <div className="glass-pill rounded-xl p-0.5 flex text-[11px]" role="group" aria-label="Alcance del grafo">
          <button
            type="button"
            aria-pressed={effectiveScope === "local"}
            disabled={!selectedNotePath}
            onClick={() => chooseScope("local")}
            className={`pressable min-h-[30px] px-2.5 rounded-lg inline-flex items-center gap-1.5 disabled:opacity-40 ${
              effectiveScope === "local" ? "bg-amber-500/25 text-white font-medium" : "text-slate-400 hover:text-white"
            }`}
            title="Solo la nota abierta y sus conexiones"
          >
            <Crosshair className="w-3.5 h-3.5" aria-hidden="true" /> Esta nota
          </button>
          <button
            type="button"
            aria-pressed={effectiveScope === "global"}
            onClick={() => chooseScope("global")}
            className={`pressable min-h-[30px] px-2.5 rounded-lg inline-flex items-center gap-1.5 ${
              effectiveScope === "global" ? "bg-amber-500/25 text-white font-medium" : "text-slate-400 hover:text-white"
            }`}
          >
            <Globe2 className="w-3.5 h-3.5" aria-hidden="true" /> Todo el vault
          </button>
        </div>
        {effectiveScope === "local" && (
          <div className="glass-pill rounded-xl p-0.5 flex text-[11px]" role="group" aria-label="Profundidad">
            {([1, 2] as const).map((d) => (
              <button
                key={d}
                type="button"
                aria-pressed={depth === d}
                onClick={() => setDepth(d)}
                className={`pressable min-h-[30px] px-2.5 rounded-lg ${depth === d ? "bg-white/10 text-white" : "text-slate-400 hover:text-white"}`}
                title={d === 1 ? "Conexiones directas" : "Conexiones de las conexiones"}
              >
                {d === 1 ? "Directas" : "+ 2º nivel"}
              </button>
            ))}
          </div>
        )}
        <button type="button" aria-pressed={showAgentLinks} onClick={() => setShowAgentLinks((v) => !v)} className={chip(showAgentLinks)}>
          <svg width="18" height="6" aria-hidden="true">
            <line x1="1" y1="3" x2="17" y2="3" stroke={AGENT_COLOR} strokeWidth="2" strokeDasharray="4 3" />
          </svg>
          Sugeridas por Ian
        </button>
        <button type="button" aria-pressed={showAgentZone} onClick={() => setShowAgentZone((v) => !v)} className={chip(showAgentZone)}>
          <Sparkles className="w-3 h-3 text-violet-300" aria-hidden="true" /> Notas de Ian
        </button>
        {(["personal", "pedido"] as const).map((o) => (
          <button
            key={o}
            type="button"
            aria-pressed={origins[o]}
            onClick={() => setOrigins((prev) => ({ ...prev, [o]: !prev[o] }))}
            className={chip(origins[o])}
          >
            <span className={`w-2 h-2 rounded-full ${ORIGIN_META[o].dot}`} aria-hidden="true" />
            {o === "personal" ? "Tuyas" : "Pedidas"}
          </button>
        ))}
        <div className="relative ml-auto">
          <Search className="w-3.5 h-3.5 text-slate-500 absolute left-2.5 top-1/2 -translate-y-1/2" aria-hidden="true" />
          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && matches[0]) {
                onSelectNote(matches[0].id);
                setScope("local");
                setQuery("");
              }
            }}
            placeholder="Ir a una nota…"
            aria-label="Buscar una nota en el grafo"
            className="w-40 bg-white/[0.03] border border-white/10 rounded-full pl-7 pr-3 py-1.5 text-[11px] text-slate-200 placeholder-slate-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/70"
          />
          {matches.length > 0 && (
            <ul className="absolute right-0 top-full mt-1 z-20 w-64 rounded-xl border border-white/10 bg-slate-950/95 backdrop-blur p-1 shadow-xl">
              {matches.map((m) => (
                <li key={m.id}>
                  <button
                    type="button"
                    onClick={() => {
                      onSelectNote(m.id);
                      setScope("local");
                      setQuery("");
                    }}
                    className="w-full text-left px-2.5 py-1.5 rounded-lg text-xs text-slate-200 hover:bg-white/[0.06] flex items-center gap-2"
                  >
                    <span className="w-2 h-2 rounded-full shrink-0" style={{ background: folderColor(m.folder) }} aria-hidden="true" />
                    <span className="truncate">{m.title}</span>
                    <span className="ml-auto text-[10px] text-slate-500 shrink-0">{folderLabel(m.folder)}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>

      {/* Canvas */}
      <div className="relative flex-1 min-h-0">
        <svg
          ref={svgRef}
          viewBox={`0 0 ${VIEW_W} ${VIEW_H}`}
          className="w-full h-full select-none touch-none cursor-grab active:cursor-grabbing"
          role="img"
          aria-label={`Grafo con ${nodes.length} notas y ${edges.length} conexiones`}
          onPointerDown={(e) => {
            if ((e.target as Element).closest("[data-node]")) return;
            dragRef.current = { x: e.clientX, y: e.clientY, vx: view.x, vy: view.y, moved: false };
            (e.currentTarget as Element).setPointerCapture(e.pointerId);
          }}
          onPointerMove={(e) => {
            const d = dragRef.current;
            if (!d) return;
            const rect = svgRef.current!.getBoundingClientRect();
            const scale = Math.min(rect.width / VIEW_W, rect.height / VIEW_H) || 1;
            const dx = (e.clientX - d.x) / scale;
            const dy = (e.clientY - d.y) / scale;
            if (Math.abs(dx) + Math.abs(dy) > 3) d.moved = true;
            setView((v) => ({ ...v, x: d.vx + dx, y: d.vy + dy }));
          }}
          onPointerUp={() => {
            dragRef.current = null;
          }}
          onDoubleClick={() => setView(fitView(Array.from(positions.values())))}
        >
          <g transform={`translate(${view.x} ${view.y}) scale(${view.k})`}>
            {edges.map((e) => {
              const a = positions.get(e.source);
              const b = positions.get(e.target);
              if (!a || !b) return null;
              const lit = activeSet ? activeSet.has(e.source) && activeSet.has(e.target) && (e.source === active || e.target === active) : false;
              const dim = activeSet && !lit;
              const isAgent = e.kind === "agente";
              return (
                <g key={`${e.source}|${e.target}`}>
                  <line
                    x1={a.x}
                    y1={a.y}
                    x2={b.x}
                    y2={b.y}
                    stroke={isAgent ? AGENT_COLOR : lit ? "#F5C98A" : "rgba(203,213,225,0.55)"}
                    strokeOpacity={dim ? 0.12 : isAgent ? 0.75 : 1}
                    strokeWidth={(lit ? 2.2 : isAgent ? 1.3 : 1.4) / Math.sqrt(view.k)}
                    strokeDasharray={isAgent ? `${5 / view.k} ${4 / view.k}` : undefined}
                  />
                  {isAgent && (
                    <line
                      x1={a.x}
                      y1={a.y}
                      x2={b.x}
                      y2={b.y}
                      stroke="transparent"
                      strokeWidth={10 / view.k}
                      onPointerEnter={() => setHoverEdge(e)}
                      onPointerLeave={() => setHoverEdge(null)}
                    />
                  )}
                </g>
              );
            })}
            {nodes.map((n) => {
              const p = positions.get(n.id);
              if (!p) return null;
              const focus = n.id === selectedNotePath;
              const r = nodeRadius(n, focus);
              const dim = activeSet ? !activeSet.has(n.id) : false;
              const showLabel = focus || showAllLabels || n.id === active || (activeSet?.has(n.id) ?? false) || (n.degree >= hubCut && n.degree > 1);
              const color = folderColor(n.folder);
              return (
                <g
                  key={n.id}
                  data-node
                  transform={`translate(${p.x} ${p.y})`}
                  opacity={dim ? 0.18 : 1}
                  className="cursor-pointer focus:outline-none"
                  tabIndex={0}
                  role="button"
                  aria-label={`${n.title} (${folderLabel(n.folder)}, ${n.degree} conexiones)`}
                  onPointerEnter={() => setHover(n.id)}
                  onPointerLeave={() => setHover((h) => (h === n.id ? null : h))}
                  onFocus={() => setHover(n.id)}
                  onBlur={() => setHover(null)}
                  onClick={() => onSelectNote(n.id)}
                  onKeyDown={(ev) => {
                    if (ev.key === "Enter" || ev.key === " ") {
                      ev.preventDefault();
                      onSelectNote(n.id);
                    }
                  }}
                >
                  {focus && <circle r={r + 7} fill="none" stroke="#F5C98A" strokeOpacity={0.45} strokeWidth={2} />}
                  <g transform={`scale(${(1 / Math.pow(view.k, 0.35)) * (screenScale < 0.7 ? 0.75 / screenScale : 1)})`}>
                    <NodeShape node={n} r={r} color={color} focus={focus} />
                  </g>
                  {showLabel && (
                    <text
                      y={(r / Math.pow(view.k, 0.35)) * (screenScale < 0.7 ? 0.75 / screenScale : 1) + 13 / ek}
                      textAnchor="middle"
                      fontSize={(focus ? 13.5 : 12) / ek}
                      fontWeight={focus ? 600 : 500}
                      fill={focus ? "#FFF7EA" : "#E2E8F0"}
                      stroke="rgba(8,10,18,0.92)"
                      strokeWidth={3.2 / ek}
                      paintOrder="stroke"
                      style={{ pointerEvents: "none" }}
                    >
                      {n.title.length > 34 ? `${n.title.slice(0, 32)}…` : n.title}
                    </text>
                  )}
                </g>
              );
            })}
          </g>
        </svg>

        {effectiveScope === "local" && nodes.length <= 1 && (
          <div className="absolute inset-x-0 top-1/2 translate-y-6 text-center px-6 pointer-events-none">
            <p className="text-sm text-slate-300">Esta nota todavía no tiene conexiones.</p>
            <p className="text-xs text-slate-500 mt-1">En el panel de la derecha verás notas parecidas que puedes enlazar.</p>
          </div>
        )}

        {/* Hover card */}
        {(hoveredNode || hoverEdge) && (
          <div className="absolute top-3 right-3 w-64 rounded-xl border border-white/10 bg-slate-950/90 backdrop-blur px-3 py-2.5 shadow-xl pointer-events-none">
            {hoveredNode ? (
              <>
                <p className="text-xs font-semibold text-white leading-snug">{hoveredNode.title}</p>
                <p className="text-[10.5px] text-slate-400 mt-0.5 flex items-center gap-1.5">
                  <span className="w-2 h-2 rounded-full" style={{ background: folderColor(hoveredNode.folder) }} aria-hidden="true" />
                  {folderLabel(hoveredNode.folder)} · {ORIGIN_META[originOf(hoveredNode.origin, hoveredNode.id)].short} ·{" "}
                  {neighbors.get(hoveredNode.id)?.size || 0} conexiones
                </p>
                {hoveredNode.summary && <p className="text-[11px] text-slate-300 mt-1.5 line-clamp-3">{hoveredNode.summary}</p>}
                <p className="text-[10px] text-amber-300/80 mt-1.5">Clic para abrirla</p>
              </>
            ) : hoverEdge ? (
              <>
                <p className="text-[11px] font-semibold text-violet-200 flex items-center gap-1.5">
                  <Sparkles className="w-3 h-3" aria-hidden="true" /> Relación sugerida por Ian
                </p>
                <p className="text-[11px] text-slate-200 mt-1">
                  {nodeById.get(hoverEdge.source)?.title} ↔ {nodeById.get(hoverEdge.target)?.title}
                </p>
                {hoverEdge.reason && <p className="text-[11px] text-slate-400 mt-1">{hoverEdge.reason}</p>}
                {typeof hoverEdge.score === "number" && (
                  <p className="text-[10px] text-slate-500 mt-1">Similitud {Math.round(hoverEdge.score * 100)}% · revísala desde la nota</p>
                )}
              </>
            ) : null}
          </div>
        )}

        {/* Zoom controls */}
        <div className="absolute bottom-3 right-3 flex flex-col gap-1">
          {[
            { label: "Acercar", icon: Plus, fn: () => zoomBy(1.3) },
            { label: "Alejar", icon: Minus, fn: () => zoomBy(1 / 1.3) },
            { label: "Encajar", icon: Maximize2, fn: () => setView(fitView(Array.from(positions.values()))) },
          ].map(({ label, icon: Icon, fn }) => (
            <button
              key={label}
              type="button"
              onClick={fn}
              aria-label={label}
              title={label}
              className="pressable w-8 h-8 rounded-lg bg-slate-950/80 border border-white/10 text-slate-300 hover:text-white flex items-center justify-center"
            >
              <Icon className="w-3.5 h-3.5" aria-hidden="true" />
            </button>
          ))}
        </div>

        {/* Legend */}
        <div className="absolute bottom-3 left-3 max-w-[260px] rounded-xl border border-white/10 bg-slate-950/85 backdrop-blur text-[10.5px] text-slate-300 shadow-lg">
          <button
            type="button"
            onClick={() => setLegendOpen((v) => !v)}
            aria-expanded={legendOpen}
            className="w-full px-2.5 py-1.5 flex items-center gap-1.5 text-slate-400 hover:text-white"
          >
            <Info className="w-3 h-3" aria-hidden="true" />
            {nodes.length} notas · {edges.length} conexiones
            {agentEdgeCount > 0 && <span className="text-violet-300">({agentEdgeCount} de Ian)</span>}
          </button>
          {legendOpen && (
            <div className="px-2.5 pb-2.5 space-y-2 border-t border-white/8 pt-2">
              <div className="space-y-1">
                <p className="flex items-center gap-2">
                  <svg width="22" height="6" aria-hidden="true">
                    <line x1="1" y1="3" x2="21" y2="3" stroke="rgba(203,213,225,0.8)" strokeWidth="1.6" />
                  </svg>
                  Enlace escrito ([[…]])
                </p>
                <p className="flex items-center gap-2">
                  <svg width="22" height="6" aria-hidden="true">
                    <line x1="1" y1="3" x2="21" y2="3" stroke={AGENT_COLOR} strokeWidth="1.6" strokeDasharray="4 3" />
                  </svg>
                  Sugerido por Ian (revisable)
                </p>
              </div>
              <div className="flex items-center gap-3">
                <span className="flex items-center gap-1">
                  <svg width="12" height="12" aria-hidden="true"><circle cx="6" cy="6" r="5" fill="#CBD5E1" /></svg>Tuya
                </span>
                <span className="flex items-center gap-1">
                  <svg width="12" height="12" aria-hidden="true">
                    <circle cx="6" cy="6" r="4.5" fill="#CBD5E155" stroke="#CBD5E1" strokeWidth="1.5" />
                    <circle cx="6" cy="6" r="1.8" fill="#CBD5E1" />
                  </svg>
                  Pedida
                </span>
                <span className="flex items-center gap-1">
                  <svg width="12" height="12" aria-hidden="true">
                    <rect x="2.5" y="2.5" width="7" height="7" transform="rotate(45 6 6)" fill={`${AGENT_COLOR}33`} stroke={AGENT_COLOR} strokeWidth="1.3" />
                  </svg>
                  De Ian
                </span>
              </div>
              <div className="flex flex-wrap gap-x-2.5 gap-y-1">
                {folderLegend.slice(0, 9).map(([f, c]) => (
                  <span key={f} className="flex items-center gap-1">
                    <span className="w-2 h-2 rounded-full" style={{ background: folderColor(f) }} aria-hidden="true" />
                    {folderLabel(f)} <span className="text-slate-500">{c}</span>
                  </span>
                ))}
              </div>
              <p className="text-slate-500">Tamaño = nº de conexiones · rueda para zoom · arrastra para moverte</p>
            </div>
          )}
        </div>
      </div>
      {focusNode && effectiveScope === "global" && (
        <span className="sr-only">Nota seleccionada: {focusNode.title}</span>
      )}
    </div>
  );
};
