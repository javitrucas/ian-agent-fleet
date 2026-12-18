import React, { createContext, useContext } from "react";
import { AppWindow } from "lucide-react";
import { useInWindow, useWindows } from "./WindowProvider";

/** Quién sabe sacar un panel a ventana (lo provee `App`, que conoce los datos de cada panel). */
export type PopOutId =
  | "calendar"
  | "finances"
  | "notes"
  | "notifications"
  | "schedules"
  | "workshop"
  | "backend"
  | "settings"
  | "system"
  | "agent";

export type PopOutHandler = (id: PopOutId, arg?: string) => void;

const PopoutContext = createContext<PopOutHandler | null>(null);
export const PopoutProvider = PopoutContext.Provider;
export const usePopout = (): PopOutHandler | null => useContext(PopoutContext);

/** «Sacar a ventana»: solo en escritorio y solo fuera de una ventana. */
export const PopoutButton: React.FC<{ id: PopOutId; arg?: string; className?: string; label?: string; variant?: "icon" | "text" }> = ({
  id,
  arg,
  className = "",
  label = "Sacar a ventana",
  variant = "icon",
}) => {
  const popOut = usePopout();
  const { enabled } = useWindows();
  const inWindow = useInWindow();
  if (!popOut || !enabled || inWindow) return null;
  return (
    <button
      type="button"
      onClick={() => popOut(id, arg)}
      aria-label={label}
      title={label}
      data-popout={id}
      className={`popout-btn pressable inline-flex items-center justify-center transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70 ${
        variant === "text"
          ? "popout-btn--text gap-1.5 rounded-xl px-3 min-h-[36px] text-xs border border-line text-fg-2 hover:text-fg hover:bg-fg/[0.06]"
          : "ui-icon-btn min-w-[40px] min-h-[40px] rounded-xl text-fg-2 hover:text-fg hover:bg-fg/[0.06]"
      } ${className}`}
    >
      <AppWindow className="w-4 h-4" aria-hidden="true" />
      {variant === "text" && <span>{label}</span>}
    </button>
  );
};
