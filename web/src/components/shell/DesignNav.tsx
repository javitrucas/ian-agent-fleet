import React, { useEffect, useMemo, useRef, useState } from "react";
import { AppWindow, Bell, Check, ChevronDown, MoreHorizontal, Search } from "lucide-react";
import type { AvatarState, DesignBase, DesignId, DrawerKind, ThemeId } from "../../types";
import { fetchServerLocation } from "../../utils/clientLocation";
import { themesOf, themeMeta } from "../../utils/design";
import type { AppPage } from "../../utils/route";
import { BrowserStatusPill } from "../BrowserStatusPill";
import { ROLE_PROFILES, type AvatarRole } from "../IanFace";
import { usePresence } from "../uiMotion";
import { Mola } from "./Mola";
import { MORE_GROUPS, NAV, POPOUT_IDS, PRIMARY_IDS, isActive, navIcon, navLabel, type NavEntry } from "./navModel";
import type { PopOutId } from "../windows/popout";

const STATE_TEXT: Partial<Record<AvatarState, string>> = {
  working: "Trabajando",
  thinking: "Pensando",
  speaking: "Hablando",
  listening: "Escuchando",
  error: "Algo ha fallado",
};

export interface DesktopNavProps {
  design: Exclude<DesignBase, "teatro">;
  /** Diseño elegido (puede ser una piel): decide qué temas ofrece el selector rápido. */
  designId: DesignId;
  theme: ThemeId;
  page: AppPage;
  openDrawer: DrawerKind | null;
  unread: number;
  leadRole: AvatarRole;
  avatarState: AvatarState;
  onNavigate: (entry: NavEntry) => void;
  onSearch: () => void;
  onSetTheme: (theme: ThemeId) => void;
  /** Escritorio: saca un panel a una ventana flotante (aparece un botón junto a cada entrada de «Más»). */
  onPopOut?: (id: PopOutId) => void;
}

function useNow(everyMs = 30_000): Date {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const id = window.setInterval(() => setNow(new Date()), everyMs);
    return () => window.clearInterval(id);
  }, [everyMs]);
  return now;
}

function useCity(): string {
  const [city, setCity] = useState("");
  useEffect(() => {
    let alive = true;
    void fetchServerLocation().then((loc) => {
      if (alive && loc?.city) setCity(loc.city);
    });
    return () => {
      alive = false;
    };
  }, []);
  return city;
}

const isMac = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent);
export const SEARCH_SHORTCUT = isMac ? "⌘K" : "Ctrl K";

/** Campana de avisos con contador. */
export const BellButton: React.FC<{ unread: number; active: boolean; onClick: () => void; className?: string }> = ({
  unread,
  active,
  onClick,
  className = "",
}) => (
  <button
    type="button"
    onClick={onClick}
    aria-label={unread > 0 ? `Abrir buzón de avisos y recordatorios (${unread} sin leer)` : "Abrir buzón de avisos y recordatorios"}
    aria-pressed={active}
    className={`nav-bell pressable ${active ? "is-active" : ""} ${className}`}
  >
    <Bell className="w-[18px] h-[18px]" aria-hidden="true" />
    {unread > 0 && <span className="nav-badge">{unread > 9 ? "9+" : unread}</span>}
  </button>
);

