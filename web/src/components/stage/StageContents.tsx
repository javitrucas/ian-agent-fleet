import { useEffect, useMemo, useRef, useState, type RefObject } from "react";
import { Globe } from "lucide-react";
import { ArtifactRenderer } from "../artifacts/ArtifactRenderer";
import { sanitizeSvg } from "../../utils/sanitize";
import { detectObjects } from "./objectDetector";
import { turnFit, withChartKind, type PhotoFilter, type StageBox, type StagePanelData } from "./stageModel";

const FILTERS: Record<PhotoFilter, string | undefined> = {
  normal: undefined,
  nitidez: "url(#hud-sharpen) contrast(1.08)",
  contraste: "contrast(1.45)",
  brillo: "brightness(1.35)",
  grises: "grayscale(1)",
  negativo: "invert(1)",
  nocturno: "grayscale(1) brightness(1.7) contrast(1.25) sepia(1) hue-rotate(60deg) saturate(2.4)",
};

export function BoxLayer({ boxes, zoom = 1 }: { boxes: StageBox[]; zoom?: number }) {
  return (
    <div className="hud-boxes" style={{ "--unzoom": 1 / zoom } as React.CSSProperties}>
      {boxes.map(({ label, box: [y0, x0, y1, x1] }, i) => (
        <span key={`${label}-${i}`} className="hud-box"
          style={{ top: `${y0 / 10}%`, left: `${x0 / 10}%`, width: `${(x1 - x0) / 10}%`, height: `${(y1 - y0) / 10}%` }}>
          <b data-inside={y0 < 80 || undefined}>{label}</b>
        </span>
      ))}
    </div>
  );
}

export function ResultsContent({ panel }: { panel: StagePanelData }) {
  return (
    <div className="hud-results">
      <p>{panel.summary}</p>
      <ul>
        {panel.matches?.map((match) => (
          <li key={match.url}>
            <a href={match.url} target="_blank" rel="noopener noreferrer">
              {match.thumb ? <img src={match.thumb} alt="" draggable={false} /> : <Globe aria-hidden="true" />}
              <span>{match.title}<small>{match.site}</small></span>
            </a>
          </li>
        ))}
      </ul>
      {panel.more && <a className="hud-more" href={panel.more} target="_blank" rel="noopener noreferrer">Ver más en Google</a>}
    </div>
  );
}

export function PhotoContent({ panel, imageRef, onRatio }: {
  panel: StagePanelData;
  imageRef: (el: HTMLImageElement | null) => void;
  onRatio: (ratio: number) => void;
}) {
  const [broken, setBroken] = useState(false);
  const { view, turn, ratio } = panel;
  const src = panel.url ?? (panel.artifact?.png_b64 ? `data:image/png;base64,${panel.artifact.png_b64}` : "");
  if (broken) return <p className="hud-empty">Esta imagen ya no está disponible.</p>;
  return (
    <div className="hud-view" style={{
      transform: `translate(${(0.5 - view.cx * view.zoom) * 100}%, ${(0.5 - view.cy * view.zoom) * 100}%) scale(${view.zoom})`,
    }}>
      <div className="hud-turn" style={{ transform: `rotate(${turn}deg) scale(${turnFit(turn, ratio)})` }}>
        <img ref={imageRef} src={src} alt={panel.title} draggable={false} style={{ filter: FILTERS[panel.filter] }}
          onLoad={({ currentTarget: img }) => onRatio(img.naturalWidth / img.naturalHeight || 4 / 3)}
          onError={() => setBroken(true)} />
        {panel.showBoxes && <BoxLayer boxes={panel.boxes} zoom={view.zoom} />}
      </div>
    </div>
  );
}

export function ArtifactContent({ panel, docTheme, docScheme, focused }: { panel: StagePanelData; focused: boolean; docTheme: string; docScheme: string }) {
  const { artifact, chart } = panel;
  // Estable entre renders: si cambiara, la gráfica se volvería a crear al mover cualquier panel.
  const spec = useMemo(() => (artifact?.spec && chart
    ? { ...artifact.spec, payload: withChartKind(artifact.spec.payload, chart) } : artifact?.spec), [artifact, chart]);
  if (!artifact) return null;
  // Las gráficas leen los colores del documento, así que su fondo usa el tema del documento y no el de la llamada.
  return (
    <div className="hud-artifact" data-theme={docTheme} data-scheme={docScheme}>
      {spec ? <ArtifactRenderer spec={spec} height={focused ? undefined : 200} />
        : artifact.html ? <iframe title={artifact.title} sandbox="allow-scripts" srcDoc={artifact.html} />
        : <div className="hud-svg" dangerouslySetInnerHTML={{ __html: sanitizeSvg(artifact.svg) }} />}
    </div>
  );
}

