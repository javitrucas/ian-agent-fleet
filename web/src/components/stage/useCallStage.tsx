import { useCallback, useEffect, useMemo, useReducer, useRef, useState, type ReactNode } from "react";
import { Camera, Check, ExternalLink, Loader2, RotateCw, ScanSearch, Search, SwitchCamera, X, ZoomIn, ZoomOut } from "lucide-react";
import { humanToolLabel } from "../../utils/toolLabels";
import { startHandControl, type HandsSeen } from "./handControl";
import { detectObjects } from "./objectDetector";
import { ArtifactContent, BrowserContent, CameraContent, PhotoContent, ResultsContent } from "./StageContents";
import { StagePanel } from "./StagePanel";
import { clampView, EMPTY_STAGE, stageReducer, type StageAction, type StageOp, type StagePanelData } from "./stageModel";
import "./callStage.css";

type CameraState = "off" | "ask" | "starting" | "on";
type GestureState = "off" | "loading" | "on" | "error";
interface Step { id: string; tool: string; status: "active" | "done" | "error" }
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type StageMessage = Record<string, any>;

const CAPTURE_SIDE = 1280;
const GESTURE_HINTS = {
  loading: "Preparando el control con gestos…",
  error: "Este navegador no puede seguir las manos. La pantalla táctil y la voz funcionan igual.",
};

/** Lo que ha hecho el usuario, para el registro; `null` si no dice nada. */
function describeAction(action: StageAction): { accion: string; panel?: number | null } | null {
  if (action.type === "focus") return { accion: action.n === null ? "reducir" : "ampliar", panel: action.n };
  if (action.type === "op") return { accion: action.op.op, panel: action.op.n };
  if (action.type !== "patch") return null;
  const { patch, n: panel } = action;
  return patch.view ? { accion: "zoom_o_recorrer", panel } : patch.x !== undefined || patch.scale !== undefined ? { accion: "mover_o_escalar", panel, ...patch }
    : patch.showBoxes !== undefined ? { accion: "recuadros", panel } : null;
}

/** Lo que toca hacer ahora mismo, según lo que ve la cámara. */
const HAND_HINTS: Record<HandsSeen, string> = {
  none: "No veo tu mano. Levántala abierta delante de la cámara.",
  open: "Te veo la mano. Llévala hasta un panel y ciérrala para agarrarlo.",
  missed: "Ahí no hay nada que agarrar. Abre la mano, ponla sobre un panel y ciérrala.",
  holding: "Agarrado. Mueve el puño para arrastrar; abre la mano para soltar. Si abres enseguida, se amplía.",
};
/** Agarres hasta dar por aprendido el gesto y dejar de guiar. */
const LEARNT = 4;

function toBlob(source: CanvasImageSource, sx: number, sy: number, sw: number, sh: number, type = "image/jpeg"): Promise<Blob> {
  const fit = Math.min(1, CAPTURE_SIDE / Math.max(sw, sh));
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(sw * fit));
  canvas.height = Math.max(1, Math.round(sh * fit));
  canvas.getContext("2d")?.drawImage(source, sx, sy, sw, sh, 0, 0, canvas.width, canvas.height);
  return new Promise((resolve, reject) => canvas.toBlob((b) => (b ? resolve(b) : reject(new Error("captura vacía"))), type, 0.88));
}

/** Lo que se ve de una foto: con zoom, solo el recorte. */
function visiblePart(img: HTMLImageElement, panel: StagePanelData, whole = false) {
  const { zoom, cx, cy } = panel.view;
  const crop = zoom > 1.05 && !panel.turn && !whole;
  const [x0, y0, size] = crop ? [cx - 0.5 / zoom, cy - 0.5 / zoom, 1 / zoom] : [0, 0, 1];
  const [w, h] = [img.naturalWidth, img.naturalHeight];
  return {
    region: crop ? [y0, x0, y0 + size, x0 + size].map((v) => Math.round(v * 1000)).join(",") : "",
    blob: (type?: string) => toBlob(img, x0 * w, y0 * h, size * w, size * h, type),
  };
}

