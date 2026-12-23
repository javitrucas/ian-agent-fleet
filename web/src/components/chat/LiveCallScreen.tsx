import { useEffect, useRef, useState } from "react";
import { AudioLines, Hand, Mic, MicOff, PhoneOff } from "lucide-react";
import { OrganicFaceSvg, ROLE_PROFILES, type AvatarRole } from "../IanFace";
import { useReducedMotion } from "../uiMotion";
import { Mola } from "../shell/Mola";
import { useAppearanceAttrs } from "../shell/useDesign";
import { useCallStage } from "../stage/useCallStage";
import type { AvatarState } from "../../types";
import "./liveCallScreen.css";

const MAX_AUDIO_SAMPLES = 45 * 16000;

function makeNote(frames: Int16Array[], length: number): Blob {
  const wav = new ArrayBuffer(44 + length * 2);
  const header = new DataView(wav);
  for (const [offset, label] of [[0, "RIFF"], [8, "WAVEfmt "], [36, "data"]] as const) {
    for (let i = 0; i < label.length; i++) header.setUint8(offset + i, label.charCodeAt(i));
  }
  for (const [offset, value] of [[4, wav.byteLength - 8], [16, 16], [24, 16000], [28, 32000], [40, length * 2]]) {
    header.setUint32(offset, value, true);
  }
  for (const [offset, value] of [[20, 1], [22, 1], [32, 2], [34, 16]]) header.setUint16(offset, value, true);
  const data = new Int16Array(wav, 44);
  let offset = 0;
  for (const frame of frames) {
    data.set(frame, offset);
    offset += frame.length;
  }
  return new Blob([wav], { type: "audio/wav" });
}

