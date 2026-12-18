import React, { useEffect, useMemo, useRef, useState } from "react";
import { forceCenter, forceCollide, forceLink, forceManyBody, forceSimulation, forceX, forceY, type Simulation, type SimulationLinkDatum, type SimulationNodeDatum } from "d3-force";
import type { NoteGraphEdge, NoteGraphNode } from "../../types";
import { folderColorResolver, isAgentPath } from "../../utils/notes";

interface GNode extends SimulationNodeDatum {
  id: string;
  title: string;
  folder: string;
  degree: number;
  agent: boolean;
  r: number;
}
interface GLink extends SimulationLinkDatum<GNode> {
  kind: NoteGraphEdge["kind"];
}

export interface NotesGraphProps {
  nodes: NoteGraphNode[];
  edges: NoteGraphEdge[];
  /** Note in the centre (local graph) / highlighted (global map). */
  focus?: string | null;
  /** Local graph: only notes within `depth` links of `focus`. Omit for the whole map. */
  depth?: number;
  showIan?: boolean;
  showSuggested?: boolean;
  /** Notes matching a search: the rest fades. */
  highlight?: Set<string> | null;
  onOpen: (path: string) => void;
  className?: string;
  /** Compact = side panel (no labels until hover, less force). */
  compact?: boolean;
}

function cssVar(name: string, fallback: string): string {
  const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return v || fallback;
}