/**
 * Búsqueda inversa de Google desde el navegador del usuario; desde el servidor siempre pide un captcha.
 * Devuelve lo que queda por hacer, si queda algo.
 */
async function searchOnGoogle(img: HTMLImageElement, panel: StagePanelData): Promise<string> {
  const part = visiblePart(img, panel);
  if (!part.region && /^https?:\/\//.test(panel.original ?? "")) {
    window.open(`https://lens.google.com/uploadbyurl?hl=es&url=${encodeURIComponent(panel.original!)}`, "_blank", "noopener");
    return "";
  }
  if (matchMedia("(pointer: coarse)").matches && navigator.canShare) {
    const files = [new File([await part.blob()], "imagen.jpg", { type: "image/jpeg" })];
    if (navigator.canShare({ files })) {
      try {
        await navigator.share({ files });
        return "";
      } catch (error) {
        if (error instanceof DOMException && error.name === "AbortError") return "";
      }
    }
  }
  // La promesa va dentro: Safari exige llamar a write() en el mismo toque.
  await navigator.clipboard.write([new ClipboardItem({ "image/png": part.blob("image/png") })]);
  const tab = window.open("https://www.google.com/imghp?hl=es", "_blank");
  if (tab) tab.opener = null;
  return "Imagen copiada. En Google Imágenes, pulsa el icono de la cámara y pégala.";
}

