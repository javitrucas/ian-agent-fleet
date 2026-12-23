import { baseOf } from "../../utils/design";
import type React from "react";
import {
  Activity,
  Bell,
  Bot,
  CalendarDays,
  Clock,
  HeartPulse,
  MessageSquare,
  NotebookPen,
  Settings as SettingsIcon,
  SlidersHorizontal,
  Smile,
  Sun,
  Wallet,
  Wrench,
} from "lucide-react";
import type { DesignId, DrawerKind } from "../../types";
import type { AppPage } from "../../utils/route";

type Icon = React.ComponentType<{ className?: string; "aria-hidden"?: boolean | "true" | "false" }>;
type Drawer = Exclude<DrawerKind, null>;

/** Un destino de navegación: una página (hash) o un cajón. */
export type NavTarget = { kind: "page"; page: AppPage } | { kind: "drawer"; drawer: Drawer };

export interface NavEntry {
  id: string;
  target: NavTarget;
  icon: Icon;
  /** Etiqueta por diseño (teatro cae a `label`). */
  label: string;
  labels?: Partial<Record<DesignId, string>>;
}

export const NAV: Record<string, NavEntry> = {
  chat: { id: "chat", target: { kind: "page", page: "chat" }, icon: MessageSquare, label: "Chat", labels: { vision: "Escena", juguete: "Chat" } },
  agents: { id: "agents", target: { kind: "page", page: "agents" }, icon: Bot, label: "Agentes" },
  life: { id: "life", target: { kind: "page", page: "life" }, icon: HeartPulse, label: "Vida", labels: { vision: "Hoy", juguete: "Hoy" } },
  calendar: { id: "calendar", target: { kind: "drawer", drawer: "calendar" }, icon: CalendarDays, label: "Calendario", labels: { juguete: "Agenda" } },
  notes: { id: "notes", target: { kind: "page", page: "notes" }, icon: NotebookPen, label: "Notas" },
  finances: { id: "finances", target: { kind: "drawer", drawer: "finances" }, icon: Wallet, label: "Finanzas", labels: { juguete: "Dinero" } },
  system: { id: "system", target: { kind: "page", page: "system" }, icon: SlidersHorizontal, label: "Sistema" },
  schedules: { id: "schedules", target: { kind: "drawer", drawer: "schedules" }, icon: Clock, label: "Tareas programadas" },
  workshop: { id: "workshop", target: { kind: "drawer", drawer: "workshop" }, icon: Wrench, label: "Taller de Valencia" },
  backend: { id: "backend", target: { kind: "drawer", drawer: "backend" }, icon: Activity, label: "Sistema y costes" },
  settings: { id: "settings", target: { kind: "drawer", drawer: "settings" }, icon: SettingsIcon, label: "Configuración" },
  notifications: { id: "notifications", target: { kind: "drawer", drawer: "notifications" }, icon: Bell, label: "Avisos y recordatorios", labels: { vision: "Avisos", juguete: "Avisos" } },
};

export const SCENE_ICON: Record<string, Icon> = { vision: Smile, juguete: MessageSquare, teatro: MessageSquare };
export const TODAY_ICON: Icon = Sun;

export function navLabel(entry: NavEntry, design: DesignId): string {
  return entry.labels?.[baseOf(design)] ?? entry.label;
}

export function navIcon(entry: NavEntry, design: DesignId): Icon {
  if (entry.id === "chat" && design === "vision") return Smile;
  if (entry.id === "life" && design !== "teatro") return Sun;
  return entry.icon;
}

/** Lo importante a un toque (dock / píldora superior / barra móvil). */
export const PRIMARY_IDS = ["chat", "agents", "life", "calendar", "notes", "finances", "system"] as const;

/** «Más»: lo técnico y lo raro, agrupado como el menú de vistas de siempre. */
export const MORE_GROUPS: ReadonlyArray<{ id: string; label: string; ids: ReadonlyArray<string> }> = [
  { id: "app", label: "Ian por dentro", ids: ["schedules", "workshop", "backend", "settings"] },
  { id: "inbox", label: "Avisos", ids: ["notifications"] },
];

/** Qué paneles se pueden sacar a una ventana flotante (mismo id que en `NAV` y que `PopOutId`). */
export const POPOUT_IDS = ["calendar", "finances", "notes", "notifications", "schedules", "workshop", "backend", "settings", "system"] as const;

/** Grupos del menú de vistas del diseño Teatro (cabecera clásica). */
export const TEATRO_MENU_GROUPS: ReadonlyArray<{ id: string; label: string; ids: ReadonlyArray<string> }> = [
  { id: "personal", label: "Personal", ids: ["calendar", "finances"] },
  { id: "app", label: "Ian por dentro", ids: ["schedules", "workshop", "backend", "settings"] },
];

/** Barra móvil: 4 destinos a un toque + «Más». */
export const MOBILE_PRIMARY_IDS = ["chat", "agents", "life", "notes"] as const;

/** Todo lo que cuelga de «Más» en el móvil: lo que no está en la barra. */
export const MOBILE_MORE_GROUPS: ReadonlyArray<{ id: string; label: string; ids: ReadonlyArray<string> }> = [
  { id: "pages", label: "Páginas", ids: ["system"] },
  { id: "personal", label: "Personal", ids: ["calendar", "finances"] },
  { id: "app", label: "Ian por dentro", ids: ["schedules", "workshop", "backend", "settings"] },
  { id: "inbox", label: "Avisos", ids: ["notifications"] },
];

export function isActive(entry: NavEntry, page: AppPage, openDrawer: DrawerKind | null): boolean {
  if (entry.target.kind === "drawer") return openDrawer === entry.target.drawer;
  return openDrawer === null && page === entry.target.page;
}