/** Menú «Más»: lo técnico y lo raro. Se abre a la derecha del dock (Visión) o debajo de la píldora (Juguete). */
const MoreMenu: React.FC<{
  design: Exclude<DesignBase, "teatro">;
  page: AppPage;
  openDrawer: DrawerKind | null;
  unread: number;
  onNavigate: (entry: NavEntry) => void;
  onPopOut?: (id: PopOutId) => void;
}> = ({ design, page, openDrawer, unread, onNavigate, onPopOut }) => {
  const [open, setOpen] = useState(false);
  const presence = usePresence(open, 160);
  const rootRef = useRef<HTMLDivElement | null>(null);
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const menuRef = useRef<HTMLDivElement | null>(null);
  const moreIds = useMemo(() => new Set(MORE_GROUPS.flatMap((g) => g.ids)), []);
  const active = open || (openDrawer !== null && moreIds.has(openDrawer));

  useEffect(() => {
    if (!open) return;
    const onDoc = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setOpen(false);
        triggerRef.current?.focus();
      }
    };
    document.addEventListener("mousedown", onDoc);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDoc);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  // El menú se monta un render después de abrirlo: el foco va al primer elemento cuando ya existe.
  useEffect(() => {
    if (!open || !presence.mounted) return;
    const raf = requestAnimationFrame(() => {
      const menu = menuRef.current;
      if (menu && !menu.contains(document.activeElement)) menu.querySelector<HTMLElement>('[role="menuitem"]')?.focus();
    });
    return () => cancelAnimationFrame(raf);
  }, [open, presence.mounted]);

  const onMenuKey = (e: React.KeyboardEvent) => {
    const items = Array.from(menuRef.current?.querySelectorAll<HTMLElement>('[role="menuitem"]') || []);
    if (!items.length) return;
    const i = items.indexOf(document.activeElement as HTMLElement);
    if (e.key === "ArrowDown" || e.key === "ArrowRight") {
      e.preventDefault();
      items[(i + 1) % items.length].focus();
    } else if (e.key === "ArrowUp" || e.key === "ArrowLeft") {
      e.preventDefault();
      items[(i - 1 + items.length) % items.length].focus();
    } else if (e.key === "Home") {
      e.preventDefault();
      items[0].focus();
    } else if (e.key === "End") {
      e.preventDefault();
      items[items.length - 1].focus();
    }
  };

  return (
    <div ref={rootRef} className="nav-more">
      <button
        ref={triggerRef}
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label="Más vistas"
        aria-current={active ? "true" : undefined}
        className={`nav-item nav-item--more pressable ${active ? "is-active" : ""}`}
      >
        <MoreHorizontal className="nav-item__icon" aria-hidden="true" />
        <span className="nav-item__label">Más</span>
        {unread > 0 && design === "vision" && <span className="nav-badge nav-badge--dot" aria-hidden="true" />}
      </button>
      {presence.mounted && (
        <div
          ref={menuRef}
          role="menu"
          aria-label="Más vistas"
          data-state={presence.state}
          onKeyDown={onMenuKey}
          className="dropdown-panel nav-more__menu glass-dropdown"
        >
          {MORE_GROUPS.map((g) => (
            <div key={g.id} role="group" aria-label={g.label} className="nav-more__group">
              <p className="nav-more__title">{g.label}</p>
              {g.ids.map((id) => {
                const entry = NAV[id];
                const Icon = navIcon(entry, design);
                const on = isActive(entry, page, openDrawer);
                const canPop = onPopOut && (POPOUT_IDS as readonly string[]).includes(id);
                return (
                  <div key={id} className="nav-more__row">
                    <button
                      role="menuitem"
                      type="button"
                      onClick={() => {
                        setOpen(false);
                        onNavigate(entry);
                      }}
                      className={`nav-more__item pressable ${on ? "is-active" : ""}`}
                    >
                      <Icon className="w-4 h-4 shrink-0" aria-hidden="true" />
                      <span className="flex-1 text-left">{navLabel(entry, design)}</span>
                      {id === "notifications" && unread > 0 && <span className="nav-badge nav-badge--inline">{unread > 9 ? "9+" : unread}</span>}
                    </button>
                    {canPop && (
                      <button
                        role="menuitem"
                        type="button"
                        aria-label={`Sacar ${navLabel(entry, design)} a ventana`}
                        title="Sacar a ventana"
                        onClick={() => {
                          setOpen(false);
                          onPopOut(id as PopOutId);
                        }}
                        className="nav-more__pop pressable"
                      >
                        <AppWindow className="w-4 h-4" aria-hidden="true" />
                      </button>
                    )}
                  </div>
                );
              })}
            </div>
          ))}
        </div>
      )}
    </div>
  );
};

/** Cuatro muestras del diseño actual (acceso rápido de tema, estilo Visión). */
const ThemeSwatches: React.FC<{ design: DesignId; theme: ThemeId; onSetTheme: (t: ThemeId) => void }> = ({
  design,
  theme,
  onSetTheme,
}) => (
  <div role="radiogroup" aria-label="Tema de color" className="nav-themes">
    {themesOf(design).map((t) => (
      <button
        key={t.id}
        type="button"
        role="radio"
        aria-checked={t.id === theme}
        aria-label={`Tema ${t.name}`}
        title={t.name}
        onClick={() => onSetTheme(t.id)}
        className={`nav-swatch pressable ${t.id === theme ? "is-on" : ""}`}
        style={{ "--sw-a": t.swatch.canvas, "--sw-b": t.swatch.accent } as React.CSSProperties}
      />
    ))}
  </div>
);

