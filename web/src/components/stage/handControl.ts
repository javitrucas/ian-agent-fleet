import { HandPointer } from "./handPointer";
import { HandTracker, type Landmarks } from "./handTracking";
import { VisionWorker } from "./visionWorker";

const FRAME_MS = 33;
const REPORT_MS = 15000;

export type HandsSeen = "none" | "open" | "missed" | "holding";

/** Sigue las manos del vídeo hasta que se llama a la función devuelta. El vídeo no sale del dispositivo. */
export function startHandControl({ layer, host, video, mirrored, onReady, onSeen, onGrab, onReport, onError }: {
  layer: HTMLElement;
  host: HTMLElement;
  video: () => HTMLVideoElement | null;
  mirrored: () => boolean;
  onReady: () => void;
  onSeen: (seen: HandsSeen) => void;
  onGrab: (what: string) => void;
  /** Cada pocos segundos, cómo ha ido el seguimiento desde el informe anterior. */
  onReport: (report: Record<string, number>) => void;
  onError: (reason: string) => void;
}): () => void {
  const model = new VisionWorker<Landmarks[]>(
    () => new Worker(new URL("./hands.worker.ts", import.meta.url), { type: "module" }), 640,
  );
  const blank = () => ({ fotogramas: 0, con_mano: 0, agarres: 0, cierres_en_vacio: 0, manos_perdidas_agarrando: 0 });
  let report = blank();
  let reportedAt = performance.now();
  const sendReport = () => {
    const ms = performance.now() - reportedAt;
    if (report.fotogramas) onReport({ ...report, segundos: Math.round(ms / 100) / 10, por_segundo: Math.round((report.fotogramas * 10000) / ms) / 10 });
    report = blank();
    reportedAt = performance.now();
  };
  const tracker = new HandTracker();
  const pointer = new HandPointer(layer, host, (what) => { report.agarres += 1; onGrab(what); });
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
        report.fotogramas += 1;
        if (found.length) report.con_mano += 1;
        if (!ready) onReady();
        ready = true;
      }
    } catch (error) {
      if (stopped) return;
      // Un tropiezo suelto (falta de memoria, por ejemplo) se arregla con un worker nuevo.
      if (++failures > 1) {
        stop();
        onError(String(error));
        return;
      }
    }
    const hands = tracker.update(found, { aspect, mirrored: mirrored() }, performance.now());
    pointer.setHands(hands);
    const seen = pointer.grip ?? (hands.length ? "open" : "none");
    if (seen !== told) onSeen(seen);
    if (seen === "missed" && told !== "missed") report.cierres_en_vacio += 1;
    if (seen === "none" && told === "holding") report.manos_perdidas_agarrando += 1;
    if (performance.now() - reportedAt > REPORT_MS) sendReport();
    told = seen;
    timer = setTimeout(look, Math.max(0, FRAME_MS - (performance.now() - started)));
  };
  const stop = () => {
    if (!stopped) sendReport();
    stopped = true;
    clearTimeout(timer);
    model.stop();
    pointer.stop();
  };
  void look();
  return stop;
}
