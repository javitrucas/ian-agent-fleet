/**
 * Live Call audio engine using Web Audio API + 550ms PCM pre-roll ring buffer
 * and 16 kHz mono WAV encoding for reliable cross-browser Gemini STT.
 */

export interface LiveCallCallbacks {
  onMeter: (level: number, thresholdLevel: number, bins: Uint8Array) => void;
  onSpeechState: (speaking: boolean, elapsedSec: number) => void;
  onTurnCaptured: (wavBlob: Blob, durationSec: number) => void;
  onMicReady: (label: string) => void;
  onError: (message: string) => void;
}

function writeAscii(view: DataView, offset: number, text: string): void {
  for (let i = 0; i < text.length; i++) {
    view.setUint8(offset + i, text.charCodeAt(i));
  }
}

/**
 * Downsample Float32 PCM chunks to 16 kHz 16-bit mono WAV.
 * Universal MIME `audio/wav` avoids WebM/Opus header issues on sliced turns.
 */
export function encodePcmChunksToWav16k(chunks: Float32Array[], sourceSampleRate: number): Blob {
  let totalSamples = 0;
  for (const c of chunks) totalSamples += c.length;

  const targetRate = 16000;
  const ratio = Math.max(1, sourceSampleRate / targetRate);
  const outLength = Math.max(1, Math.floor(totalSamples / ratio));

  const merged = new Float32Array(totalSamples);
  let pos = 0;
  for (const c of chunks) {
    merged.set(c, pos);
    pos += c.length;
  }

  const buffer = new ArrayBuffer(44 + outLength * 2);
  const view = new DataView(buffer);

  writeAscii(view, 0, "RIFF");
  view.setUint32(4, 36 + outLength * 2, true);
  writeAscii(view, 8, "WAVE");
  writeAscii(view, 12, "fmt ");
  view.setUint32(16, 16, true); // PCM chunk size
  view.setUint16(20, 1, true); // AudioFormat = PCM
  view.setUint16(22, 1, true); // Mono
  view.setUint32(24, targetRate, true);
  view.setUint32(28, targetRate * 2, true); // ByteRate
  view.setUint16(32, 2, true); // BlockAlign
  view.setUint16(34, 16, true); // BitsPerSample
  writeAscii(view, 36, "data");
  view.setUint32(40, outLength * 2, true);

  let offset = 44;
  for (let i = 0; i < outLength; i++) {
    const startIdx = Math.floor(i * ratio);
    const endIdx = Math.min(totalSamples, Math.floor((i + 1) * ratio));
    let acc = 0;
    let count = 0;
    for (let j = startIdx; j < endIdx; j++) {
      acc += merged[j];
      count++;
    }
    const sample = count > 0 ? acc / count : merged[Math.min(startIdx, totalSamples - 1)] || 0;
    const clamped = Math.max(-1, Math.min(1, sample));
    view.setInt16(offset, clamped < 0 ? clamped * 0x8000 : clamped * 0x7fff, true);
    offset += 2;
  }

  return new Blob([buffer], { type: "audio/wav" });
}

export function playSoftCallChime(ctx: AudioContext | null, kind: "connect" | "send" | "hangup"): void {
  if (!ctx || ctx.state === "closed") return;
  try {
    const now = ctx.currentTime;
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = "sine";
    if (kind === "connect") {
      osc.frequency.setValueAtTime(520, now);
      osc.frequency.exponentialRampToValueAtTime(760, now + 0.11);
    } else if (kind === "send") {
      osc.frequency.setValueAtTime(660, now);
      osc.frequency.exponentialRampToValueAtTime(880, now + 0.08);
    } else {
      osc.frequency.setValueAtTime(480, now);
      osc.frequency.exponentialRampToValueAtTime(300, now + 0.14);
    }
    gain.gain.setValueAtTime(0.001, now);
    gain.gain.exponentialRampToValueAtTime(0.035, now + 0.02);
    gain.gain.exponentialRampToValueAtTime(0.0001, now + 0.15);
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start(now);
    osc.stop(now + 0.16);
  } catch {
    // Non-fatal visual/audio polish
  }
}

