import type { VisualArtifactItem } from "../types";

/** Hueco del PNG dentro de `html` (igual que PNG_SLOT en src/core/artifacts.py): la imagen viaja una sola vez. */
const PNG_SLOT = "{{ian:png_b64}}";

const loads = new Map<string, Promise<VisualArtifactItem>>();

/** Trae el artefacto completo que el historial dejó fuera por peso. Se pide una vez; si falla, se puede reintentar. */
export function loadDeferredArtifact(url: string): Promise<VisualArtifactItem> {
  let load = loads.get(url);
  if (!load) {
    load = fetch(url).then(async (res) => {
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const art: VisualArtifactItem = await res.json();
      return art.png_b64 ? { ...art, html: art.html.split(PNG_SLOT).join(art.png_b64) } : art;
    });
    load.catch(() => loads.delete(url));
    loads.set(url, load);
  }
  return load;
}
