import React, { useEffect, useRef, useState } from "react";
import { AlertTriangle, Check, Loader2, RefreshCw, WifiOff } from "lucide-react";
import { Button } from "../ui/kit";
import { errorText } from "./api";
import type { ApiError } from "./api";

type Icon = React.ComponentType<{ className?: string }>;

/** Esqueleto de carga: N filas grises que respiran (se quedan quietas con reduced-motion). */
export const SkeletonRows: React.FC<{ rows?: number; label?: string }> = ({ rows = 3, label = "Cargando" }) => (
  <div className="sys-skel" role="status" aria-busy="true" aria-label={label}>
    {Array.from({ length: rows }, (_, i) => (
      <div key={i} className="sys-skel__row" style={{ animationDelay: `${i * 90}ms` }}>
        <span className="sys-skel__dot" />
        <span className="sys-skel__lines">
          <span style={{ width: `${62 - i * 9}%` }} />
          <span style={{ width: `${38 + (i % 2) * 14}%` }} />
        </span>
      </div>
    ))}
  </div>
);

/** Error recuperable: dice qué falló y deja reintentar; si hay datos viejos se muestran debajo. */
export const ErrorNotice: React.FC<{ error: ApiError | Error | string; onRetry?: () => void; compact?: boolean }> = ({
  error,
  onRetry,
  compact,
}) => {
  const offline = typeof error !== "string" && "status" in error && error.status === 0;
  const Ico = offline ? WifiOff : AlertTriangle;
  return (
    <div className={`sys-notice sys-notice--error ${compact ? "sys-notice--compact" : ""}`} role="alert">
      <Ico className="w-4 h-4 shrink-0" aria-hidden="true" />
      <p className="min-w-0 flex-1">{typeof error === "string" ? error : errorText(error)}</p>
      {onRetry && (
        <Button size="sm" variant="secondary" icon={RefreshCw} onClick={onRetry}>
          Reintentar
        </Button>
      )}
    </div>
  );
};

/** Mensaje de resultado de una acción (aviso vivo, se puede cerrar y se apaga solo). */
export const ActionStatus: React.FC<{ message: { tone: "ok" | "error"; text: string } | null; onDismiss: () => void }> = ({ message, onDismiss }) => {
  useEffect(() => {
    if (!message || message.tone === "error") return;
    const id = window.setTimeout(onDismiss, 9000);
    return () => window.clearTimeout(id);
  }, [message, onDismiss]);
  return (
    <div role="status" aria-live="polite" className="sys-status-slot">
      {message && (
        <div className={`sys-notice ${message.tone === "ok" ? "sys-notice--ok" : "sys-notice--error"}`}>
          {message.tone === "ok" ? <Check className="w-4 h-4 shrink-0" aria-hidden="true" /> : <AlertTriangle className="w-4 h-4 shrink-0" aria-hidden="true" />}
          <p className="min-w-0 flex-1 break-words">{message.text}</p>
          <button type="button" className="sys-notice__x pressable" onClick={onDismiss} aria-label="Descartar mensaje">
            Entendido
          </button>
        </div>
      )}
    </div>
  );
};

export type Tone = "neutral" | "ok" | "warn" | "bad" | "info";
export const Chip: React.FC<{ tone?: Tone; icon?: Icon; children: React.ReactNode; title?: string; mono?: boolean }> = ({
  tone = "neutral",
  icon: Ico,
  children,
  title,
  mono,
}) => (
  <span className={`sys-chip sys-chip--${tone} ${mono ? "font-mono-tabular" : ""}`} title={title}>
    {Ico && <Ico className="w-3 h-3" aria-hidden="true" />}
    {children}
  </span>
);

/** Estado vacío cuidado: icono, frase, pista y (opcional) una acción. */
export const Empty: React.FC<{ icon: Icon; title: string; hint?: string; action?: React.ReactNode }> = ({ icon: Ico, title, hint, action }) => (
  <div className="sys-empty">
    <span className="sys-empty__icon" aria-hidden="true">
      <Ico className="w-6 h-6" />
    </span>
    <p className="sys-empty__title">{title}</p>
    {hint && <p className="sys-empty__hint">{hint}</p>}
    {action}
  </div>
);

export const Stat: React.FC<{ label: string; value: React.ReactNode; hint?: string; tone?: Tone }> = ({ label, value, hint, tone = "neutral" }) => (
  <div className={`sys-stat sys-stat--${tone}`}>
    <span className="sys-stat__value font-mono-tabular">{value}</span>
    <span className="sys-stat__label">{label}</span>
    {hint && <span className="sys-stat__hint">{hint}</span>}
  </div>
);

/**
 * Botón con confirmación ligera en línea: el primer toque pregunta («¿Deshacer?»), el segundo lo hace.
 * Se vuelve a plegar solo a los 7 s. El foco cae en «No» para que Intro dos veces no cometa un error.
 */
export const ConfirmButton: React.FC<{
  label: string;
  question: string;
  confirmLabel: string;
  onConfirm: () => Promise<void> | void;
  icon?: Icon;
  variant?: "primary" | "secondary" | "ghost" | "danger";
  disabled?: boolean;
  ariaLabel?: string;
}> = ({ label, question, confirmLabel, onConfirm, icon, variant = "secondary", disabled, ariaLabel }) => {
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const noRef = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    if (!asking) return;
    noRef.current?.focus();
    const id = window.setTimeout(() => setAsking(false), 7000);
    return () => window.clearTimeout(id);
  }, [asking]);

  const run = async () => {
    setBusy(true);
    try {
      await onConfirm();
    } finally {
      setBusy(false);
      setAsking(false);
    }
  };

  if (!asking) {
    return (
      <Button size="sm" variant={variant} icon={icon} disabled={disabled || busy} onClick={() => setAsking(true)} aria-label={ariaLabel ?? label}>
        {busy ? <Loader2 className="w-3.5 h-3.5 animate-spin" aria-hidden="true" /> : null}
        {label}
      </Button>
    );
  }
  return (
    <span
      className="sys-ask"
      role="group"
      aria-label={question}
      onKeyDown={(e) => {
        if (e.key === "Escape") {
          e.stopPropagation();
          setAsking(false);
        }
      }}
    >
      <span className="sys-ask__q">{question}</span>
      <Button size="sm" variant="danger" onClick={() => void run()} disabled={busy}>
        {busy && <Loader2 className="w-3.5 h-3.5 animate-spin" aria-hidden="true" />}
        {confirmLabel}
      </Button>
      <button ref={noRef} type="button" className="sys-ask__no pressable" onClick={() => setAsking(false)}>
        No
      </button>
    </span>
  );
};
