import type { VisualArtifactItem } from "../../types";

/** Recuadro sobre una imagen: [ymin, xmin, ymax, xmax] de 0 a 1000. */
export interface StageBox {
  label: string;
  box: [number, number, number, number];
}

export interface WebMatch {
  title: string;
  url: string;
  site: string;
  thumb: string;
}

export type PhotoFilter = "normal" | "nitidez" | "contraste" | "brillo" | "grises" | "negativo" | "nocturno";
export type ChartKind = "bar" | "line" | "area";

/** Parte visible de una imagen: aumento y centro (0-1). */
export interface PhotoView {
  zoom: number;
  cx: number;
  cy: number;
}

export interface StagePanelData {
  n: number;
  kind: "photo" | "artifact" | "browser" | "camera" | "results";
  title: string;
  url?: string;
  source?: string;
  /** Dirección pública de la foto, si salió de internet. */
  original?: string;
  summary?: string;
  matches?: WebMatch[];
  /** Página con más resultados. */
  more?: string;
  artifact?: VisualArtifactItem;
  sessionId?: string;
  /** Desplazamiento respecto al centro de la pantalla. */
  x: number;
  y: number;
  scale: number;
  z: number;
  closing: boolean;
  looking: boolean;
  answer: string;
  view: PhotoView;
  /** Ancho / alto de la imagen, cuando se conoce. */
  ratio: number;
  turn: number;
  filter: PhotoFilter;
  boxes: StageBox[];
  showBoxes: boolean;
  chart?: ChartKind;
}

export interface StageState {
  panels: StagePanelData[];
  focused: number | null;
  z: number;
}

export interface StageOp {
  op: string;
  n?: number;
  to?: string;
  zoom?: number;
  box?: StageBox["box"];
  degrees?: number;
  filter?: PhotoFilter;
  chart?: ChartKind;
  visible?: boolean;
}

export type StageAction =
  | { type: "add"; panel: Pick<StagePanelData, "n" | "kind" | "title"> & Partial<StagePanelData> }
  | { type: "op"; op: StageOp }
  | { type: "patch"; n: number; patch: Partial<StagePanelData> }
  | { type: "focus"; n: number | null }
  | { type: "raise"; n: number }
  | { type: "remove"; n: number }
  | { type: "reset" };

export const EMPTY_STAGE: StageState = { panels: [], focused: null, z: 1 };
const FULL_VIEW: PhotoView = { zoom: 1, cx: 0.5, cy: 0.5 };

export const isNarrow = () => window.innerWidth < 760;

/** Sitios alrededor de Ian; a partir del quinto, los paneles se apilan un poco desplazados. */
function slot(index: number, kind: StagePanelData["kind"]): { x: number; y: number } {
  const narrow = isNarrow();
  const col = index % 2 ? 1 : -1;
  const row = Math.floor((index % 4) / 2);
  const pile = Math.floor(index / 4) * 26;
  return {
    x: col * window.innerWidth * (narrow ? (kind === "photo" ? 0.24 : 0.16) : 0.32) + pile * -col,
    y: window.innerHeight * (narrow ? [-0.12, 0.14][row] : [-0.2, 0.2][row]) + pile,
  };
}

function freeSlot(panels: StagePanelData[], kind: StagePanelData["kind"]): { x: number; y: number } {
  for (let i = 0; i < 4; i++) {
    const place = slot(i, kind);
    if (!panels.some((p) => !p.closing && Math.hypot(p.x - place.x, p.y - place.y) < 110)) return place;
  }
  return slot(panels.length, kind);
}

/** El centro no puede dejar ver más allá del borde de la imagen. */
export function clampView({ zoom, cx, cy }: PhotoView): PhotoView {
  const z = Math.max(1, Math.min(8, zoom));
  const half = 0.5 / z;
  const inside = (v: number) => Math.max(half, Math.min(1 - half, v));
  return { zoom: z, cx: inside(cx), cy: inside(cy) };
}

/** Al girar un cuarto de vuelta, la imagen encoge para seguir cabiendo en su marco. */
export const turnFit = (turn: number, ratio: number) => (turn % 180 ? Math.min(ratio, 1 / ratio) : 1);

function viewOfBox([y0, x0, y1, x1]: StageBox["box"], { turn, ratio }: StagePanelData): PhotoView {
  const fit = turnFit(turn, ratio);
  const angle = (turn * Math.PI) / 180;
  const [cos, sin] = [Math.round(Math.cos(angle)), Math.round(Math.sin(angle))];
  const dx = ((x0 + x1) / 2000 - 0.5) * ratio;
  const dy = (y0 + y1) / 2000 - 0.5;
  const w = ((x1 - x0) / 1000) * ratio;
  const h = (y1 - y0) / 1000;
  const [boxW, boxH] = turn % 180 ? [h, w] : [w, h];
  return clampView({
    zoom: Math.min(7, 0.62 / Math.max((boxW * fit) / ratio, boxH * fit, 0.02)),
    cx: 0.5 + ((dx * cos - dy * sin) * fit) / ratio,
    cy: 0.5 + (dx * sin + dy * cos) * fit,
  });
}