export class LiveCallController {
  private callbacks: LiveCallCallbacks;
  private stream: MediaStream | null = null;
  private audioCtx: AudioContext | null = null;
  private analyser: AnalyserNode | null = null;
  private processor: ScriptProcessorNode | null = null;
  private muteGain: GainNode | null = null;
  private rafId = 0;

  private active = false;
  private paused = false;
  private resumeCooldownUntil = 0;

  // Dynamic VAD state
  private calibratedUntil = 0;
  private noiseSamples: number[] = [];
  private speechThreshold = 0.015;
  private capturing = false;
  private speechStartedAt = 0;
  private lastVoiceAt = 0;

  private preRollChunks: Float32Array[] = [];
  private preRollMaxChunks = 14; // ~600ms at 2048 samples / 48kHz
  private captureChunks: Float32Array[] = [];

  constructor(callbacks: LiveCallCallbacks) {
    this.callbacks = callbacks;
  }

  async start(): Promise<void> {
    if (this.active) return;

    const stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
      },
    });

    const tracks = stream.getAudioTracks();
    const micLabel = tracks[0]?.label || "Micrófono del sistema";

    let audioCtx: AudioContext;
    try {
      audioCtx = new AudioContext();
      if (audioCtx.state === "suspended") {
        await audioCtx.resume();
      }
    } catch (err) {
      // Don't leave the microphone open if audio processing can't start.
      stream.getTracks().forEach((t) => t.stop());
      throw err;
    }

    const source = audioCtx.createMediaStreamSource(stream);
    const analyser = audioCtx.createAnalyser();
    analyser.fftSize = 256;
    analyser.smoothingTimeConstant = 0.65;

    // ScriptProcessor connected via 0-gain sink guarantees continuous PCM callbacks across all browsers
    const processor = audioCtx.createScriptProcessor(2048, 1, 1);
    const muteGain = audioCtx.createGain();
    muteGain.gain.value = 0;

    source.connect(analyser);
    analyser.connect(processor);
    processor.connect(muteGain);
    muteGain.connect(audioCtx.destination);

    this.stream = stream;
    this.audioCtx = audioCtx;
    this.analyser = analyser;
    this.processor = processor;
    this.muteGain = muteGain;
    this.active = true;
    this.paused = false;
    this.capturing = false;
    this.noiseSamples = [];
    this.calibratedUntil = performance.now() + 350;
    this.speechThreshold = 0.015;
    this.preRollChunks = [];
    this.captureChunks = [];

    const chunkMs = (2048 / audioCtx.sampleRate) * 1000;
    this.preRollMaxChunks = Math.max(8, Math.round(550 / chunkMs));

    processor.onaudioprocess = (ev) => {
      if (!this.active) return;
      const now = performance.now();
      if (this.paused || now < this.resumeCooldownUntil) {
        return;
      }

      const input = ev.inputBuffer.getChannelData(0);
      const copy = new Float32Array(input.length);
      copy.set(input);

      let sumSq = 0;
      for (let i = 0; i < copy.length; i++) {
        sumSq += copy[i] * copy[i];
      }
      const rms = Math.sqrt(sumSq / copy.length);

      // Calibrate ambient noise during initial 350ms
      if (now < this.calibratedUntil) {
        this.noiseSamples.push(rms);
        if (this.noiseSamples.length >= 3) {
          const avg = this.noiseSamples.reduce((a, b) => a + b, 0) / this.noiseSamples.length;
          this.speechThreshold = Math.max(0.011, Math.min(0.032, avg * 2.5 + 0.007));
        }
      }

      if (!this.capturing) {
        this.preRollChunks.push(copy);
        if (this.preRollChunks.length > this.preRollMaxChunks) {
          this.preRollChunks.shift();
        }
        if (rms > this.speechThreshold && now >= this.calibratedUntil) {
          this.capturing = true;
          this.speechStartedAt = now;
          this.lastVoiceAt = now;
          this.captureChunks = [...this.preRollChunks, copy];
          this.preRollChunks = [];
          this.callbacks.onSpeechState(true, 0);
        }
      } else {
        this.captureChunks.push(copy);
        if (rms > this.speechThreshold * 0.8) {
          this.lastVoiceAt = now;
        }

        const speechDurMs = now - this.speechStartedAt;
        const silentMs = now - this.lastVoiceAt;
        this.callbacks.onSpeechState(true, Math.max(0.1, speechDurMs / 1000));

        if (silentMs >= 1150 || speechDurMs >= 25000) {
          this.finishCapturedSegment();
        }
      }
    };

    const timeData = new Uint8Array(analyser.fftSize);
    const freqData = new Uint8Array(analyser.frequencyBinCount);

    const meterTick = () => {
      if (!this.active || !this.analyser) return;
      this.analyser.getByteTimeDomainData(timeData);
      this.analyser.getByteFrequencyData(freqData);
      let sumSq = 0;
      for (let i = 0; i < timeData.length; i++) {
        const norm = (timeData[i] - 128) / 128;
        sumSq += norm * norm;
      }
      const rms = Math.sqrt(sumSq / timeData.length);
      const level = Math.min(1, rms * 8);
      const thrNorm = Math.min(1, this.speechThreshold * 8);
      this.callbacks.onMeter(level, thrNorm, freqData);
      this.rafId = window.requestAnimationFrame(meterTick);
    };

    this.rafId = window.requestAnimationFrame(meterTick);
    playSoftCallChime(audioCtx, "connect");
    this.callbacks.onMicReady(micLabel);
  }

  setPaused(paused: boolean): void {
    const wasPaused = this.paused;
    this.paused = paused;
    if (paused) {
      this.capturing = false;
      this.captureChunks = [];
      this.preRollChunks = [];
      this.callbacks.onSpeechState(false, 0);
    } else if (wasPaused && !paused) {
      // Brief echo-guard window after TTS playback ends
      this.resumeCooldownUntil = performance.now() + 260;
      this.preRollChunks = [];
    }
  }

  flushNow(): void {
    if (!this.active || !this.capturing) return;
    this.finishCapturedSegment(true);
  }

  discardCurrent(): void {
    this.capturing = false;
    this.captureChunks = [];
    this.preRollChunks = [];
    this.callbacks.onSpeechState(false, 0);
  }

  private finishCapturedSegment(force = false): void {
    const chunks = this.captureChunks;
    const durationSec = Math.max(0.1, (this.lastVoiceAt - this.speechStartedAt) / 1000);
    this.capturing = false;
    this.captureChunks = [];
    this.callbacks.onSpeechState(false, 0);

    if (!force && durationSec < 0.28) {
      return;
    }
    if (!this.audioCtx || chunks.length === 0) return;
    playSoftCallChime(this.audioCtx, "send");
    const wavBlob = encodePcmChunksToWav16k(chunks, this.audioCtx.sampleRate);
    this.callbacks.onTurnCaptured(wavBlob, Number(durationSec.toFixed(1)));
  }

  stop(): void {
    this.active = false;
    this.capturing = false;
    this.captureChunks = [];
    this.preRollChunks = [];
    if (this.rafId) {
      window.cancelAnimationFrame(this.rafId);
      this.rafId = 0;
    }
    if (this.processor) {
      this.processor.onaudioprocess = null;
      try {
        this.processor.disconnect();
      } catch {
        // ignore
      }
      this.processor = null;
    }
    if (this.muteGain) {
      try {
        this.muteGain.disconnect();
      } catch {
        // ignore
      }
      this.muteGain = null;
    }
    if (this.analyser) {
      try {
        this.analyser.disconnect();
      } catch {
        // ignore
      }
      this.analyser = null;
    }
    if (this.stream) {
      this.stream.getTracks().forEach((t) => t.stop());
      this.stream = null;
    }
    if (this.audioCtx) {
      playSoftCallChime(this.audioCtx, "hangup");
      const ctx = this.audioCtx;
      this.audioCtx = null;
      window.setTimeout(() => ctx.close().catch(() => {}), 180);
    }
  }
}
