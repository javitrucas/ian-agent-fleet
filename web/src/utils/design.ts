/**
 * Catálogo de diseños y temas de la web, y helpers para aplicarlos.
 *
 * Contrato (docs/rediseno-vision-juguete.md): el diseño y el tema se guardan en el servidor
 * (`/api/settings`) y se reflejan en `<html>` con tres atributos:
 *   data-design = teatro | vision | juguete (la estructura: maquetación y componentes)
 *   data-skin   = aero | dorfic (opcional: piel sobre la estructura de Juguete; ver SKIN_BASE)
 *   data-theme  = el tema dentro de ese diseño (dark, light, alba, medianoche…)
 *   data-scheme = light | dark (esquema de color efectivo; lo que antes era data-theme="light")
 *
 * Este mapa debe coincidir con `_DESIGN_THEMES` de `src/interfaces/web_api.py` y con el script
 * en línea de `web/index.html` (que aplica la caché antes del primer pintado).
 */
import type { ColorScheme, DesignBase, DesignId, SkinId, ThemeId } from "../types";

export interface ThemeMeta {
  id: ThemeId;
  name: string;
  /** Una frase corta: cómo se siente. */
  description: string;
  scheme: ColorScheme;
  /** Valor de `<meta name="theme-color">` (barra del navegador / PWA). */
  themeColor: string;
  /** Colores para dibujar muestras y miniaturas sin depender del tema activo. */
  swatch: { canvas: string; surface: string; ink: string; accent: string; accent2: string };
}

export interface DesignMeta {
  id: DesignId;
  name: string;
  description: string;
  themes: ThemeMeta[];
}

