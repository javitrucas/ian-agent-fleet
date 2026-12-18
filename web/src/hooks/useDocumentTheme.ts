import { useEffect, useState } from "react";
import type { ColorScheme } from "../types";

const el = () => document.documentElement;

function readScheme(): ColorScheme {
  return typeof document !== "undefined" && el().dataset.scheme === "light" ? "light" : "dark";
}

function readKey(): string {
  if (typeof document === "undefined") return "teatro:dark";
  const d = el().dataset;
  return `${d.design || "teatro"}:${d.theme || "dark"}`;
}

/**
 * Esquema de color efectivo (`<html data-scheme="light | dark">`), siempre limpio.
 * Ojo: dos temas pueden compartir esquema (Alba y Crema son «light»). Quien lea colores de CSS
 * (gráficas, canvas) debe depender de `useDocumentThemeKey()`, que cambia con cada tema.
 */
export function useDocumentTheme(): ColorScheme {
  const [scheme, setScheme] = useState<ColorScheme>(readScheme);

  useEffect(() => {
    const sync = () => setScheme(readScheme());
    sync();
    const obs = new MutationObserver(sync);
    obs.observe(el(), { attributes: true, attributeFilter: ["data-scheme"] });
    return () => obs.disconnect();
  }, []);

  return scheme;
}

/** Clave `diseño:tema` activa: cambia en cuanto cambia cualquier tema, aunque el esquema sea el mismo. */
export function useDocumentThemeKey(): string {
  const [key, setKey] = useState<string>(readKey);

  useEffect(() => {
    const sync = () => setKey(readKey());
    sync();
    const obs = new MutationObserver(sync);
    obs.observe(el(), { attributes: true, attributeFilter: ["data-design", "data-theme"] });
    return () => obs.disconnect();
  }, []);

  return key;
}