function applyOp(state: StageState, op: StageOp): StageState {
  if (op.op === "cerrar_todo") {
    return { ...state, focused: null, panels: state.panels.map((p) => ({ ...p, closing: true })) };
  }
  if (op.op === "ordenar") {
    const order = state.panels.filter((p) => !p.closing).map((p) => p.n);
    return {
      ...state, focused: null,
      panels: state.panels.map((p) => (p.closing ? p : { ...p, ...slot(order.indexOf(p.n), p.kind), scale: 1 })),
    };
  }
  const n = op.n;
  if (n === undefined || !state.panels.some((p) => p.n === n)) return state;
  const change = (patch: (p: StagePanelData) => Partial<StagePanelData>, rest: Partial<StageState> = {}): StageState => ({
    ...state, ...rest, panels: state.panels.map((p) => (p.n === n ? { ...p, ...patch(p) } : p)),
  });
  const front = { z: state.z + 1 };
  const unfocused = state.focused === n ? null : state.focused;
  switch (op.op) {
    case "ampliar":
      return change(() => front, { ...front, focused: n });
    case "reducir":
      return change(() => ({ scale: 1, view: FULL_VIEW }), { focused: unfocused });
    case "mover": {
      const [w, h] = [window.innerWidth * (isNarrow() ? 0.24 : 0.32), window.innerHeight * 0.2];
      const to = { izquierda: { x: -w }, derecha: { x: w }, arriba: { y: -h }, abajo: { y: h }, centro: { x: 0, y: 0 } }[op.to ?? ""];
      return change(() => ({ ...front, ...to }), { ...front, focused: unfocused });
    }
    case "zoom":
      return change(
        (p) => ({ ...front, view: op.box ? viewOfBox(op.box, p) : clampView({ ...p.view, zoom: op.zoom ?? 2.5 }) }),
        { ...front, focused: n },
      );
    case "restablecer":
      return change(() => ({ view: FULL_VIEW, turn: 0, filter: "normal", scale: 1, chart: undefined }));
    case "girar":
      return change((p) => ({ turn: (p.turn + (op.degrees ?? 90) + 720) % 360, view: FULL_VIEW }));
    case "filtro":
      return change(() => ({ filter: op.filter ?? "normal" }));
    case "tipo_grafica":
      return change(() => ({ chart: op.chart }));
    case "recuadros":
      return change(() => ({ showBoxes: op.visible !== false }));
    case "cerrar":
      return change(() => ({ closing: true }), { focused: unfocused });
    default:
      return state;
  }
}

export function stageReducer(state: StageState, action: StageAction): StageState {
  switch (action.type) {
    case "add": {
      if (state.panels.some((p) => p.n === action.panel.n)) return state;
      const z = state.z + 1;
      const panel: StagePanelData = {
        scale: 1, closing: false, looking: false, answer: "", view: FULL_VIEW, ratio: 4 / 3,
        turn: 0, filter: "normal", boxes: [], showBoxes: true, ...freeSlot(state.panels, action.panel.kind), z, ...action.panel,
      };
      return { ...state, z, panels: [...state.panels, panel] };
    }
    case "op":
      return applyOp(state, action.op);
    case "patch":
      return { ...state, panels: state.panels.map((p) => (p.n === action.n ? { ...p, ...action.patch } : p)) };
    case "focus":
      if (action.n === null) return { ...state, focused: null };
      return applyOp(state, { op: "ampliar", n: action.n });
    case "raise":
      if (state.panels.some((p) => p.n === action.n && p.z === state.z)) return state;
      return { ...state, z: state.z + 1, panels: state.panels.map((p) => (p.n === action.n ? { ...p, z: state.z + 1 } : p)) };
    case "remove":
      return {
        ...state, panels: state.panels.filter((p) => p.n !== action.n),
        focused: state.focused === action.n ? null : state.focused,
      };
    case "reset":
      return EMPTY_STAGE;
  }
}

/** Misma gráfica, otro dibujo: solo toca las series de barras y líneas. */
export function withChartKind(payload: Record<string, unknown>, kind: ChartKind | undefined): Record<string, unknown> {
  if (!kind) return payload;
  const nested = payload.option as Record<string, unknown> | undefined;
  const option = nested ?? payload;
  if (!Array.isArray(option.series)) return payload;
  const series = (option.series as Record<string, unknown>[]).map((s) => {
    if (s.type !== "bar" && s.type !== "line") return s;
    const { areaStyle: _area, ...rest } = s;
    return { ...rest, type: kind === "bar" ? "bar" : "line", ...(kind === "area" ? { areaStyle: { opacity: 0.18 } } : {}) };
  });
  return nested ? { ...payload, option: { ...option, series } } : { ...option, series };
}
