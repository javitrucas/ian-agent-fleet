import { useEffect, useState } from "react";
import type { ColorScheme, DesignId, ThemeId } from "../../types";
import { isDesignId } from "../../utils/design";

export function readDesign(): DesignId {
  if (typeof document === "undefined") return "teatro";
  const d = document.documentElement.dataset.design;
  return isDesignId(d) ? d : "teatro";
}

/** Diseño activo (`<html data-design>`): cambia en cuanto se aplica otro. */
export function useDesign(): DesignId {
  const [design, setDesign] = useState<DesignId>(readDesign);
  useEffect(() => {
    const sync = () => setDesign(readDesign());
    sync();
    const obs = new MutationObserver(sync);
    obs.observe(document.documentElement, { attributes: true, attributeFilter: ["data-design"] });
    return () => obs.disconnect();
  }, []);
  return design;
}

/** Diseño, tema y esquema activos, para selectores rápidos. */
export function useAppearanceAttrs(): { design: DesignId; theme: ThemeId; scheme: ColorScheme } {
  const read = () => {
    const el = document.documentElement.dataset;
    return {
      design: readDesign(),
      theme: (el.theme || "dark") as ThemeId,
      scheme: (el.scheme === "light" ? "light" : "dark") as ColorScheme,
    };
  };
  const [v, setV] = useState(read);
  useEffect(() => {
    const sync = () => {
      const n = read();
      setV((cur) => (cur.design === n.design && cur.theme === n.theme && cur.scheme === n.scheme ? cur : n));
    };
    sync();
    const obs = new MutationObserver(sync);
    obs.observe(document.documentElement, { attributes: true, attributeFilter: ["data-design", "data-theme", "data-scheme"] });
    return () => obs.disconnect();
  }, []);
  return v;
}
