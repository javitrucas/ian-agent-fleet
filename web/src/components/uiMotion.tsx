import React, { useEffect, useRef, useState } from "react";
import { Trash2 } from "lucide-react";

/**
 * Tracks `prefers-reduced-motion: reduce` reactively.
 */
export function useReducedMotion(): boolean {
  const [reduced, setReduced] = useState(() =>
    typeof window !== "undefined" ? window.matchMedia("(prefers-reduced-motion: reduce)").matches : false,
  );

  useEffect(() => {
    const mq = window.matchMedia("(prefers-reduced-motion: reduce)");
    const update = () => setReduced(mq.matches);
    update();
    mq.addEventListener("change", update);
    return () => mq.removeEventListener("change", update);
  }, []);

  return reduced;
}

/**
 * Manages mount + CSS data-state("open" | "closed") so enter and exit
 * transitions remain smooth and interruptible without abrupt unmounting.
 */
export function usePresence(open: boolean, exitMs = 220): { mounted: boolean; state: "open" | "closed" } {
  const [mounted, setMounted] = useState(open);
  const [state, setState] = useState<"open" | "closed">("closed");

  useEffect(() => {
    if (open) {
      setMounted(true);
      let raf2 = 0;
      const raf1 = window.requestAnimationFrame(() => {
        raf2 = window.requestAnimationFrame(() => setState("open"));
      });
      return () => {
        window.cancelAnimationFrame(raf1);
        window.cancelAnimationFrame(raf2);
      };
    }

    setState("closed");
    const timer = window.setTimeout(() => setMounted(false), exitMs);
    return () => window.clearTimeout(timer);
  }, [open, exitMs]);

  return { mounted, state };
}

/**
 * Saves and restores focus to the trigger element when an overlay closes.
 */
function useFocusRestoration(open: boolean, mounted: boolean, containerRef: React.RefObject<HTMLElement | null>) {
  const previousFocusRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    if (open && mounted) {
      if (!previousFocusRef.current) {
        previousFocusRef.current = document.activeElement as HTMLElement | null;
      }
      const raf = window.requestAnimationFrame(() => {
        const el = containerRef.current;
        if (!el) return;
        const firstFocusable = el.querySelector<HTMLElement>(
          'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
        );
        if (firstFocusable) {
          firstFocusable.focus({ preventScroll: true });
        } else {
          el.focus({ preventScroll: true });
        }
      });
      return () => window.cancelAnimationFrame(raf);
    }

    if (!open && previousFocusRef.current && typeof previousFocusRef.current.focus === "function") {
      previousFocusRef.current.focus({ preventScroll: true });
      previousFocusRef.current = null;
    }
  }, [open, mounted, containerRef]);
}

function useEscapeClose(open: boolean, onClose: () => void) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        onClose();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);
}

interface DrawerShellProps {
  open: boolean;
  onClose: () => void;
  labelledBy: string;
  maxWidthClass?: string;
  children: React.ReactNode;
}

export const DrawerShell: React.FC<DrawerShellProps> = ({
  open,
  onClose,
  labelledBy,
  maxWidthClass = "max-w-3xl",
  children,
}) => {
  const { mounted, state } = usePresence(open, 220);
  const panelRef = useRef<HTMLElement | null>(null);

  useFocusRestoration(open, mounted, panelRef);
  useEscapeClose(open, onClose);

  if (!mounted) return null;

  return (
    <aside
      ref={panelRef}
      role="dialog"
      aria-modal="true"
      aria-labelledby={labelledBy}
      tabIndex={-1}
      data-state={state}
      onKeyDown={(e) => {
        if (e.key === "Escape") {
          e.stopPropagation();
          onClose();
        }
      }}
      className={`drawer-panel fixed inset-y-0 right-0 z-40 w-full ${maxWidthClass} glass-drawer flex flex-col shadow-2xl focus:outline-none pt-[env(safe-area-inset-top)] pb-[env(safe-area-inset-bottom)]`}
    >
      {children}
    </aside>
  );
};

interface ModalShellProps {
  open: boolean;
  onClose: () => void;
  labelledBy: string;
  panelClassName: string;
  backdropClassName?: string;
  children: React.ReactNode;
}

export const ModalShell: React.FC<ModalShellProps> = ({
  open,
  onClose,
  labelledBy,
  panelClassName,
  backdropClassName = "bg-black/60 backdrop-blur-sm",
  children,
}) => {
  const { mounted, state } = usePresence(open, 200);
  const panelRef = useRef<HTMLDivElement | null>(null);

  useFocusRestoration(open, mounted, panelRef);
  useEscapeClose(open, onClose);

  if (!mounted) return null;

  return (
    <div
      className={`modal-backdrop fixed inset-0 z-50 flex items-center justify-center p-4 ${backdropClassName} ${
        state === "open" ? "opacity-100" : "opacity-0"
      }`}
      onClick={onClose}
    >
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={labelledBy}
        tabIndex={-1}
        data-state={state}
        onClick={(e) => e.stopPropagation()}
        onKeyDown={(e) => {
          if (e.key === "Escape") {
            e.stopPropagation();
            onClose();
          }
        }}
        className={`modal-panel focus:outline-none ${panelClassName}`}
      >
        {children}
      </div>
    </div>
  );
};

interface ConfirmClearButtonProps {
  onConfirm: () => void;
  variant?: "pill" | "ghost";
  label?: string;
}

/**
 * Two-step inline confirmation for destructive history clearing.
 */
export const ConfirmClearButton: React.FC<ConfirmClearButtonProps> = ({
  onConfirm,
  variant = "ghost",
  label = "Limpiar contexto",
}) => {
  const [armed, setArmed] = useState(false);

  useEffect(() => {
    if (!armed) return;
    const id = window.setTimeout(() => setArmed(false), 3500);
    return () => window.clearTimeout(id);
  }, [armed]);

  const baseClass =
    variant === "pill"
      ? "pressable px-3 py-1.5 rounded-lg border text-xs flex items-center gap-1.5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-400/70"
      : "pressable text-[11px] flex items-center gap-1 px-2 py-0.5 rounded-lg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-400/70";

  if (armed) {
    return (
      <div className="inline-flex items-center gap-1.5">
        <button
          type="button"
          onClick={() => {
            setArmed(false);
            onConfirm();
          }}
          className={`${baseClass} bg-rose-500/25 border-rose-400/50 text-rose-100 font-medium`}
        >
          <Trash2 className="w-3.5 h-3.5" aria-hidden="true" />
          ¿Confirmar borrado?
        </button>
        <button
          type="button"
          onClick={() => setArmed(false)}
          className="pressable text-[11px] px-2 py-1 rounded-lg text-slate-400 hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400/70"
        >
          Cancelar
        </button>
      </div>
    );
  }

  return (
    <button
      type="button"
      onClick={() => setArmed(true)}
      className={
        variant === "pill"
          ? `${baseClass} bg-rose-500/15 border-rose-400/30 text-rose-200 hover:bg-rose-500/25`
          : `${baseClass} text-slate-400 hover:text-rose-300`
      }
      title="Limpiar contexto visible del agente"
    >
      <Trash2 className="w-3.5 h-3.5" aria-hidden="true" /> {label}
    </button>
  );
};
