import { useEffect, useState } from "react";
import type { AgentActivity } from "./activityTypes";

/**
 * Actividad (14 días) de cada agente de la flota, para las tarjetas de la lista: llamadas ✓/✗ de hoy,
 * coste, % de error y sparkline. Una petición por agente; se refresca cada 30 s con la pestaña visible.
 */
export function useFleetStats(ids: string[]): { stats: Map<string, AgentActivity>; loaded: boolean } {
  const [stats, setStats] = useState<Map<string, AgentActivity>>(new Map());
  const [loaded, setLoaded] = useState(false);
  const key = ids.join("|");

  useEffect(() => {
    if (!ids.length) return;
    let alive = true;
    const load = async () => {
      const entries = await Promise.all(
        ids.map(async (id) => {
          try {
            const r = await fetch(`/api/agents/${encodeURIComponent(id)}/activity?days=14`);
            return r.ok ? ([id, (await r.json()) as AgentActivity] as const) : null;
          } catch {
            return null;
          }
        }),
      );
      if (!alive) return;
      setStats((prev) => {
        const next = new Map(prev);
        for (const e of entries) if (e) next.set(e[0], e[1]);
        return next;
      });
      setLoaded(true);
    };
    load();
    const t = window.setInterval(() => {
      if (document.visibilityState === "visible") load();
    }, 30000);
    return () => {
      alive = false;
      window.clearInterval(t);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);

  return { stats, loaded };
}
