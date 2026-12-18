import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, apiGet } from "./api";

export interface Resource<T> {
  data: T | null;
  /** Último error (los datos anteriores se conservan: un fallo de red no vacía la pantalla). */
  error: ApiError | null;
  /** Primera carga sin datos todavía (esqueleto). */
  loading: boolean;
  /** Hay una petición en vuelo (también las periódicas). */
  refreshing: boolean;
  refresh: () => Promise<void>;
  /** El servicio no existe en este servidor (HTTP 503). */
  unavailable: boolean;
}

/**
 * Carga `url` y la repite cada `intervalMs` mientras la pestaña esté visible. Cambiar `url`
 * recarga; las respuestas viejas nunca pisan a las nuevas. `url = null` lo deja en pausa.
 */
export function useResource<T>(url: string | null, intervalMs = 0): Resource<T> {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const seq = useRef(0);
  const ctrl = useRef<AbortController | null>(null);
  const urlRef = useRef(url);
  urlRef.current = url;

  const load = useCallback(async () => {
    const target = urlRef.current;
    if (!target) return;
    ctrl.current?.abort();
    const c = new AbortController();
    ctrl.current = c;
    const mine = ++seq.current;
    setRefreshing(true);
    try {
      const res = await apiGet<T>(target, c.signal);
      if (mine !== seq.current) return;
      setData(res);
      setError(null);
    } catch (err) {
      if ((err as { name?: string }).name === "AbortError" || mine !== seq.current) return;
      setError(err instanceof ApiError ? err : new ApiError("No se pudo cargar.", 0));
    } finally {
      if (mine === seq.current) setRefreshing(false);
    }
  }, []);

  useEffect(() => {
    if (!url) return;
    setData(null);
    setError(null);
    void load();
    return () => {
      seq.current++;
      ctrl.current?.abort();
    };
  }, [url, load]);

  useEffect(() => {
    if (!url || !intervalMs) return;
    const tick = () => {
      if (document.visibilityState === "visible") void load();
    };
    const id = window.setInterval(tick, intervalMs);
    document.addEventListener("visibilitychange", tick);
    return () => {
      window.clearInterval(id);
      document.removeEventListener("visibilitychange", tick);
    };
  }, [url, intervalMs, load]);

  return {
    data,
    error,
    loading: data === null && error === null,
    refreshing,
    refresh: load,
    unavailable: error?.status === 503,
  };
}
