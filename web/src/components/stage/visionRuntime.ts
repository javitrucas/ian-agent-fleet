import loaderUrl from "@mediapipe/tasks-vision/wasm/vision_wasm_module_internal.js?url";
import binaryUrl from "@mediapipe/tasks-vision/wasm/vision_wasm_module_internal.wasm?url";

/** Lado del worker, común a todos los modelos. Fuera del hilo principal: ejecutarlos ahí cortaría la voz de la llamada. */
const absolute = (path: string) => new URL(path, self.location.origin).href;
const FILES = { wasmLoaderPath: absolute(loaderUrl), wasmBinaryPath: absolute(binaryUrl) };

interface Setup {
  baseOptions: { modelAssetPath: string; delegate: "CPU" };
  runningMode: "VIDEO";
}

const scope = self as unknown as {
  onmessage: ((event: MessageEvent<{ id: number; image: ImageBitmap }>) => void) | null;
  postMessage(message: unknown): void;
};

/**
 * `create` arranca el modelo y `run` lo pasa por una imagen. Siempre en CPU: con modelos tan pequeños arranca en
 * décimas en vez de segundos, va igual de rápido y se comporta igual en Chromium, Safari y Firefox.
 */
export function serveModel<M, R>(
  model: string,
  create: (files: typeof FILES, setup: Setup) => Promise<M>,
  run: (model: M, image: ImageBitmap, stamp: number) => R,
): void {
  const start = async () => create(FILES, { baseOptions: { modelAssetPath: absolute(model), delegate: "CPU" }, runningMode: "VIDEO" });
  const ready = start();
  ready.catch(() => undefined); // el fallo se cuenta al pedir la primera imagen
  let lastStamp = 0;

  scope.onmessage = async ({ data: { id, image } }) => {
    try {
      const loaded = await ready;
      // Las marcas de tiempo tienen que crecer siempre, también entre imágenes distintas.
      lastStamp = Math.max(lastStamp + 1, performance.now());
      scope.postMessage({ id, result: run(loaded, image, lastStamp) });
    } catch (error) {
      scope.postMessage({ id, error: String(error) });
    } finally {
      image.close();
    }
  };
}
