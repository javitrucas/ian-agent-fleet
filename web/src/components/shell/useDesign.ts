import { useEffect, useState } from "react";
import type { ColorScheme, DesignBase, DesignId, SkinId, ThemeId } from "../../types";
import { isSkinId } from "../../utils/design";

export function readDesign(): DesignBase {
  if (typeof document === "undefined") return "teatro";
  const d = document.documentElement.dataset.design;
  return d === "vision" || d === "juguete" ? d : "teatro";
}

/** Piel activa (`<html data-skin>`): Aero o DORFic; `null` en los demás diseños. */
export function readSkin(): SkinId | null {
  const s = typeof document !== "undefined" ? document.documentElement.dataset.skin : undefined;
  return isSkinId(s) ? s : null;
}

/** Estructura activa (`<html data-design>`; las pieles usan la de su base): cambia en cuanto se aplica otro. */
export function useDesign(): DesignBase {
  const [design, setDesign] = useState<DesignBase>(readDesign);
  useEffect(() => {
    const sync = () => setDesign(readDesign());
    sync();
    const obs = new MutationObserver(sync);
    obs.observe(document.documentElement, { attributes: true, attributeFilter: ["data-design"] });
    return () => obs.disconnect();
  }, []);
  return design;
}

/** Estructura, diseño elegido (`designId`, incluye pieles), tema y esquema activos. */
export function useAppearanceAttrs(): { design: DesignBase; designId: DesignId; skin: SkinId | null; theme: ThemeId; scheme: ColorScheme } {
  const read = () => {
    const el = document.documentElement.dataset;
    return {
      design: readDesign(),
      designId: readSkin() ?? readDesign(),
      skin: readSkin(),
      theme: (el.theme || "dark") as ThemeId,
      scheme: (el.scheme === "light" ? "light" : "dark") as ColorScheme,
    };
  };
  const [v, setV] = useState(read);
  useEffect(() => {
    const sync = () => {
      const n = read();
      setV((cur) => (cur.designId === n.designId && cur.theme === n.theme && cur.scheme === n.scheme ? cur : n));
    };
    sync();
    const obs = new MutationObserver(sync);
    obs.observe(document.documentElement, { attributes: true, attributeFilter: ["data-design", "data-skin", "data-theme", "data-scheme"] });
    return () => obs.disconnect();
  }, []);
  return v;
}