export const DESIGNS: DesignMeta[] = [
  {
    id: "teatro",
    name: "Teatro",
    description: "Terciopelo y luz íntima: los agentes en escena.",
    themes: [
      {
        id: "dark",
        name: "Terciopelo",
        description: "Escena oscura con luz ámbar.",
        scheme: "dark",
        themeColor: "#100f14",
        swatch: { canvas: "#100f14", surface: "#18161e", ink: "#f6f1e7", accent: "#e89b48", accent2: "#df6c4f" },
      },
      {
        id: "light",
        name: "Alabastro",
        description: "Sala clara, porcelana y ámbar.",
        scheme: "light",
        themeColor: "#f7f4ee",
        swatch: { canvas: "#f7f4ee", surface: "#fffcf6", ink: "#1c1917", accent: "#c27422", accent2: "#c25338" },
      },
    ],
  },
  {
    id: "vision",
    name: "Visión",
    description: "Cristal translúcido sobre un campo de luz.",
    themes: [
      {
        id: "alba",
        name: "Alba",
        description: "Perla clara con luz cálida.",
        scheme: "light",
        themeColor: "#eceef5",
        swatch: { canvas: "#e7e6f1", surface: "#ffffff", ink: "#14141d", accent: "#2f46d8", accent2: "#f0a23a" },
      },
      {
        id: "medianoche",
        name: "Medianoche",
        description: "Tinta índigo donde las luces brillan.",
        scheme: "dark",
        themeColor: "#0a0c18",
        swatch: { canvas: "#0a0c18", surface: "#23263f", ink: "#f4f5fb", accent: "#a8bbff", accent2: "#ffb445" },
      },
      {
        id: "aurora",
        name: "Aurora",
        description: "Amanecer coral, cálido y redondeado.",
        scheme: "light",
        themeColor: "#fdeee4",
        swatch: { canvas: "#fbe2d6", surface: "#fffaf6", ink: "#2b1719", accent: "#bd3c2a", accent2: "#f59a2b" },
      },
      {
        id: "salvia",
        name: "Salvia",
        description: "Piedra y verde mineral, con serif.",
        scheme: "light",
        themeColor: "#b3c7b6",
        swatch: { canvas: "#c4d3c4", surface: "#f4f9f1", ink: "#0f2219", accent: "#1d4a37", accent2: "#d9a53d" },
      },
    ],
  },
  {
    id: "juguete",
    name: "Juguete",
    description: "Teselas cálidas, redondas y divertidas.",
    themes: [
      {
        id: "crema",
        name: "Crema",
        description: "Papel cálido y tinta marrón.",
        scheme: "light",
        themeColor: "#f7f0e0",
        swatch: { canvas: "#f7f0e0", surface: "#fefbf6", ink: "#2b1b0d", accent: "#f29b1d", accent2: "#6d47b8" },
      },
      {
        id: "tinta",
        name: "Tinta",
        description: "Noche violeta con amarillo vivo.",
        scheme: "dark",
        themeColor: "#0d0d19",
        swatch: { canvas: "#0d0d19", surface: "#191928", ink: "#f1f1f8", accent: "#fab72a", accent2: "#ff809d" },
      },
      {
        id: "caramelo",
        name: "Caramelo",
        description: "Rosa dulce con ciruela y limón.",
        scheme: "light",
        themeColor: "#ffdddf",
        swatch: { canvas: "#ffdddf", surface: "#fff6f6", ink: "#3b092f", accent: "#f8c20d", accent2: "#561047" },
      },
      {
        id: "mono",
        name: "Mono",
        description: "Blanco y negro con un toque naranja.",
        scheme: "light",
        themeColor: "#e9e9e9",
        swatch: { canvas: "#e9e9e9", surface: "#fcfcfc", ink: "#090909", accent: "#ff621a", accent2: "#090909" },
      },
    ],
  },
  {
    id: "aero",
    name: "Aero",
    description: "Cristal, gel y burbujas, como en 2007.",
    themes: [
      {
        id: "pradera",
        name: "Pradera",
        description: "Cielo azul, hierba y ventanas de cristal.",
        scheme: "light",
        themeColor: "#2f7fd0",
        swatch: { canvas: "#4aa3ea", surface: "#f6fbff", ink: "#0a2a43", accent: "#1f74be", accent2: "#7ed321" },
      },
      {
        id: "boreal",
        name: "Boreal",
        description: "Aurora verde y cristal negro.",
        scheme: "dark",
        themeColor: "#04202b",
        swatch: { canvas: "#043b48", surface: "#0a2833", ink: "#eefcff", accent: "#35d6c3", accent2: "#b6f04a" },
      },
      {
        id: "arrecife",
        name: "Arrecife",
        description: "Peces de colores bajo la línea del agua.",
        scheme: "light",
        themeColor: "#1c86d8",
        swatch: { canvas: "#22b4e8", surface: "#f5fdff", ink: "#05303f", accent: "#0e7199", accent2: "#ff7a1a" },
      },
      {
        id: "abisal",
        name: "Abisal",
        description: "Arrecife de noche, con medusas y un betta.",
        scheme: "dark",
        themeColor: "#03102a",
        swatch: { canvas: "#052a5c", surface: "#08203f", ink: "#ecf7ff", accent: "#4cc9ff", accent2: "#ff7fd8" },
      },
    ],
  },
  {
    id: "dorfic",
    name: "DORFic",
    description: "Blanco, acero y naranja: futuro de oficina.",
    themes: [
      {
        id: "estudio",
        name: "Estudio",
        description: "Plástico blanco con circuitos naranjas.",
        scheme: "light",
        themeColor: "#eef0f2",
        swatch: { canvas: "#e8ebee", surface: "#ffffff", ink: "#1f2327", accent: "#ff8a00", accent2: "#8d959d" },
      },
      {
        id: "acero",
        name: "Acero",
        description: "Grafito cepillado y naranja encendido.",
        scheme: "dark",
        themeColor: "#1b1d20",
        swatch: { canvas: "#191b1e", surface: "#2a2d31", ink: "#f5f5f3", accent: "#ff8a00", accent2: "#8d959d" },
      },
    ],
  },
];

/** Diseños que son una piel sobre la estructura de otro. */
const SKIN_BASE: Record<SkinId, DesignBase> = { aero: "juguete", dorfic: "juguete" };

export function isSkinId(v: unknown): v is SkinId {
  return v === "aero" || v === "dorfic";
}

/** Estructura que usa un diseño (la suya, salvo en las pieles). */
export function baseOf(design: DesignId): DesignBase {
  return isSkinId(design) ? SKIN_BASE[design] : design;
}

export const DEFAULT_DESIGN: DesignId = "teatro";
export const DEFAULT_THEME: ThemeId = "dark";

