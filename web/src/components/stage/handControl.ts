import { HandPointer } from "./handPointer";
import { BONES, HandTracker, type Landmarks } from "./handTracking";
import { VisionWorker } from "./visionWorker";

const FRAME_MS = 33;

export type HandsSeen = "none" | "open" | "holding";

/** La mano detectada, sobre la imagen de la cámara: así se ve si el seguimiento funciona. */
function drawHands(canvas: HTMLCanvasElement, hands: Landmarks[], aspect: number) {
  const [w, h] = [480, Math.round(480 / aspect)];
  if (canvas.width !== w) canvas.width = w;
  if (canvas.height !== h) canvas.height = h;
  const pen = canvas.getContext("2d");
  if (!pen) return;
  pen.clearRect(0, 0, w, h);
  pen.lineWidth = 4;
  pen.lineCap = "round";
  pen.strokeStyle = getComputedStyle(canvas).color;
  pen.beginPath();
  for (const hand of hands) {
    for (const [a, b] of BONES) {
      pen.moveTo(hand[a][0] * w, hand[a][1] * h);
      pen.lineTo(hand[b][0] * w, hand[b][1] * h);
    }
  }
  pen.stroke();
}

/** Sigue las manos del vídeo hasta que se llama a la función devuelta. El vídeo no sale del dispositivo. */
export function startHandControl({ layer, host, video, sketch, mirrored, onReady, onSeen, onGrab, onError }: {
  layer: HTMLElement;
  host: HTMLElement;
  video: () => HTMLVideoElement | null;
  sketch: () => HTMLCanvasElement | null;
  mirrored: () => boolean;
  onReady: () => void;
  onSeen: (seen: HandsSeen) => void;
  onGrab: () => void;
  onError: () => void;
}): () => void {
  const model = new VisionWorker<Landmarks[]>(
    () => new Worker(new URL("./hands.worker.ts", import.meta.url), { type: "module" }), 640,
  );
  const tracker = new HandTracker();
  const pointer = new HandPointer(layer, host, onGrab);
  let timer: ReturnType<typeof setTimeout> | undefined;
  let stopped = false;
  let ready = false;
  let failures = 0;
  let told: HandsSeen = "none";

  const look = async () => {
    const started = performance.now();
    const source = video();
    let found: Landmarks[] = [];
    let aspect = 1;
    try {
      const seen = source && source.readyState >= 2 && document.visibilityState === "visible" ? await model.run(source) : null;
      if (stopped) return;
      if (seen) {
        ({ result: found, aspect } = seen);
        failures = 0;
        if (!ready) onReady();
        ready = true;
      }
    } catch {
      if (stopped) return;
      // Un tropiezo suelto (falta de memoria, por ejemplo) se arregla con un worker nuevo.
      if (++failures > 1) {
        stop();
        onError();
        return;
      }
    }
    const hands = tracker.update(found, { aspect, mirrored: mirrored() }, performance.now());
    pointer.setHands(hands);
    const canvas = sketch();
    if (canvas) drawHands(canvas, found, aspect);
    const seen = hands.some((hand) => hand.holding) ? "holding" : hands.length ? "open" : "none";
    if (seen !== told) onSeen(seen);
    told = seen;
    timer = setTimeout(look, Math.max(0, FRAME_MS - (performance.now() - started)));
  };
  const stop = () => {
    stopped = true;
    clearTimeout(timer);
    model.stop();
    pointer.stop();
    const canvas = sketch();
    canvas?.getContext("2d")?.clearRect(0, 0, canvas.width, canvas.height);
  };
  void look();
  return stop;
}
