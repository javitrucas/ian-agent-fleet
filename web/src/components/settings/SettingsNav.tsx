import React, { useEffect, useRef } from "react";

export interface SettingsNavItem<T extends string> {
  id: T;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
  /** Una línea que explica qué hay dentro (solo se ve en la columna lateral). */
  hint?: string;
  /** Color de la sección (amber, sky, emerald, rose, indigo): lo usa Juguete para teñir el icono. */
  tone?: string;
}

/**
 * Navegación de Configuración: pestañas con flechas (roving tabindex). En Teatro y en móvil es una
 * fila desplazable; en Visión y Juguete, a partir de 768 px, pasa a columna lateral (area.drawers.css).
 */
export function SettingsNav<T extends string>({
  items,
  value,
  onChange,
  label,
}: {
  items: ReadonlyArray<SettingsNavItem<T>>;
  value: T;
  onChange: (id: T) => void;
  label: string;
}) {
  const ref = useRef<HTMLDivElement | null>(null);

  // En la fila desplazable, la pestaña activa siempre queda a la vista.
  useEffect(() => {
    const el = ref.current?.querySelector<HTMLElement>('[role="tab"][aria-selected="true"]');
    el?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }, [value]);

  const onKeyDown = (e: React.KeyboardEvent) => {
    const keys = ["ArrowRight", "ArrowDown", "ArrowLeft", "ArrowUp", "Home", "End"];
    if (!keys.includes(e.key)) return;
    const buttons = Array.from(ref.current?.querySelectorAll<HTMLButtonElement>('[role="tab"]') ?? []);
    if (!buttons.length) return;
    const i = buttons.findIndex((b) => b === document.activeElement);
    let next = i;
    if (e.key === "Home") next = 0;
    else if (e.key === "End") next = buttons.length - 1;
    else next = (i + (e.key === "ArrowRight" || e.key === "ArrowDown" ? 1 : -1) + buttons.length) % buttons.length;
    e.preventDefault();
    buttons[next].focus();
    buttons[next].click();
  };

  return (
    <div className="cfg-nav-wrap shrink-0">
      <div
        ref={ref}
        role="tablist"
        aria-label={label}
        aria-orientation="horizontal"
        onKeyDown={onKeyDown}
        className="cfg-nav flex items-center gap-1 overflow-x-auto px-4 sm:px-6 py-2.5 border-b border-line [scrollbar-width:none] [&::-webkit-scrollbar]:hidden"
      >
        {items.map((it) => {
          const on = it.id === value;
          const Icon = it.icon;
          return (
            <button
              key={it.id}
              id={`cfg-tab-${it.id}`}
              type="button"
              role="tab"
              aria-selected={on}
              aria-controls="cfg-tabpanel"
              tabIndex={on ? 0 : -1}
              onClick={() => onChange(it.id)}
              className={`pressable cfg-nav__item shrink-0 inline-flex items-center gap-2 min-h-[40px] px-2.5 rounded-xl border text-[13px] font-medium whitespace-nowrap transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70 ${
                on ? "bg-accent/18 text-fg border-accent/35" : "text-fg-2 hover:text-fg border-transparent hover:bg-fg/[0.05]"
              }`}
            >
              <span className="cfg-nav__icon inline-flex items-center justify-center" data-tone={it.tone}>
                <Icon className="w-4 h-4" aria-hidden="true" />
              </span>
              <span className="cfg-nav__text min-w-0 text-left">
                <span className="cfg-nav__label block">{it.label}</span>
                {it.hint && <span className="cfg-nav__hint hidden text-[11.5px] font-normal text-fg-3 leading-snug">{it.hint}</span>}
              </span>
            </button>
          );
        })}
      </div>
    </div>
  );
}