export function LiveCallScreen({ sessionId, onHangup, onSendNote, onFallback }: {
  sessionId: string;
  onHangup: () => void;
  onSendNote: (audio: Blob) => void;
  onFallback: () => void;
}) {
  const [phase, setPhase] = useState<AvatarState>("thinking");
  const [status, setStatus] = useState("Preparando micrófono…");
  const [attempt, setAttempt] = useState(0);
  const [audioBlocked, setAudioBlocked] = useState(false);
  const [canFallback, setCanFallback] = useState(false);
  const [muted, setMuted] = useState(false);
  const [caption, setCaption] = useState("");
  const [agent, setAgent] = useState<AvatarRole>("orchestrator");
  const [confirmation, setConfirmation] = useState(false);
  const [interruptedResult, setInterruptedResult] = useState(false);
  const [hasNote, setHasNote] = useState(false);
  const reducedMotion = useReducedMotion();
  const { design, skin, theme } = useAppearanceAttrs();
  const voiceEnergy = useRef(0);
  const haloRef = useRef<HTMLSpanElement | null>(null);
  const mutedRef = useRef(false);
  const connection = useRef<WebSocket | null>(null);
  const playbackContext = useRef<AudioContext | null>(null);
  const frames = useRef<Int16Array[]>([]);
  const samples = useRef(0);
  const stage = useCallStage((message) => {
    if (connection.current?.readyState === WebSocket.OPEN) connection.current.send(JSON.stringify(message));
  });
  const { onMessage: onStageMessage, stopCamera, reset: resetStage } = stage;

  useEffect(() => {
    let closed = false;
    let context: AudioContext | undefined;
    let microphone: MediaStream | undefined;
    let ws: WebSocket | undefined;
    let capture: AudioWorkletNode | undefined;
    let nextTime = 0;
    let delegated = false;
    let ready = false;
    let buffering = false;
    let setupTimer: ReturnType<typeof setTimeout> | undefined;
    let connectTimer: ReturnType<typeof setTimeout> | undefined;
    let newCaption = true;
    const sources = new Set<AudioBufferSourceNode>();

    function report(name: string, data: object, error = false) {
      if (ws?.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: "log", name, data, error }));
    }

    // Fallos de la página durante la llamada: desde el servidor no se verían.
    const onPageError = (event: ErrorEvent) => report("error_de_la_página", { mensaje: event.message, donde: `${event.filename}:${event.lineno}` }, true);
    const onRejection = (event: PromiseRejectionEvent) => report("error_de_la_página", { mensaje: String(event.reason) }, true);
    window.addEventListener("error", onPageError);
    window.addEventListener("unhandledrejection", onRejection);

    function stopPlayback() {
      for (const source of sources) {
        source.onended = null;
        source.stop();
        source.disconnect();
      }
      sources.clear();
      nextTime = 0;
      voiceEnergy.current = 0;
    }

    function close() {
      closed = true;
      clearTimeout(setupTimer);
      clearTimeout(connectTimer);
      window.removeEventListener("error", onPageError);
      window.removeEventListener("unhandledrejection", onRejection);
      if (playbackContext.current === context) playbackContext.current = null;
      if (ws) {
        ws.onclose = ws.onmessage = ws.onerror = null;
        ws.close();
        if (connection.current === ws) connection.current = null;
      }
      capture?.port.close();
      microphone?.getTracks().forEach((track) => track.stop());
      stopPlayback();
      if (context && context.state !== "closed") void context.close();
    }

    function fail(message: string) {
      if (closed) return;
      report("llamada_fallida", { mensaje: message }, true);
      close();
      stopCamera();
      setHasNote(samples.current > 0);
      setAudioBlocked(false);
      setStatus(message);
      setPhase("error");
    }

    function play(bytes: ArrayBuffer) {
      if (!context || !bytes.byteLength || bytes.byteLength % 2) return;
      const pcm = new Int16Array(bytes);
      const audio = context.createBuffer(1, pcm.length, 24000);
      audio.copyToChannel(Float32Array.from(pcm, (value) => value / 32768), 0);
      const source = context.createBufferSource();
      source.buffer = audio;
      source.connect(context.destination);
      source.onended = () => {
        source.disconnect();
        sources.delete(source);
        if (!sources.size) {
          voiceEnergy.current = 0;
          setPhase(delegated ? "working" : "listening");
          setStatus(delegated ? "Te escucho mientras consulta la flota" : "Te escucho");
        }
      };
      nextTime = Math.max(nextTime, context.currentTime + 0.02);
      source.start(nextTime);
      nextTime += audio.duration;
      sources.add(source);
      voiceEnergy.current = Math.min(1, Math.sqrt(audio.getChannelData(0).reduce((sum, n) => sum + n * n, 0) / pcm.length) * 4);
      setPhase("speaking");
      setStatus("Ian está hablando");
    }

    async function connect() {
      try {
        // Give React development remounts a chance to clean up before prompting.
        await Promise.resolve();
        if (closed) return;
        if (!navigator.mediaDevices?.getUserMedia) {
          fail("El micrófono necesita abrir Ian en localhost o mediante HTTPS.");
          return;
        }
        setStatus("Permite el acceso al micrófono en tu navegador.");
        setupTimer = setTimeout(() => fail("El navegador sigue esperando permiso para el micrófono."), 20000);
        const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
        if (closed) {
          stream.getTracks().forEach((track) => track.stop());
          return;
        }
        clearTimeout(setupTimer);
        microphone = stream;
        setCanFallback(true);
        setStatus("Preparando audio…");
        context = new AudioContext({ sampleRate: 16000 });
        playbackContext.current = context;
        setupTimer = setTimeout(() => fail("No se pudo activar el audio de la llamada."), 20000);
        if (context.state !== "running") {
          setAudioBlocked(true);
          await context.resume();
          if (closed) return;
          setAudioBlocked(false);
        }
        await context.audioWorklet.addModule("/ian-call-capture.js");
        if (closed) return;
        clearTimeout(setupTimer);
        setStatus("Conectando con Ian…");
        const url = new URL("/api/voice/live", window.location.href);
        url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
        url.searchParams.set("session_id", sessionId);
        ws = new WebSocket(url);
        connection.current = ws;
        connectTimer = setTimeout(() => fail("La llamada tardó demasiado en conectar."), 12000);
        ws.binaryType = "arraybuffer";
        ws.onclose = () => fail("Se ha cortado la llamada.");
        ws.onerror = () => fail("No se pudo conectar con el servicio de llamada en esta dirección.");
        ws.onmessage = ({ data }) => {
          if (data instanceof ArrayBuffer) {
            play(data);
            return;
          }
          const message = JSON.parse(data);
          switch (message.event) {
            case "ready":
              ready = true;
              clearTimeout(connectTimer);
              setPhase("listening");
              setStatus("Te escucho");
              report("dispositivo", {
                navegador: navigator.userAgent, pantalla: `${innerWidth}x${innerHeight}`, densidad: devicePixelRatio,
                tactil: navigator.maxTouchPoints > 0, diseno: document.documentElement.dataset.design ?? "teatro", microfono_hz: context?.sampleRate,
              });
              break;
            case "interrupt":
              stopPlayback();
              setPhase("listening");
              setStatus("Te escucho");
              break;
            case "working":
              delegated = true;
              // A delegated request is already in flight and must not be replayed as a note.
              frames.current.length = 0;
              samples.current = 0;
              setAgent("orchestrator");
              if (!sources.size) {
                setPhase("working");
                setStatus("Te escucho mientras consulta la flota");
              }
              break;
            case "result":
              delegated = false;
              if (message.agent !== "orchestrator" && Object.hasOwn(ROLE_PROFILES, message.agent)) setAgent(message.agent);
              if (message.confirmation) setConfirmation(true);
              if (message.interrupted) setInterruptedResult(true);
              if (!sources.size) {
                setPhase("listening");
                setStatus(message.interrupted ? "Consulta terminada · te escucho" : "Te escucho");
              }
              break;
            case "work_error":
              delegated = false;
              if (!sources.size) {
                setPhase("listening");
                setStatus("La consulta falló. Puedes seguir hablando.");
              }
              break;
            case "user":
              setAgent("orchestrator");
              break;
            case "ian":
              if (newCaption) {
                setCaption(message.text.slice(-360));
                newCaption = false;
              } else {
                setCaption((text) => (text + message.text).slice(-360));
              }
              break;
            case "turn_complete":
              buffering = false;
              newCaption = true;
              break;
            case "unavailable":
              fail(message.message);
              break;
            default:
              onStageMessage(message);
          }
        };
        capture = new AudioWorkletNode(context, "ian-call-capture", { numberOfOutputs: 0 });
        context.createMediaStreamSource(stream).connect(capture);
        capture.port.onmessage = ({ data }: MessageEvent<ArrayBuffer>) => {
          if (closed || mutedRef.current) return;
          const frame = new Int16Array(data);
          frames.current.push(frame);
          samples.current += frame.length;
          while (samples.current > MAX_AUDIO_SAMPLES) samples.current -= frames.current.shift()!.length;
          if (!ready || ws?.readyState !== WebSocket.OPEN) return;
          if (ws.bufferedAmount > 64000) {
            if (!buffering) {
              buffering = true;
              setStatus("Conexión lenta…");
              report("conexión_lenta", { pendiente: ws.bufferedAmount }, true);
            }
            return;
          }
          if (buffering) {
            buffering = false;
            setStatus(delegated ? "Te escucho mientras consulta la flota" : "Te escucho");
          }
          ws.send(data);
        };
      } catch (error) {
        if (error instanceof DOMException && error.name === "NotAllowedError" && !microphone) {
          fail("Micrófono bloqueado. Permítelo en los ajustes de este sitio y reintenta.");
        } else if (error instanceof DOMException && error.name === "NotFoundError") {
          fail("No se encontró un micrófono. Conecta uno y reintenta.");
        } else {
          fail(microphone ? "No se pudo preparar el audio en este navegador." : "No se pudo abrir el micrófono.");
        }
      }
    }

    void connect();
    return close;
  }, [attempt, onStageMessage, sessionId, stopCamera]);

  function retry() {
    resetStage();
    setPhase("thinking");
    setStatus("Preparando micrófono…");
    setCanFallback(false);
    setCaption("");
    setAgent("orchestrator");
    frames.current.length = 0;
    samples.current = 0;
    setHasNote(false);
    setAttempt((value) => value + 1);
  }

  function toggleMute() {
    mutedRef.current = !mutedRef.current;
    if (mutedRef.current && connection.current?.readyState === WebSocket.OPEN) connection.current.send("end_audio");
    setMuted(mutedRef.current);
  }

  // El halo de la mola late con la voz (un solo rAF, sin filtros)
  useEffect(() => {
    if (design === "teatro" || reducedMotion) return;
    let raf = 0;
    let smooth = 0;
    const tick = () => {
      smooth += (voiceEnergy.current - smooth) * 0.25;
      if (haloRef.current) haloRef.current.style.transform = `scale(${(0.94 + smooth * 0.32).toFixed(3)})`;
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [design, reducedMotion]);

  // La llamada es siempre oscura: cada diseño usa su tema oscuro (Teatro conserva su estilo propio)
  const darkTheme = skin === "aero" ? (theme === "arrecife" || theme === "abisal" ? "abisal" : "boreal") : skin === "dorfic" ? "acero" : design === "vision" ? "medianoche" : design === "juguete" ? "tinta" : undefined;
  const credited = agent === "orchestrator" ? "" : ROLE_PROFILES[agent].name;

  return (
    <main className="live-call-stage" data-theme={darkTheme} data-scheme={darkTheme ? "dark" : undefined}
      data-panels={stage.busy || undefined}>
      <div className="live-call-top"><AudioLines size={17} aria-hidden="true" /> Llamada</div>
      <section className="live-call-portrait" aria-label="Ian">
        {design === "teatro" ? (
          <OrganicFaceSvg role="orchestrator" state={phase} reducedMotion={reducedMotion}
            sizeClass="live-call-face" voiceEnergyRef={voiceEnergy} />
        ) : (
          <div className="live-call-mola">
            <Mola role="orchestrator" state={phase} size={design === "juguete" ? 280 : 240} reducedMotion={reducedMotion}
              voiceEnergyRef={voiceEnergy} haloRef={haloRef} haloVoice />
          </div>
        )}
        <h1>Ian</h1>
        <p role="status">{muted && phase === "listening" ? "Micrófono silenciado" : status}</p>
        {credited && <p className="live-call-credit">Consulta resuelta por {credited}</p>}
      </section>
      {stage.layer}
      <div className="live-call-bottom">
        {stage.activity}
        {caption && <p className="live-call-caption">{caption}</p>}
        {(confirmation || interruptedResult) && <button className="live-call-action" onClick={onHangup}>
          {confirmation ? "Volver al chat para revisar la acción" : "Ver el resultado en el chat"}
        </button>}
        {phase === "error" && hasNote && <button className="live-call-action"
          onClick={() => onSendNote(makeNote(frames.current, samples.current))}>Enviar audio reciente como nota</button>}
        {audioBlocked && <button className="live-call-action"
          onClick={() => void playbackContext.current?.resume().catch(() => undefined)}>Activar audio</button>}
        {phase === "error" && !hasNote && <button className="live-call-action"
          onClick={retry}>Reintentar llamada</button>}
        {phase === "error" && canFallback && !hasNote && <button className="live-call-action"
          onClick={onFallback}>Continuar por turnos</button>}
        <div className="live-call-controls">
          <button type="button" className="live-call-control" aria-pressed={muted}
            aria-label={muted ? "Activar micrófono" : "Silenciar micrófono"}
            disabled={phase === "error"} onClick={toggleMute}>
            {muted ? <MicOff aria-hidden="true" /> : <Mic aria-hidden="true" />}
          </button>
          <button type="button" className="live-call-control" aria-pressed={stage.gesturesOn}
            aria-label={stage.gesturesOn ? "Dejar el control con gestos" : "Controlar la pantalla con gestos (abre la cámara)"}
            title="Control con gestos" disabled={phase === "error" || phase === "thinking"} onClick={stage.toggleGestures}>
            <Hand aria-hidden="true" />
          </button>
          <button type="button" className="live-call-control live-call-hangup" aria-label="Colgar" onClick={onHangup}>
            <PhoneOff aria-hidden="true" />
          </button>
        </div>
      </div>
    </main>
  );
}
