import React, { useEffect, useMemo, useState } from "react";
import type { CalendarEventItem } from "../../types";

interface Suggestion {
  label: string;
  prompt: string;
}

function hhmm(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "" : d.toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" });
}

/** Builds 3–5 chips from the time of day and what's left of today's agenda. */
export function buildSuggestions(now: Date, events: CalendarEventItem[]): Suggestion[] {
  const h = now.getHours();
  const out: Suggestion[] = [];
  const upcoming = events
    .filter((e) => e.start && e.start.length > 10 && new Date(e.start).getTime() > now.getTime())
    .sort((a, b) => a.start.localeCompare(b.start));
  const next = upcoming[0];

  if (h >= 5 && h < 12) {
    out.push({ label: "Briefing de hoy", prompt: "Hazme el briefing de hoy: agenda, tiempo y lo importante." });
    out.push({ label: "¿Qué tengo hoy?", prompt: "¿Qué tengo hoy en agenda?" });
    out.push({ label: "Entreno de hoy", prompt: "¿Qué entreno me toca hoy y cómo he recuperado?" });
  } else if (h >= 12 && h < 17) {
    out.push({ label: "Lo que queda hoy", prompt: "¿Qué me queda hoy en agenda?" });
    out.push({ label: "Apuntar un gasto", prompt: "Apunta un gasto: " });
    out.push({ label: "Gastos del mes", prompt: "Resumen de gastos del mes" });
  } else if (h >= 17 && h < 22) {
    out.push({ label: "Resumen del día", prompt: "Hazme un resumen de mi día: qué hice, gastos y pendientes." });
    out.push({ label: "Plan de mañana", prompt: "¿Qué tengo mañana? Ayúdame a planificarlo." });
    out.push({ label: "Repaso de francés", prompt: "Hagamos un repaso rápido de flashcards con Mr. Che." });
  } else {
    out.push({ label: "Plan de mañana", prompt: "¿Qué tengo mañana?" });
    out.push({ label: "Algo para dormir", prompt: "Ponme música tranquila para dormir." });
  }

  if (next) {
    const at = hhmm(next.start);
    out.unshift({
      label: `Prepárame «${next.title.slice(0, 28)}»${at ? ` · ${at}` : ""}`,
      prompt: `Prepárame para «${next.title}»${at ? ` de las ${at}` : ""}: qué necesito, notas relacionadas y cuánto tardo en llegar.`,
    });
  } else if (events.length === 0 && h >= 5 && h < 20) {
    out.push({ label: "Día libre: ¿qué hago?", prompt: "Hoy no tengo nada en agenda. ¿Qué me propones hacer?" });
  }
  out.push({ label: "Últimas notas", prompt: "Últimas notas del vault" });
  return out.slice(0, 5);
}

interface SuggestionChipsProps {
  onPick: (prompt: string) => void;
}

export const SuggestionChips: React.FC<SuggestionChipsProps> = ({ onPick }) => {
  const [events, setEvents] = useState<CalendarEventItem[]>([]);

  useEffect(() => {
    const ctrl = new AbortController();
    fetch("/api/calendar?days=1&max_results=20", { signal: ctrl.signal })
      .then((r) => (r.ok ? r.json() : null))
      .then((data) => {
        const today = new Date().toDateString();
        const evs: CalendarEventItem[] = Array.isArray(data?.events) ? data.events : [];
        setEvents(evs.filter((e) => e.start && new Date(e.start).toDateString() === today));
      })
      .catch(() => undefined);
    return () => ctrl.abort();
  }, []);

  const chips = useMemo(() => buildSuggestions(new Date(), events), [events]);

  return (
    <div className="flex flex-wrap items-center justify-center gap-2">
      {chips.map((c) => (
        <button
          key={c.label}
          type="button"
          onClick={() => onPick(c.prompt)}
          className="pressable glass-pill px-3.5 py-2 rounded-full text-xs text-slate-300 hover:text-white hover:border-amber-400/40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75"
        >
          {c.label}
        </button>
      ))}
    </div>
  );
};
