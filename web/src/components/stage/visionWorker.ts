interface Pending<R> { resolve: (result: R) => void; reject: (reason: Error) => void }

/** Lado de la página: reduce la imagen, se la pasa a un worker de `serveModel` y espera su respuesta. */
export class VisionWorker<R> {
  private worker: Worker | null = null;
  private pending = new Map<number, Pending<R>>();
  private nextId = 0;
  private canvas: HTMLCanvasElement | null = null;

  constructor(private spawn: () => Worker, private side: number) {}

  /** `null` si la fuente aún no tiene imagen. */
  async run(source: HTMLVideoElement | HTMLImageElement): Promise<{ result: R; aspect: number } | null> {
    const [w, h] = source instanceof HTMLVideoElement
      ? [source.videoWidth, source.videoHeight] : [source.naturalWidth, source.naturalHeight];
    if (!w || !h) return null;
    const fit = Math.min(1, this.side / Math.max(w, h));
    // Se reduce en un canvas: Safari no respeta bien las opciones de tamaño de createImageBitmap.
    const canvas = (this.canvas ??= document.createElement("canvas"));
    const [cw, ch] = [Math.max(1, Math.round(w * fit)), Math.max(1, Math.round(h * fit))];
    if (canvas.width !== cw) canvas.width = cw;
    if (canvas.height !== ch) canvas.height = ch;
    canvas.getContext("2d")?.drawImage(source, 0, 0, cw, ch);
    const image = await createImageBitmap(canvas);
    const result = await new Promise<R>((resolve, reject) => {
      const id = ++this.nextId;
      this.pending.set(id, { resolve, reject });
      this.start().postMessage({ id, image }, [image]);
    });
    return { result, aspect: w / h };
  }

  stop(reason = "Detenido.") {
    this.worker?.terminate();
    this.worker = null;
    for (const { reject } of this.pending.values()) reject(new Error(reason));
    this.pending.clear();
  }

  private start(): Worker {
    if (this.worker) return this.worker;
    const worker = this.spawn();
    worker.onmessage = ({ data }: MessageEvent<{ id: number; result: R; error?: string }>) => {
      if (data.error) return this.stop(data.error);
      this.pending.get(data.id)?.resolve(data.result);
      this.pending.delete(data.id);
    };
    worker.onerror = () => this.stop("El modelo de visión no ha podido arrancar.");
    this.worker = worker;
    return worker;
  }
}