/** Selector rápido de tema (estilo Juguete): un botón con el tema actual y un menú. */
const ThemeMenu: React.FC<{ design: DesignId; theme: ThemeId; onSetTheme: (t: ThemeId) => void }> = ({
  design,
  theme,
  onSetTheme,
}) => {
  const [open, setOpen] = useState(false);
  const presence = usePresence(open, 160);
  const rootRef = useRef<HTMLDivElement | null>(null);
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const meta = themeMeta(design, theme);
  useEffect(() => {
    if (!open) return;
    const onDoc = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setOpen(false);
        triggerRef.current?.focus();
      }
    };
    document.addEventListener("mousedown", onDoc);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDoc);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);
  return (
    <div ref={rootRef} className="nav-theme-menu">
      <button
        ref={triggerRef}
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-label={`Tema: ${meta.name}. Cambiar tema`}
        className="nav-theme-btn pressable"
      >
        <i className="nav-theme-btn__dot" style={{ "--sw-a": meta.swatch.canvas, "--sw-b": meta.swatch.accent } as React.CSSProperties} aria-hidden="true" />
        <span className="nav-theme-btn__name">{meta.name}</span>
        <ChevronDown className="w-3.5 h-3.5 nav-theme-btn__chev" aria-hidden="true" />
      </button>
      {presence.mounted && (
        <ul role="listbox" aria-label="Tema de color" data-state={presence.state} className="dropdown-panel nav-theme-menu__list glass-dropdown">
          {themesOf(design).map((t) => (
            <li key={t.id} role="option" aria-selected={t.id === theme}>
              <button
                type="button"
                onClick={() => {
                  onSetTheme(t.id);
                  setOpen(false);
                  triggerRef.current?.focus();
                }}
                className={`nav-more__item pressable ${t.id === theme ? "is-active" : ""}`}
              >
                <i className="nav-theme-btn__dot" style={{ "--sw-a": t.swatch.canvas, "--sw-b": t.swatch.accent } as React.CSSProperties} aria-hidden="true" />
                <span className="flex-1 text-left">
                  {t.name}
                  <span className="nav-theme-menu__desc">{t.description}</span>
                </span>
                {t.id === theme && <Check className="w-4 h-4" aria-hidden="true" />}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
};

const SearchButton: React.FC<{ onSearch: () => void; label: string }> = ({ onSearch, label }) => (
  <button type="button" onClick={onSearch} aria-label="Buscar o pedir algo" aria-keyshortcuts="Control+K Meta+K" className="nav-search pressable">
    <Search className="w-[17px] h-[17px] shrink-0" aria-hidden="true" />
    <span className="nav-search__label">{label}</span>
    <kbd className="nav-search__kbd">{SEARCH_SHORTCUT}</kbd>
  </button>
);

/** Navegación de escritorio de Visión (dock lateral + píldoras) y de Juguete (píldora de pestañas). */
export const DesktopNav: React.FC<DesktopNavProps> = ({
  design,
  designId,
  theme,
  page,
  openDrawer,
  unread,
  leadRole,
  avatarState,
  onNavigate,
  onSearch,
  onSetTheme,
  onPopOut,
}) => {
  const now = useNow();
  const city = useCity();
  const lead = ROLE_PROFILES[leadRole];
  const stateText = STATE_TEXT[avatarState];
  const date = now.toLocaleDateString("es-ES", { weekday: "short", day: "numeric", month: "short" }).replace(".", "");
  const time = now.toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" });
  const bell = <BellButton unread={unread} active={openDrawer === "notifications"} onClick={() => onNavigate(NAV.notifications)} />;
  const items = PRIMARY_IDS.map((id) => NAV[id]);

  const renderItem = (entry: NavEntry) => {
    const Icon = navIcon(entry, design);
    const on = isActive(entry, page, openDrawer);
    return (
      <button
        key={entry.id}
        type="button"
        onClick={() => onNavigate(entry)}
        aria-current={on ? "page" : undefined}
        className={`nav-item pressable ${on ? "is-active" : ""}`}
      >
        <Icon className="nav-item__icon" aria-hidden="true" />
        <span className="nav-item__label">{navLabel(entry, design)}</span>
      </button>
    );
  };

  if (design === "vision") {
    return (
      <>
        <header className="vz-pill vz-brand glass-pill" aria-label="Ian">
          <Mola role={leadRole} state={avatarState} size={30} mini className="vz-brand__mola" />
          <b translate="no">{lead.name}</b>
          <span className="vz-brand__meta" aria-live="polite">
            {stateText ? stateText : `${date} · ${time}`}
            {!stateText && city ? ` · ${city}` : ""}
          </span>
        </header>

        <div className="vz-pill vz-actions glass-pill">
          <SearchButton onSearch={onSearch} label="Buscar" />
          {bell}
          <BrowserStatusPill />
          <ThemeSwatches design={designId} theme={theme} onSetTheme={onSetTheme} />
        </div>

        <nav aria-label="Páginas" className="vz-dock glass-pill">
          {items.slice(0, 2).map(renderItem)}
          <span className="vz-dock__sep" aria-hidden="true" />
          {items.slice(2, 6).map(renderItem)}
          <span className="vz-dock__sep" aria-hidden="true" />
          {items.slice(6).map(renderItem)}
          <MoreMenu design={design} page={page} openDrawer={openDrawer} unread={unread} onNavigate={onNavigate} onPopOut={onPopOut} />
        </nav>
      </>
    );
  }

  return (
    <header className="jg-top">
      <div className="jg-brand">
        <Mola role={leadRole} state={avatarState} size={36} mini className="jg-brand__mola" />
        <span className="jg-brand__word" translate="no">
          ian
        </span>
        {stateText && (
          <span className="jg-brand__state" aria-live="polite">
            {lead.name !== "Ian" ? `${lead.name} · ` : ""}
            {stateText}
          </span>
        )}
      </div>

      <nav aria-label="Páginas" className="jg-tabs">
        {items.map(renderItem)}
        <MoreMenu design={design} page={page} openDrawer={openDrawer} unread={unread} onNavigate={onNavigate} onPopOut={onPopOut} />
      </nav>

      <div className="jg-actions">
        <BrowserStatusPill />
        <SearchButton onSearch={onSearch} label="Busca o pide algo" />
        {bell}
        <ThemeMenu design={designId} theme={theme} onSetTheme={onSetTheme} />
      </div>
    </header>
  );
};

export default DesktopNav;