/** Pantalla flotante de la llamada. `send` habla con el servidor por el mismo WebSocket que la voz. */
export function useCallStage(send: (message: object) => void): {
  layer: ReactNode;
  activity: ReactNode;
  busy: boolean;
  onMessage: (message: StageMessage) => void;
  stopCamera: () => void;
  gesturesOn: boolean;
  toggleGestures: () => void;
  reset: () => void;
} {
  const [state, dispatch] = useReducer(stageReducer, EMPTY_STAGE);
  const [camera, setCamera] = useState<CameraState>("off");
  const [stream, setStream] = useState<MediaStream | null>(null);
  const [facing, setFacing] = useState<"user" | "environment">("environment");
  const [mirrored, setMirrored] = useState(false);
  const [detect, setDetect] = useState(true);
  const [gestures, setGestures] = useState<GestureState>("off");
  const [seen, setSeen] = useState<HandsSeen>("none");
  const [grabs, setGrabs] = useState(0);
  const [errorShown, setErrorShown] = useState(false);
  const [askedFor, setAskedFor] = useState<"camera" | "gestures">("camera");
  const [flash, setFlash] = useState(0);
  const [steps, setSteps] = useState<Step[]>([]);
  const panels = useRef(state.panels);
  panels.current = state.panels;
  const images = useRef(new Map<number, HTMLImageElement>());
  const video = useRef<HTMLVideoElement | null>(null);
  const tracks = useRef<MediaStream | null>(null);
  const cameraRun = useRef(0);
  const via = useRef("ratón");
  const layerEl = useRef<HTMLDivElement | null>(null);
  const handsEl = useRef<HTMLDivElement | null>(null);
  const mirroredRef = useRef(mirrored);
  mirroredRef.current = mirrored;
  const sendRef = useRef(send);
  sendRef.current = send;

  const log = useCallback((name: string, data?: unknown, error = false) => {
    sendRef.current({ type: "log", name, data, error });
  }, []);
  // Todo lo que hace el usuario pasa por aquí; lo que pide Ian usa `dispatch` y ya lo registra el servidor.
  const userDispatch = useMemo(() => {
    let timer: ReturnType<typeof setTimeout> | undefined;
    return (action: StageAction) => {
      dispatch(action);
      const done = describeAction(action);
      if (!done) return;
      clearTimeout(timer);
      const entry = { ...done, con: via.current };
      // Un arrastre o un zoom son muchos cambios seguidos: cuenta el último.
      if (action.type === "patch") timer = setTimeout(() => log("usuario", entry), 500);
      else log("usuario", entry);
    };
  }, [log]);
  useEffect(() => {
    const el = layerEl.current;
    if (!el) return;
    const mark = (event: Event) => {
      via.current = !event.isTrusted ? "mano" : event instanceof PointerEvent && event.pointerType ? event.pointerType : event.type === "wheel" ? "rueda" : via.current;
    };
    const kinds = ["pointerdown", "click", "wheel"];
    for (const kind of kinds) el.addEventListener(kind, mark, { capture: true, passive: true });
    return () => { for (const kind of kinds) el.removeEventListener(kind, mark, { capture: true }); };
  }, []);

  const stopCamera = useCallback(() => {
    cameraRun.current += 1;
    tracks.current?.getTracks().forEach((track) => { track.onended = null; track.stop(); });
    tracks.current = null;
    setStream(null);
    setCamera("off");
    setFacing("environment");
    setGestures((now) => (now === "error" ? now : "off"));
    const open = panels.current.find((p) => p.kind === "camera" && !p.closing);
    if (open) dispatch({ type: "op", op: { op: "cerrar", n: open.n } });
  }, []);

  const startCamera = useCallback(async (side: "user" | "environment", byButton = false) => {
    const run = ++cameraRun.current;
    setCamera((now) => (now === "on" ? now : "starting"));
    sendRef.current({ type: "camera", state: "allowed" });
    try {
      if (!navigator.mediaDevices?.getUserMedia) throw new DOMException("", "NotSupportedError");
      // Muchos móviles no dejan abrir la segunda cámara hasta soltar la primera.
      tracks.current?.getTracks().forEach((track) => { track.onended = null; track.stop(); });
      const media = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: { ideal: side }, width: { ideal: 1280 }, height: { ideal: 720 } },
      });
      if (run !== cameraRun.current) {
        media.getTracks().forEach((track) => track.stop());
        return;
      }
      const [track] = media.getVideoTracks();
      track.onended = () => { stopCamera(); sendRef.current({ type: "camera", state: "off" }); };
      tracks.current = media;
      setFacing(side);
      // En un portátil la cámara no declara orientación, pero siempre mira al usuario.
      const facesUser = (track.getSettings().facingMode ?? "user") === "user";
      setMirrored(facesUser);
      // Quien abre la cámara que le mira espera poder usar las manos sin buscar otro botón.
      if (facesUser) setGestures((now) => (now === "on" ? now : "loading"));
      setStream(media);
      setCamera("on");
      sendRef.current({ type: "camera", state: byButton ? "user_on" : "on" });
    } catch (error) {
      if (run !== cameraRun.current) return;
      const name = error instanceof DOMException ? error.name : "";
      stopCamera();
      sendRef.current({
        type: "camera", state: "error",
        message: name === "NotAllowedError" ? "El navegador tiene la cámara bloqueada para esta web."
          : name === "NotFoundError" ? "Este dispositivo no tiene cámara."
          : name === "NotSupportedError" ? "La cámara necesita abrir Ian en localhost o mediante HTTPS."
          : "No se ha podido abrir la cámara; puede que la use otra aplicación.",
      });
    }
  }, [stopCamera]);

  const enableGestures = useCallback(() => {
    setGestures((now) => (now === "on" ? now : "loading"));
    // Si está la cámara trasera, se pasa a la que mira al usuario.
    if (tracks.current?.getVideoTracks()[0]?.getSettings().facingMode === "environment") void startCamera("user");
  }, [startCamera]);

  const toggleGestures = () => {
    if (gestures === "loading" || gestures === "on") {
      setGestures("off");
      return;
    }
    if (camera !== "on") void startCamera("user", true);
    enableGestures();
  };

  // La cámara puede seguir abriéndose cuando se activan: el seguimiento espera a que haya vídeo.
  const following = camera === "on" && (gestures === "loading" || gestures === "on");
  useEffect(() => {
    if (!following || !layerEl.current || !handsEl.current) return;
    setSeen("none");
    setGrabs(0);
    return startHandControl({
      layer: layerEl.current, host: handsEl.current, video: () => video.current, mirrored: () => mirroredRef.current,
      onReady: () => setGestures("on"), onSeen: setSeen,
      onGrab: (what) => { setGrabs((n) => n + 1); log("agarre", { sobre: what }); },
      onReport: (report) => log("seguimiento_de_manos", report), onError: (reason) => { setGestures("error"); log("gestos_fallidos", { motivo: reason }, true); },
    });
  }, [following, log]);

  useEffect(() => {
    if (gestures === "on" || gestures === "off") log("gestos", { activos: gestures === "on" });
  }, [gestures, log]);

  useEffect(() => {
    setErrorShown(gestures === "error");
    if (gestures !== "error") return;
    const timer = setTimeout(() => setErrorShown(false), 6000);
    return () => clearTimeout(timer);
  }, [gestures]);

  const denyCamera = () => {
    stopCamera();
    sendRef.current({ type: "camera", state: "denied" });
  };

  const capture = useCallback(async (message: StageMessage) => {
    const request = String(message.request);
    try {
      let blob: Blob;
      let region = "";
      if (message.camera) {
        const v = video.current;
        if (!v?.videoWidth) throw new Error("sin vídeo");
        blob = await toBlob(v, 0, 0, v.videoWidth, v.videoHeight);
        setFlash((k) => k + 1);
      } else {
        const img = images.current.get(message.n);
        const panel = panels.current.find((p) => p.n === message.n);
        if (!img || !panel) throw new Error("sin imagen");
        await img.decode();
        const part = visiblePart(img, panel, message.whole);
        region = part.region;
        blob = await part.blob();
      }
      const response = await fetch(`/api/voice/stage/captures/${encodeURIComponent(request)}?region=${region}`, {
        method: "POST", headers: { "Content-Type": "image/jpeg" }, body: blob,
      });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
    } catch (error) {
      log("captura_fallida", { panel: message.n ?? "cámara", motivo: String(error) }, true);
      sendRef.current({ type: "capture_failed", request });
    }
  }, []);

  /** Recuadros sin red: solo si nadie ha mirado ya esa imagen. */
  const findObjects = useCallback(async (n: number) => {
    const img = images.current.get(n);
    if (!img) return;
    dispatch({ type: "patch", n, patch: { looking: true, showBoxes: true } });
    let patch: Partial<StagePanelData> = { looking: false, answer: "No se han podido reconocer objetos en este navegador." };
    try {
      const boxes = await detectObjects(img);
      patch = { looking: false, boxes, answer: boxes.length ? "" : "No reconozco objetos comunes en esta imagen." };
      sendRef.current({ type: "boxes", n, boxes });
    } catch (error) {
      log("recuadros_fallidos", { panel: n, motivo: String(error) }, true);
    }
    dispatch({ type: "patch", n, patch });
  }, [log]);

  const onMessage = useCallback((message: StageMessage) => {
    switch (message.event) {
      case "panel": {
        const { session_id: sessionId, ...panel } = message.panel;
        dispatch({ type: "add", panel: { ...panel, sessionId } });
        break;
      }
      case "stage": {
        const op = message as unknown as StageOp;
        dispatch({ type: "op", op });
        if (op.op === "recuadros" && op.visible !== false && !panels.current.find((p) => p.n === op.n)?.boxes.length) {
          void findObjects(op.n!);
        }
        break;
      }
      case "looking":
        dispatch({
          type: "patch", n: message.n,
          patch: message.active ? { looking: true }
            : { looking: false, answer: message.answer || "", ...(message.boxes?.length ? { boxes: message.boxes, showBoxes: true } : {}) },
        });
        break;
      case "capture":
        void capture(message);
        break;
      case "camera":
        if (message.state === "ask") {
          setAskedFor(message.purpose === "gestures" ? "gestures" : "camera");
          setCamera("ask");
        } else if (message.state === "open") void startCamera(askedFor === "gestures" ? "user" : facing);
        else stopCamera();
        break;
      case "gestures":
        if (message.active) enableGestures();
        else setGestures("off");
        break;
      case "step":
        setSteps((all) => [...all.filter((s) => s.id !== message.id), { id: message.id, tool: message.tool, status: message.status }].slice(-4));
        break;
    }
  }, [askedFor, capture, enableGestures, facing, findObjects, startCamera, stopCamera]);
  // El WebSocket guarda la primera versión que recibe; esta siempre llama a la última.
  const handler = useRef(onMessage);
  handler.current = onMessage;
  const stableOnMessage = useCallback((message: StageMessage) => handler.current(message), []);

  const reset = useCallback(() => {
    stopCamera();
    setSteps([]);
    dispatch({ type: "reset" });
  }, [stopCamera]);

  useEffect(() => () => {
    cameraRun.current += 1;
    tracks.current?.getTracks().forEach((track) => track.stop());
  }, []);

  // El servidor necesita saber qué hay en pantalla: el usuario también mueve y cierra.
  const summary = JSON.stringify(state.panels.filter((p) => !p.closing).map((p) => ({ n: p.n, focused: p.n === state.focused })));
  useEffect(() => { sendRef.current({ type: "stage", panels: JSON.parse(summary) }); }, [summary]);

  useEffect(() => {
    if (!steps.length || steps.some((s) => s.status === "active")) return;
    const timer = setTimeout(() => setSteps([]), 2600);
    return () => clearTimeout(timer);
  }, [steps]);

  useEffect(() => {
    if (state.focused === null) return;
    const onKey = (event: KeyboardEvent) => { if (event.key === "Escape") { via.current = "teclado"; userDispatch({ type: "focus", n: null }); } };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [state.focused, userDispatch]);

  const close = useCallback((panel: StagePanelData) => {
    if (panel.kind === "camera") {
      stopCamera();
      sendRef.current({ type: "camera", state: "off" });
    } else {
      userDispatch({ type: "op", op: { op: "cerrar", n: panel.n } });
    }
  }, [stopCamera, userDispatch]);

  const doc = document.documentElement.dataset;

  function photoTools(p: StagePanelData) {
    const zoomBy = (factor: number) => userDispatch({ type: "patch", n: p.n, patch: { view: clampView({ ...p.view, zoom: p.view.zoom * factor }) } });
    return (
      <div className="hud-tools">
        <button type="button" aria-label="Alejar" disabled={p.view.zoom <= 1} onClick={() => zoomBy(1 / 1.6)}><ZoomOut aria-hidden="true" /></button>
        <button type="button" aria-label="Acercar" disabled={p.view.zoom >= 8} onClick={() => zoomBy(1.6)}><ZoomIn aria-hidden="true" /></button>
        <button type="button" aria-label="Girar" onClick={() => userDispatch({ type: "op", op: { op: "girar", n: p.n, degrees: 90 } })}><RotateCw aria-hidden="true" /></button>
        <button type="button" aria-label="Recuadrar objetos" aria-pressed={p.showBoxes && p.boxes.length > 0} disabled={p.looking}
          onClick={() => (p.boxes.length ? userDispatch({ type: "patch", n: p.n, patch: { showBoxes: !p.showBoxes } }) : void findObjects(p.n))}>
          <ScanSearch aria-hidden="true" />
        </button>
        <button type="button" className="hud-wide" aria-label="Buscar en Google" onClick={() => void findOnGoogle(p)}><Search aria-hidden="true" />Google</button>
        {p.source && <a href={p.source} target="_blank" rel="noopener noreferrer" aria-label="Abrir la web de origen"><ExternalLink aria-hidden="true" /></a>}
      </div>
    );
  }

  async function findOnGoogle(p: StagePanelData) {
    const img = images.current.get(p.n);
    if (!img) return;
    let answer = "Este navegador no deja copiar la imagen para buscarla en Google.";
    try {
      answer = await searchOnGoogle(img, p);
      log("boton_google", { panel: p.n, titulo: p.title });
    } catch (error) {
      log("boton_google", { panel: p.n, motivo: String(error) }, true);
    }
    if (answer) dispatch({ type: "patch", n: p.n, patch: { answer } });
  }

  const cameraTools = (
    <div className="hud-tools">
      <button type="button" aria-label="Cambiar de cámara" onClick={() => void startCamera(facing === "user" ? "environment" : "user")}><SwitchCamera aria-hidden="true" /></button>
      <button type="button" aria-label="Reconocer objetos en directo" aria-pressed={detect} onClick={() => setDetect((v) => !v)}><ScanSearch aria-hidden="true" /></button>
    </div>
  );

  // Al aprender el gesto se deja de guiar, pero siempre se avisa si se pierde la mano.
  const hint = gestures === "on" ? (grabs < LEARNT || seen === "none") && HAND_HINTS[seen]
    : gestures === "loading" ? GESTURE_HINTS.loading : errorShown && GESTURE_HINTS.error;

  const layer = (
    <div ref={layerEl} className="hud-layer" data-hands={gestures === "on" || undefined}>
      <svg width="0" height="0" aria-hidden="true"><filter id="hud-sharpen"><feConvolveMatrix order="3" preserveAlpha="true" kernelMatrix="0 -1 0 -1 5 -1 0 -1 0" /></filter></svg>
      {state.focused !== null && <div className="hud-scrim" onClick={() => userDispatch({ type: "focus", n: null })} />}
      {state.panels.map((p) => {
        const focused = p.n === state.focused;
        return (
          <StagePanel key={p.n} panel={p} focused={focused} dispatch={userDispatch} onClose={close}
            tools={p.kind === "camera" ? cameraTools : p.kind === "photo" && focused ? photoTools(p) : undefined}>
            {p.kind === "photo" && <PhotoContent panel={p}
              imageRef={(el) => { if (el) images.current.set(p.n, el); else images.current.delete(p.n); }}
              onRatio={(ratio) => dispatch({ type: "patch", n: p.n, patch: { ratio } })} />}
            {p.kind === "artifact" && <ArtifactContent panel={p} focused={focused} docTheme={doc.theme || "dark"} docScheme={doc.scheme || "dark"} />}
            {p.kind === "results" && <ResultsContent panel={p} />}
            {p.kind === "browser" && <BrowserContent sessionId={p.sessionId ?? ""} />}
            {p.kind === "camera" && <CameraContent stream={stream} mirrored={mirrored} videoRef={video} detect={detect && gestures !== "loading" && gestures !== "on"} />}
          </StagePanel>
        );
      })}
      <div ref={handsEl} className="hud-hands" aria-hidden="true" />
      {hint && (
        <p className="hud-hint" role="status">
          {gestures === "loading" && <Loader2 aria-hidden="true" />}{hint}
        </p>
      )}
      {flash > 0 && <div key={flash} className="hud-flash" aria-hidden="true" />}
      {(camera === "ask" || camera === "starting") && (
        <div className="hud-ask" role="alertdialog" aria-labelledby="hud-ask-title" aria-describedby="hud-ask-text">
          <Camera aria-hidden="true" />
          <h2 id="hud-ask-title">{camera === "ask" ? (askedFor === "gestures" ? "¿Abro la cámara para seguir tus manos?" : "¿Abro la cámara?") : "Abriendo la cámara…"}</h2>
          <p id="hud-ask-text">{camera === "ask"
            ? "Di «sí» o pulsa Abrir. El vídeo se queda en este dispositivo: Ian solo recibe las fotos que le pidas, y se guardan en el registro de la llamada."
            : "Si el navegador te pide permiso, acéptalo."}</p>
          <div>
            <button type="button" onClick={denyCamera}>{camera === "ask" ? "Ahora no" : "Cancelar"}</button>
            {camera === "ask" && <button type="button" className="hud-yes" onClick={() => void startCamera(askedFor === "gestures" ? "user" : facing)}>Abrir cámara</button>}
          </div>
        </div>
      )}
    </div>
  );

  const activity = steps.length > 0 && (
    <ul className="hud-steps" aria-label="Lo que está haciendo la flota">
      {steps.map((s) => (
        <li key={s.id} data-status={s.status}>
          {s.status === "active" ? <Loader2 aria-hidden="true" /> : s.status === "done" ? <Check aria-hidden="true" /> : <X aria-hidden="true" />}
          {humanToolLabel(s.tool)}
        </li>
      ))}
    </ul>
  );

  return { layer, activity, busy: state.panels.some((p) => !p.closing), onMessage: stableOnMessage, stopCamera, gesturesOn: gestures === "loading" || gestures === "on", toggleGestures, reset };
}
