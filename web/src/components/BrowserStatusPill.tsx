import React, { useCallback, useEffect, useRef, useState } from "react";
import { Compass, Eye, Loader2, X } from "lucide-react";
import type { BrowserStatus } from "../types/browser";

interface BrowserStatusPillProps {
  authToken?: string;
  /** Polling interval while mounted (ms). Default 8000. */
  pollMs?: number;
  className?: string;
}

/**
 * Tiny pill shown while Elias's headless browser is running: "Elias navegando: <host>",
 * with buttons to view the latest screenshot and to close the browser. Renders nothing when idle.
 */
export function BrowserStatusPill({ authToken, pollMs = 8000, className = "" }: BrowserStatusPillProps) {
  const [status, setStatus] = useState<BrowserStatus | null>(null);
  const [shotUrl, setShotUrl] = useState<string | null>(null);
  const [busy, setBusy] = useState<"shot" | "close" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const shotUrlRef = useRef<string | null>(null);

  const authHeaders = useCallback((): Headers => {
    const headers = new Headers();
    if (authToken) headers.set("Authorization", `Bearer ${authToken}`);
    return headers;
  }, [authToken]);

  const refresh = useCallback(async () => {
    try {
      const res = await fetch("/api/browser/status", { headers: authHeaders() });
      if (!res.ok) {
        setStatus(null);
        return;
      }
      setStatus((await res.json()) as BrowserStatus);
    } catch {
      setStatus(null);
    }
  }, [authHeaders]);

  useEffect(() => {
    void refresh();
    const id = window.setInterval(() => {
      if (document.visibilityState === "visible") void refresh();
    }, Math.max(2000, pollMs));
    return () => window.clearInterval(id);
  }, [refresh, pollMs]);

  const setShot = (url: string | null) => {
    if (shotUrlRef.current) URL.revokeObjectURL(shotUrlRef.current);
    shotUrlRef.current = url;
    setShotUrl(url);
  };

  useEffect(() => () => {
    if (shotUrlRef.current) URL.revokeObjectURL(shotUrlRef.current);
  }, []);

  const viewScreenshot = async () => {
    setBusy("shot");
    setError(null);
    try {
      const res = await fetch("/api/browser/screenshot", { headers: authHeaders() });
      if (!res.ok) throw new Error(res.status === 404 ? "Aún no hay captura." : `Error ${res.status}`);
      setShot(URL.createObjectURL(await res.blob()));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  };

  const closeBrowser = async () => {
    setBusy("close");
    setError(null);
    try {
      const headers = authHeaders();
      headers.set("Content-Type", "application/json");
      const res = await fetch("/api/browser/close", { method: "POST", headers, body: "{}" });
      if (!res.ok) throw new Error(`Error ${res.status}`);
      setShot(null);
      await refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  };

  if (!status || !status.running) return null;

  const host = status.current_host || "abriendo…";
  const label = status.awaiting_user ? `Elias espera tu pago: ${host}` : `Elias navegando: ${host}`;

  return (
    <div className={`relative inline-flex ${className}`}>
      <div
        role="status"
        aria-live="polite"
        title={status.current_url || status.memory_note}
        className={`flex items-center gap-1.5 rounded-full border pl-2.5 pr-1 py-1 text-[11px] font-medium backdrop-blur ${
          status.awaiting_user
            ? "border-amber-400/40 bg-amber-500/10 text-amber-200"
            : "border-sky-400/30 bg-sky-500/10 text-sky-200"
        }`}
      >
        <Compass className={`w-3.5 h-3.5 ${status.awaiting_user ? "" : "animate-pulse"}`} aria-hidden="true" />
        <span className="max-w-[220px] truncate">{label}</span>
        <button
          type="button"
          onClick={() => void viewScreenshot()}
          disabled={busy !== null}
          aria-label="Ver captura del navegador"
          className="pressable p-1 rounded-full hover:bg-white/10 disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-400/70"
        >
          {busy === "shot" ? (
            <Loader2 className="w-3.5 h-3.5 animate-spin" aria-hidden="true" />
          ) : (
            <Eye className="w-3.5 h-3.5" aria-hidden="true" />
          )}
        </button>
        <button
          type="button"
          onClick={() => void closeBrowser()}
          disabled={busy !== null}
          aria-label="Cerrar navegador"
          className="pressable p-1 rounded-full hover:bg-white/10 disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-400/70"
        >
          {busy === "close" ? (
            <Loader2 className="w-3.5 h-3.5 animate-spin" aria-hidden="true" />
          ) : (
            <X className="w-3.5 h-3.5" aria-hidden="true" />
          )}
        </button>
      </div>

      {error && (
        <div role="alert" className="absolute top-full mt-1 right-0 whitespace-nowrap text-[10px] text-rose-300">
          {error}
        </div>
      )}

      {shotUrl && (
        <div
          role="dialog"
          aria-label="Captura del navegador de Elias"
          className="absolute top-full right-0 mt-2 z-50 w-[min(560px,90vw)] rounded-xl border border-white/15 bg-slate-950/95 p-2 shadow-2xl"
        >
          <div className="flex items-center justify-between gap-2 px-1 pb-1.5">
            <a
              href={status.current_url}
              target="_blank"
              rel="noopener noreferrer"
              className="truncate text-[11px] text-sky-300 hover:underline"
            >
              {status.current_url}
            </a>
            <button
              type="button"
              onClick={() => setShot(null)}
              aria-label="Cerrar captura"
              className="pressable p-1 rounded-lg text-slate-400 hover:text-white hover:bg-white/5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75"
            >
              <X className="w-3.5 h-3.5" aria-hidden="true" />
            </button>
          </div>
          <img src={shotUrl} alt="Última captura del navegador" className="w-full h-auto rounded-lg border border-white/10" />
        </div>
      )}
    </div>
  );
}

export default BrowserStatusPill;