export const DESIGN_IDS: DesignId[] = DESIGNS.map((d) => d.id);

export function isDesignId(v: unknown): v is DesignId {
  return typeof v === "string" && DESIGNS.some((d) => d.id === v);
}

export function isThemeId(v: unknown): v is ThemeId {
  return typeof v === "string" && DESIGNS.some((d) => d.themes.some((t) => t.id === v));
}

export function designMeta(design: DesignId): DesignMeta {
  return DESIGNS.find((d) => d.id === design) ?? DESIGNS[0];
}

export function themesOf(design: DesignId): ThemeMeta[] {
  return designMeta(design).themes;
}

/** Diseño + tema válidos: un diseño desconocido cae a teatro; un tema ajeno, al primero del diseño. */
export function resolveAppearance(design: unknown, theme: unknown): { design: DesignId; theme: ThemeId } {
  const d = isDesignId(design) ? design : DEFAULT_DESIGN;
  const themes = themesOf(d);
  const t = themes.find((x) => x.id === theme) ?? themes[0];
  return { design: d, theme: t.id };
}

export function themeMeta(design: DesignId, theme: ThemeId): ThemeMeta {
  const r = resolveAppearance(design, theme);
  return themesOf(r.design).find((t) => t.id === r.theme) ?? themesOf(r.design)[0];
}

export function schemeOf(design: DesignId, theme: ThemeId): ColorScheme {
  return themeMeta(design, theme).scheme;
}

// ── Caché local: se aplica antes del primer render (script de index.html) ────────────────────────

export const APPEARANCE_CACHE_KEY = "ian_appearance";

export function readCachedAppearance(): { design: DesignId; theme: ThemeId } | null {
  try {
    const raw = window.localStorage.getItem(APPEARANCE_CACHE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as { design?: unknown; theme?: unknown };
    if (!isDesignId(parsed.design) || !isThemeId(parsed.theme)) return null;
    return resolveAppearance(parsed.design, parsed.theme);
  } catch {
    return null;
  }
}

export function cacheAppearance(design: DesignId, theme: ThemeId): void {
  try {
    window.localStorage.setItem(APPEARANCE_CACHE_KEY, JSON.stringify({ design, theme }));
  } catch {
    // almacenamiento no disponible: no pasa nada
  }
}

/** Aplica diseño y tema a `<html>` (atributos + `theme-color`) y los cachea. */
export function applyAppearance(design: unknown, theme: unknown): { design: DesignId; theme: ThemeId; scheme: ColorScheme } {
  const r = resolveAppearance(design, theme);
  const meta = themeMeta(r.design, r.theme);
  const el = document.documentElement;
  el.setAttribute("data-design", baseOf(r.design));
  if (isSkinId(r.design)) el.setAttribute("data-skin", r.design);
  else el.removeAttribute("data-skin");
  el.setAttribute("data-theme", r.theme);
  el.setAttribute("data-scheme", meta.scheme);
  const tag = document.querySelector<HTMLMetaElement>('meta[name="theme-color"]');
  if (tag) tag.content = meta.themeColor;
  cacheAppearance(r.design, r.theme);
  return { ...r, scheme: meta.scheme };
}

/** Valor actual de una variable CSS del tema (para canvas, gráficas, mermaid…). */
export function readCssVar(name: string, fallback: string): string {
  if (typeof document === "undefined") return fallback;
  const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return v || fallback;
}

/** `#rrggbb` + opacidad → `rgba(...)` (para miniaturas y muestras). */
export function hexAlpha(hex: string, alpha: number): string {
  const m = /^#([0-9a-f]{6})$/i.exec(hex.trim());
  if (!m) return hex;
  const n = parseInt(m[1], 16);
  return `rgba(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}, ${alpha})`;
}

/**
 * Tema al que pasar cuando se cambia de diseño: conserva el esquema (claro/oscuro) si el nuevo
 * diseño tiene un tema así; si no, el primero.
 */
export function themeForDesignSwitch(next: DesignId, current: ThemeId, currentDesign: DesignId): ThemeId {
  const themes = themesOf(next);
  if (themes.some((t) => t.id === current)) return current;
  const scheme = schemeOf(currentDesign, current);
  return (themes.find((t) => t.scheme === scheme) ?? themes[0]).id;
}
