import React from "react";
import { Wallet } from "lucide-react";
import type { FinancesDashboardResponse } from "../types";
import { DrawerShell } from "./uiMotion";
import { DrawerHeader } from "./ui/kit";
import { FinancesPanel } from "./life/FinancesPanel";

interface FinancesDrawerProps {
  open: boolean;
  loading: boolean;
  data: FinancesDashboardResponse | null;
  selectedMonth: string;
  onChangeMonth: (month: string) => void;
  onRefresh: () => void;
  onClose: () => void;
}

/** Subtítulo del marco: origen de los datos. */
export function financesSubtitle(data: FinancesDashboardResponse | null): string {
  return data?.mode === "mock" ? "Simulador" : "Google Sheets · solo lectura";
}

/** Marco de cajón de Finanzas. Todo el contenido vive en `FinancesPanel` (reutilizable en una ventana). */
export const FinancesDrawer: React.FC<FinancesDrawerProps> = ({ open, onClose, onRefresh, loading, ...panel }) => (
  <DrawerShell open={open} onClose={onClose} labelledBy="finances-drawer-title" maxWidthClass="max-w-5xl">
    <DrawerHeader
      id="finances-drawer-title"
      icon={Wallet}
      tint="emerald"
      title="Finanzas"
      subtitle={financesSubtitle(panel.data)}
      onRefresh={onRefresh}
      refreshing={loading}
      onClose={onClose}
      popout="finances"
    />
    <FinancesPanel loading={loading} {...panel} />
  </DrawerShell>
);