export const NotesGraph: React.FC<NotesGraphProps> = ({
  nodes,
  edges,
  focus,
  depth,
  showIan = true,
  showSuggested = true,
  highlight,
  onOpen,
  className,
  compact,
}) => {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const wrapRef = useRef<HTMLDivElement>(null);
  const simRef = useRef<Simulation<GNode, GLink> | null>(null);
  const view = useRef({ x: 0, y: 0, k: 1 });
  const userMoved = useRef(false);
  const hoverRef = useRef<string | null>(null);
  const [hover, setHover] = useState<string | null>(null);
  const drawRef = useRef<() => void>(() => {});
  const reduceMotion = useMemo(() => window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false, []);

  // Sub-graph to show.
  const data = useMemo(() => {
    const keep = new Set<string>();
    const visible = nodes.filter((n) => showIan || !isAgentPath(n.id) || n.id === focus);
    const ids = new Set(visible.map((n) => n.id));
    const es = edges.filter((e) => ids.has(e.source) && ids.has(e.target) && (showSuggested || e.kind !== "agente"));
    if (focus && depth !== undefined) {
      const adj = new Map<string, string[]>();
      for (const e of es) {
        adj.set(e.source, [...(adj.get(e.source) || []), e.target]);
        adj.set(e.target, [...(adj.get(e.target) || []), e.source]);
      }
      let frontier = [focus];
      keep.add(focus);
      for (let d = 0; d < depth; d++) {
        const next: string[] = [];
        for (const id of frontier) for (const nb of adj.get(id) || []) if (!keep.has(nb)) { keep.add(nb); next.push(nb); }
        frontier = next;
      }
    } else {
      for (const n of visible) keep.add(n.id);
    }
    const gnodes: GNode[] = visible
      .filter((n) => keep.has(n.id))
      .map((n) => ({
        id: n.id,
        title: n.title,
        folder: n.folder,
        degree: n.degree,
        agent: isAgentPath(n.id) || n.origin === "agente",
        r: 3.5 + Math.sqrt(Math.max(0, n.degree)) * (compact ? 1.6 : 2.2),
      }));
    const glinks: GLink[] = es.filter((e) => keep.has(e.source) && keep.has(e.target)).map((e) => ({ source: e.source, target: e.target, kind: e.kind }));
    return { gnodes, glinks };
  }, [nodes, edges, focus, depth, showIan, showSuggested, compact]);

  const neighbours = useMemo(() => {
    const m = new Map<string, Set<string>>();
    for (const l of data.glinks) {
      const s = typeof l.source === "object" ? (l.source as GNode).id : String(l.source);
      const t = typeof l.target === "object" ? (l.target as GNode).id : String(l.target);
      if (!m.has(s)) m.set(s, new Set());
      if (!m.has(t)) m.set(t, new Set());
      m.get(s)!.add(t);
      m.get(t)!.add(s);
    }
    return m;
  }, [data]);

  useEffect(() => {
    const canvas = canvasRef.current;
    const wrap = wrapRef.current;
    if (!canvas || !wrap) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const prev = new Map((simRef.current?.nodes() || []).map((n) => [n.id, n]));
    for (const n of data.gnodes) {
      const p = prev.get(n.id);
      if (p) { n.x = p.x; n.y = p.y; }
    }
    const sim = forceSimulation<GNode, GLink>(data.gnodes)
      .force("link", forceLink<GNode, GLink>(data.glinks).id((d) => d.id).distance((l) => (l.kind === "agente" ? 70 : 52)).strength(0.35))
      .force("charge", forceManyBody<GNode>().strength(compact ? -90 : -150).distanceMax(420))
      .force("collide", forceCollide<GNode>().radius((d) => d.r + 6))
      .force("x", forceX<GNode>(0).strength(0.045))
      .force("y", forceY<GNode>(0).strength(0.045))
      .force("center", forceCenter(0, 0))
      .alphaDecay(0.028)
      .velocityDecay(0.32);
    if (focus) {
      const f = data.gnodes.find((n) => n.id === focus);
      if (f && depth !== undefined) { f.fx = 0; f.fy = 0; }
    }
    sim.stop();
    for (let i = 0; i < (prev.size ? 20 : 90); i++) sim.tick();
    simRef.current = sim;

    let w = 0;
    let h = 0;
    const resize = () => {
      const rect = wrap.getBoundingClientRect();
      w = rect.width;
      h = rect.height;
      const dpr = window.devicePixelRatio || 1;
      canvas.width = Math.max(1, Math.round(w * dpr));
      canvas.height = Math.max(1, Math.round(h * dpr));
      canvas.style.width = `${w}px`;
      canvas.style.height = `${h}px`;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      draw();
    };

    const draw = () => {
      const { x: vx, y: vy, k } = view.current;
      ctx.save();
      ctx.clearRect(0, 0, w, h);
      ctx.translate(w / 2 + vx, h / 2 + vy);
      ctx.scale(k, k);
      const fg = cssVar("--text-primary", "#f6f1e7");
      const fg2 = cssVar("--text-secondary", "#b9b0a2");
      const line = cssVar("--border-strong", "rgba(246,241,231,.18)");
      const accent = cssVar("--accent-amber", "#e89b48");
      const ring = cssVar("--artifact-canvas", "#14121a");
      const colorOf = folderColorResolver();
      const agentCol = colorOf("_ian");
      const fontUi = cssVar("--font-ui", '"Plus Jakarta Sans", system-ui, sans-serif');
      const hv = hoverRef.current;
      const near = hv ? neighbours.get(hv) || new Set<string>() : null;
      const lit = (id: string) => (!hv || id === hv || near!.has(id)) && (!highlight || highlight.has(id) || id === focus);

      for (const l of data.glinks) {
        const s = l.source as GNode;
        const t = l.target as GNode;
        if (s.x == null || t.x == null) continue;
        const on = hv ? s.id === hv || t.id === hv : true;
        const faded = (highlight && !(highlight.has(s.id) && highlight.has(t.id))) || !on;
        ctx.globalAlpha = faded ? 0.08 : hv ? 0.9 : 0.45;
        ctx.strokeStyle = hv && on ? accent : l.kind === "agente" ? agentCol : line;
        ctx.lineWidth = (hv && on ? 1.6 : 1) / Math.sqrt(k);
        ctx.setLineDash(l.kind === "agente" ? [4 / k, 4 / k] : []);
        ctx.beginPath();
        // Gentle curve: control point offset perpendicular to the segment.
        const mx = (s.x + t.x!) / 2;
        const my = (s.y! + t.y!) / 2;
        const dx = t.x! - s.x;
        const dy = t.y! - s.y!;
        ctx.moveTo(s.x, s.y!);
        ctx.quadraticCurveTo(mx - dy * 0.08, my + dx * 0.08, t.x!, t.y!);
        ctx.stroke();
      }
      ctx.setLineDash([]);

      for (const n of data.gnodes) {
        if (n.x == null) continue;
        const on = lit(n.id);
        ctx.globalAlpha = on ? 1 : 0.14;
        const color = n.agent ? agentCol : colorOf(n.folder);
        ctx.beginPath();
        ctx.arc(n.x, n.y!, n.r, 0, Math.PI * 2);
        ctx.fillStyle = color;
        ctx.fill();
        // Aro de papel (separa los nodos entre sí) y, en las notas de Ian, un aro discontinuo.
        ctx.lineWidth = 1.5 / k;
        ctx.strokeStyle = ring;
        ctx.stroke();
        if (n.agent) {
          ctx.save();
          ctx.setLineDash([2.5 / k, 2.5 / k]);
          ctx.lineWidth = 1.2 / k;
          ctx.strokeStyle = color;
          ctx.beginPath();
          ctx.arc(n.x, n.y!, n.r + 3.2 / k, 0, Math.PI * 2);
          ctx.stroke();
          ctx.restore();
        }
        if (n.id === focus || n.id === hv) {
          ctx.lineWidth = 2 / k;
          ctx.strokeStyle = fg;
          ctx.beginPath();
          ctx.arc(n.x, n.y!, n.r + 3 / k, 0, Math.PI * 2);
          ctx.stroke();
        }
      }

      // Labels: zoomed in, hovered neighbourhood, focus, or the big hubs.
      ctx.textAlign = "center";
      ctx.textBaseline = "top";
      for (const n of data.gnodes) {
        if (n.x == null) continue;
        const isHot = n.id === hv || n.id === focus || (near && near.has(n.id));
        const show = isHot || k > (compact ? 1.6 : 1.15) || (!compact && n.degree >= 4 && !hv);
        if (!show || (!lit(n.id) && !isHot)) continue;
        const size = (isHot ? 12.5 : 11) / Math.max(0.85, Math.min(k, 1.6));
        ctx.font = `${isHot ? 600 : 500} ${size}px ${fontUi}`;
        ctx.globalAlpha = isHot || !hv ? 1 : 0.4;
        ctx.fillStyle = isHot ? fg : fg2;
        const label = n.title.length > 28 ? `${n.title.slice(0, 27)}…` : n.title;
        ctx.fillText(label, n.x, n.y! + n.r + 4 / k);
      }
      ctx.restore();
      ctx.globalAlpha = 1;
    };
    drawRef.current = draw;

    sim.on("tick", draw);
    sim.on("end", () => { fit(); draw(); });
    if (!reduceMotion) sim.alpha(prev.size ? 0.25 : 0.6).restart();

    // Fit the whole graph into view the first time (or when the data set changes
    // and the user has not panned/zoomed yet).
    const fit = () => {
      if (userMoved.current || !w || !h) return;
      let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
      for (const n of data.gnodes) {
        if (n.x == null) continue;
        minX = Math.min(minX, n.x - n.r); maxX = Math.max(maxX, n.x + n.r);
        minY = Math.min(minY, n.y! - n.r); maxY = Math.max(maxY, n.y! + n.r + 16);
      }
      if (!isFinite(minX)) return;
      const pad = compact ? 24 : 72;
      const k = Math.max(0.35, Math.min(compact ? 1.4 : 1.6, (w - pad * 2) / Math.max(1, maxX - minX), (h - pad * 2) / Math.max(1, maxY - minY)));
      view.current = { k, x: -((minX + maxX) / 2) * k, y: -((minY + maxY) / 2) * k };
    };
    const ro = new ResizeObserver(() => { resize(); fit(); draw(); });
    ro.observe(wrap);
    resize();
    fit();
    draw();

    // ------------------------------------------------------------- interaction
    const toWorld = (cx: number, cy: number) => {
      const rect = canvas.getBoundingClientRect();
      const { x: vx, y: vy, k } = view.current;
      return { x: (cx - rect.left - w / 2 - vx) / k, y: (cy - rect.top - h / 2 - vy) / k };
    };
    const pick = (cx: number, cy: number) => {
      const p = toWorld(cx, cy);
      let best: GNode | null = null;
      let bd = Infinity;
      for (const n of data.gnodes) {
        const d = Math.hypot((n.x ?? 0) - p.x, (n.y ?? 0) - p.y);
        if (d < n.r + 8 / view.current.k && d < bd) { best = n; bd = d; }
      }
      return best;
    };
    let drag: { node: GNode | null; sx: number; sy: number; vx: number; vy: number; moved: boolean } | null = null;
    const onDown = (e: PointerEvent) => {
      canvas.setPointerCapture(e.pointerId);
      const node = pick(e.clientX, e.clientY);
      drag = { node, sx: e.clientX, sy: e.clientY, vx: view.current.x, vy: view.current.y, moved: false };
      if (node) { node.fx = node.x; node.fy = node.y; }
    };
    const onMove = (e: PointerEvent) => {
      if (!drag) {
        const n = pick(e.clientX, e.clientY);
        const id = n ? n.id : null;
        if (id !== hoverRef.current) {
          hoverRef.current = id;
          setHover(id);
          canvas.style.cursor = id ? "pointer" : "grab";
          draw();
        }
        return;
      }
      const dx = e.clientX - drag.sx;
      const dy = e.clientY - drag.sy;
      if (Math.hypot(dx, dy) > 3) drag.moved = true;
      if (drag.node) {
        const p = toWorld(e.clientX, e.clientY);
        drag.node.fx = p.x;
        drag.node.fy = p.y;
        if (!reduceMotion) sim.alphaTarget(0.18).restart();
        else draw();
      } else {
        userMoved.current = true;
        view.current.x = drag.vx + dx;
        view.current.y = drag.vy + dy;
        canvas.style.cursor = "grabbing";
        draw();
      }
    };
    const onUp = () => {
      if (!drag) return;
      const { node, moved } = drag;
      if (node) {
        if (!(focus === node.id && depth !== undefined)) { node.fx = null; node.fy = null; }
        sim.alphaTarget(0);
        if (!moved) onOpen(node.id);
      }
      drag = null;
      canvas.style.cursor = hoverRef.current ? "pointer" : "grab";
    };
    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      userMoved.current = true;
      const rect = canvas.getBoundingClientRect();
      const cx = e.clientX - rect.left - w / 2;
      const cy = e.clientY - rect.top - h / 2;
      const v = view.current;
      const nk = Math.min(4, Math.max(0.3, v.k * Math.exp(-e.deltaY * 0.0015)));
      v.x = cx - ((cx - v.x) * nk) / v.k;
      v.y = cy - ((cy - v.y) * nk) / v.k;
      v.k = nk;
      draw();
    };
    const onLeave = () => {
      if (hoverRef.current) { hoverRef.current = null; setHover(null); draw(); }
    };
    canvas.addEventListener("pointerdown", onDown);
    canvas.addEventListener("pointermove", onMove);
    canvas.addEventListener("pointerup", onUp);
    canvas.addEventListener("pointercancel", onUp);
    canvas.addEventListener("pointerleave", onLeave);
    canvas.addEventListener("wheel", onWheel, { passive: false });
    const themeObs = new MutationObserver(() => draw());
    themeObs.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme", "data-design"] });

    return () => {
      sim.stop();
      ro.disconnect();
      themeObs.disconnect();
      canvas.removeEventListener("pointerdown", onDown);
      canvas.removeEventListener("pointermove", onMove);
      canvas.removeEventListener("pointerup", onUp);
      canvas.removeEventListener("pointercancel", onUp);
      canvas.removeEventListener("pointerleave", onLeave);
      canvas.removeEventListener("wheel", onWheel);
    };
  }, [data, neighbours, focus, depth, onOpen, compact, reduceMotion, highlight]);

  const hovered = hover ? data.gnodes.find((n) => n.id === hover) : null;
  return (
    <div ref={wrapRef} className={`notes-graph ${/\b(absolute|fixed)\b/.test(className || "") ? "" : "relative"} overflow-hidden ${className || ""}`}>
      <canvas ref={canvasRef} className="block touch-none" style={{ cursor: "grab" }} aria-label="Grafo de notas: pulsa una nota para abrirla" role="img" />
      {data.gnodes.length <= 1 && (
        <p className="absolute inset-0 flex items-center justify-center text-center px-6 text-xs text-fg-3 pointer-events-none">
          {focus ? "Esta nota todavía no enlaza con ninguna otra." : "No hay notas que mostrar."}
        </p>
      )}
      {hovered && !compact && (
        <div className="notes-graph-card pointer-events-none absolute left-3 bottom-3 max-w-[60%] rounded-xl border border-line bg-popover px-3 py-2 text-xs text-fg-2 shadow-lg">
          <p className="font-medium text-fg truncate">{hovered.title}</p>
          <p className="truncate">{hovered.degree} {hovered.degree === 1 ? "conexión" : "conexiones"} · pulsa para abrir</p>
        </div>
      )}
    </div>
  );
};

export default NotesGraph;
