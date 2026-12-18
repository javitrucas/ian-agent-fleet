import type React from "react";

export interface WinRect {
  x: number;
  y: number;
  w: number;
  h: number;
}

type WinIcon = React.ComponentType<{ className?: string; "aria-hidden"?: boolean | "true" | "false" }>;

/** Lo que pide quien abre una ventana. `render`/`actions` se vuelven a llamar en cada render de la capa: no quedan obsoletos. */
export interface WindowSpec {
  id: string;
  title: string;
  icon?: WinIcon;
  /** Contenido (un panel reutilizable). Se evalúa en cada render de `WindowLayer`: usa closures al día. */
  render: () => React.ReactNode;
  /** Botones extra de la barra de título (p. ej. «Actualizar»). */
  actions?: () => React.ReactNode;
  defaultRect?: Partial<WinRect>;
  minSize?: { w: number; h: number };
}

export interface WinState extends WindowSpec {
  rect: WinRect;
  minimized: boolean;
  closing: boolean;
  openedAt: number;
  minimizedAt: number;
}

export interface WindowsApi {
  /** `true` en escritorio (≥ 1024 px): ahí existen las ventanas. En móvil siguen los cajones. */
  enabled: boolean;
  /** Orden de apilado: la última está encima. */
  windows: WinState[];
  focusedId: string | null;
  snap: boolean;
  setSnap: (v: boolean) => void;
  /** Abre (o enfoca si ya existe). Devuelve `false` si no hay ventanas (móvil) o si se pide cerrar otra antes. */
  openWindow: (spec: WindowSpec) => boolean;
  closeWindow: (id: string) => void;
  focusWindow: (id: string) => void;
  minimize: (id: string) => void;
  restore: (id: string) => void;
  isOpen: (id: string) => boolean;
  cycle: (dir: 1 | -1) => void;
  /** Pulsar fuera de las ventanas: ninguna queda «enfocada» (se atenúan las barras de título). */
  blurAll: () => void;
  /** Interno: confirma la posición/tamaño tras mover o redimensionar. */
  commitRect: (id: string, rect: WinRect) => void;
  /** Interno: cierra la ventana (ya animada) y la quita del estado. */
  removeWindow: (id: string) => void;
  /** Hay más de 5 y ninguna minimizada: se pregunta cuál cerrar. */
  pending: WindowSpec | null;
  resolvePending: (closeId: string | null) => void;
  /** Mensaje para lectores de pantalla. */
  announcement: string;
}
