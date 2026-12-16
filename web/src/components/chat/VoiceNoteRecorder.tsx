import { useEffect, useRef, useState } from "react";
import { Mic, Square } from "lucide-react";

type Phase = "idle" | "requesting" | "recording" | "review";

export function VoiceNoteRecorder({ onSend }: { onSend: (audio: Blob) => void }) {
  const recorder = useRef<MediaRecorder | null>(null);
  const mounted = useRef(false);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const [phase, setPhase] = useState<Phase>("idle");
  const [draft, setDraft] = useState<Blob | null>(null);
  const [preview, setPreview] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      if (timer.current) clearTimeout(timer.current);
      if (recorder.current?.state === "recording") recorder.current.stop();
      recorder.current?.stream.getTracks().forEach((track) => track.stop());
    };
  }, []);

  useEffect(() => {
    if (!draft) return;
    const url = URL.createObjectURL(draft);
    setPreview(url);
    return () => URL.revokeObjectURL(url);
  }, [draft]);

  async function record() {
    setError("");
    setPhase("requesting");
    let stream: MediaStream | undefined;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (!mounted.current) {
        stream.getTracks().forEach((track) => track.stop());
        return;
      }
      const active = new MediaRecorder(stream);
      recorder.current = active;
      const chunks: Blob[] = [];
      active.ondataavailable = (event) => {
        if (event.data.size) chunks.push(event.data);
      };
      active.onstop = () => {
        if (timer.current) clearTimeout(timer.current);
        active.stream.getTracks().forEach((track) => track.stop());
        recorder.current = null;
        if (!mounted.current) return;
        const audio = new Blob(chunks, { type: active.mimeType });
        setDraft(audio.size ? audio : null);
        setPhase(audio.size ? "review" : "idle");
      };
      active.start();
      setPhase("recording");
      timer.current = setTimeout(() => {
        if (active.state === "recording") active.stop();
      }, 60_000);
    } catch {
      stream?.getTracks().forEach((track) => track.stop());
      if (!mounted.current) return;
      setError("No se pudo grabar la nota de voz.");
      setPhase("idle");
    }
  }

  return (
    <div className="relative shrink-0">
      <button type="button" disabled={phase === "requesting" || phase === "review"}
        aria-label={phase === "recording" ? "Detener grabación" : "Grabar nota de voz"}
        title={phase === "recording" ? "Detener grabación" : "Grabar nota de voz"}
        className="pressable p-2 rounded-full text-fg-2 hover:bg-fg/5 disabled:opacity-50"
        onClick={() => phase === "recording" ? recorder.current?.stop() : void record()}>
        {phase === "recording" ? <Square className="w-4 h-4 text-ink-rose" aria-hidden="true" />
          : <Mic className="w-4 h-4" aria-hidden="true" />}
      </button>
      {draft && (
        <div className="absolute bottom-full left-0 z-30 mb-3 w-[min(290px,75vw)] rounded-xl bg-surface border border-line p-3 shadow-xl">
          {preview && <audio className="w-full" controls src={preview} aria-label="Escuchar la nota de voz" />}
          <div className="flex justify-end gap-3 pt-2">
            <button type="button" className="text-sm text-fg-2" onClick={() => { setDraft(null); setPreview(""); setPhase("idle"); }}>
              Descartar
            </button>
            <button type="button" className="text-sm font-semibold text-ink-amber" onClick={() => {
              onSend(draft);
              setDraft(null);
              setPreview("");
              setPhase("idle");
            }}>Enviar audio</button>
          </div>
        </div>
      )}
      {error && <span role="alert" className="absolute bottom-full left-0 w-52 rounded-lg p-2 bg-surface text-sm">{error}</span>}
    </div>
  );
}