const ACTIONS: Record<string, string> = {
  open: "Abriendo", click: "Clic en", type: "Escribiendo en", select: "Eligiendo en", scroll: "Recorriendo la página", back: "Volviendo atrás",
};

interface BrowserAction { kind: string; target: string; x: number | null; y: number | null }

export function BrowserContent({ sessionId }: { sessionId: string }) {
  const frame = useRef<HTMLImageElement | null>(null);
  const [seen, setSeen] = useState(false);
  const [open, setOpen] = useState(false);
  const [url, setUrl] = useState("");
  const [action, setAction] = useState<(BrowserAction & { id: number }) | null>(null);

  useEffect(() => {
    const source = new EventSource(`/api/browser/live?session_id=${encodeURIComponent(sessionId)}`);
    let id = 0;
    source.onmessage = ({ data }) => {
      const event = JSON.parse(data) as { open?: boolean; url?: string; frame?: string; action?: Partial<BrowserAction> };
      if (event.open !== undefined) setOpen(event.open);
      if (event.url) setUrl(event.url);
      if (event.action?.kind) setAction({ x: null, y: null, target: "", ...event.action, kind: event.action.kind, id: ++id });
      if (event.frame && frame.current) {
        frame.current.src = `data:image/jpeg;base64,${event.frame}`;
        setSeen(true);
      }
    };
    return () => source.close();
  }, [sessionId]);

  const doing = action ? `${ACTIONS[action.kind] ?? "Trabajando"}${action.target ? ` ${action.target}` : ""}` : "Abriendo el navegador";
  return (
    <div className="hud-browser">
      <div className="hud-browser-bar" data-live={open || undefined}>
        <i aria-hidden="true" /><span>{url.replace(/^https?:\/\/(www\.)?/, "") || "…"}</span>
      </div>
      <div className="hud-screen">
        <img ref={frame} alt="Página que está usando Elias" draggable={false} hidden={!seen} />
        {!seen && <p className="hud-empty">Esperando la primera imagen…</p>}
        {action?.x != null && action.y != null && open && (
          <div className="hud-cursor" style={{ transform: `translate(${action.x * 100}%, ${action.y * 100}%)` }}>
            <i key={action.id} data-click={action.kind === "click" || undefined} />
          </div>
        )}
      </div>
      <p className="hud-doing" aria-live="polite">{open || !seen ? doing : "Navegación terminada"}</p>
    </div>
  );
}

export function CameraContent({ stream, mirrored, videoRef, sketchRef, detect }: {
  stream: MediaStream | null;
  mirrored: boolean;
  videoRef: RefObject<HTMLVideoElement>;
  sketchRef: RefObject<HTMLCanvasElement>;
  detect: boolean;
}) {
  const [boxes, setBoxes] = useState<StageBox[]>([]);
  const [ratio, setRatio] = useState(4 / 3);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    const video = videoRef.current;
    if (!video) return;
    video.srcObject = stream;
    if (stream) void video.play().catch(() => undefined);
    return () => { video.srcObject = null; };
  }, [stream, videoRef]);

  useEffect(() => {
    if (!detect || !stream) {
      setBoxes([]);
      return;
    }
    let stopped = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const look = async () => {
      const video = videoRef.current;
      try {
        if (video && video.readyState >= 2 && document.visibilityState === "visible") {
          const found = await detectObjects(video);
          if (!stopped) setBoxes(found);
        }
      } catch {
        if (!stopped) setFailed(true);
        return;
      }
      if (!stopped) timer = setTimeout(look, 160);
    };
    void look();
    return () => { stopped = true; clearTimeout(timer); };
  }, [detect, stream, videoRef]);

  const shown = mirrored
    ? boxes.map(({ label, box: [y0, x0, y1, x1] }): StageBox => ({ label, box: [y0, 1000 - x1, y1, 1000 - x0] })) : boxes;
  return (
    <div className="hud-camera" style={{ "--ratio": ratio } as React.CSSProperties}>
      <video ref={videoRef} muted playsInline autoPlay data-mirrored={mirrored || undefined}
        onLoadedMetadata={({ currentTarget: v }) => setRatio(v.videoWidth / v.videoHeight || 4 / 3)}
        onResize={({ currentTarget: v }) => setRatio(v.videoWidth / v.videoHeight || 4 / 3)} />
      <canvas ref={sketchRef} data-mirrored={mirrored || undefined} aria-hidden="true" />
      {detect && <BoxLayer boxes={shown} />}
      {detect && failed && <p className="hud-note">Este navegador no puede reconocer objetos en directo.</p>}
    </div>
  );
}
