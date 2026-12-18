import React from "react";
import { Calendar as CalendarIcon } from "lucide-react";
import type { CalendarEventItem, CalendarResponse } from "../types";
import { DrawerShell } from "./uiMotion";
import { DrawerHeader } from "./ui/kit";
import { CalendarPanel, type CalendarViewMode } from "./life/CalendarPanel";

export type { CalendarViewMode };

interface CalendarDrawerProps {
  open: boolean;
  loading: boolean;
  data: CalendarResponse | null;
  viewMode: CalendarViewMode;
  anchorDate: Date;
  onChangeView: (view: CalendarViewMode, nextDate?: Date) => void;
  onClose: () => void;
  onRefresh: () => void;
  onResolveConfirmation: (id: number, approve: boolean, allowOverlap?: boolean) => void;
  onQuickCreateEvent: (payload: {
    title: string;
    start_iso: string;
    end_iso: string;
    description: string;
    calendar_id: string;
  }) => Promise<void>;
  onAskClaudiaDelete: (ev: CalendarEventItem) => void;
}

/** Subtítulo del marco: origen de los datos + zona horaria del calendario. */
export function calendarSubtitle(data: CalendarResponse | null): string {
  const tz = data?.timezone || "Europe/Dublin";
  const zoneCity = tz.split("/").pop()?.replace(/_/g, " ") || tz;
  return `${data?.mode === "mock" ? "Simulador" : "Google Calendar"} · hora de ${zoneCity}`;
}

/** Marco de cajón del Calendario. Todo el contenido vive en `CalendarPanel` (reutilizable en una ventana). */
export const CalendarDrawer: React.FC<CalendarDrawerProps> = ({ open, onClose, onRefresh, loading, ...panel }) => (
  <DrawerShell open={open} onClose={onClose} labelledBy="calendar-drawer-title" maxWidthClass="max-w-5xl">
    <DrawerHeader
      id="calendar-drawer-title"
      icon={CalendarIcon}
      tint="sky"
      title="Calendario"
      subtitle={calendarSubtitle(panel.data)}
      onRefresh={onRefresh}
      refreshing={loading}
      onClose={onClose}
      popout="calendar"
    />
    <CalendarPanel loading={loading} {...panel} />
  </DrawerShell>
);
