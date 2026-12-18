import React, { useEffect, useState } from "react";
import { Bot, CalendarDays, HeartPulse, LayoutGrid, MessageSquare, NotebookPen, Search, SlidersHorizontal, X } from "lucide-react";
import type { DesignId, DrawerKind } from "../types";
import type { AppPage } from "../utils/route";
import { MOBILE_MORE_GROUPS, MOBILE_PRIMARY_IDS, NAV, isActive, navIcon, navLabel, type NavEntry } from "./shell/navModel";

export interface MobileMenuGroup {
  id: string;
  label: string;
  items: ReadonlyArray<{ id: string; label: string; icon: React.ComponentType<{ className?: string }> }>;
}

interface MobileTabBarProps {
  page: AppPage;
  openDrawer: DrawerKind | null;
  groups: ReadonlyArray<MobileMenuGroup>;
  design?: DesignId;
  unread?: number;
  onPage: (page: AppPage) => void;
  onDrawer: (kind: NonNullable<DrawerKind>) => void;
  onSearch?: () => void;
}

/**
 * Phone navigation. Teatro: the classic iPhone-style bar (Chat · Notas · Vida · Calendario · Más).
 * Visión / Juguete: their own bar (Escena|Chat · Agentes · Hoy · Notas · Más) and a «Más» sheet that
 * launches EVERYTHING else (Sistema, Calendario, Finanzas, cajones técnicos y avisos).
 * Sits above the home indicator (safe-area-inset-bottom). Drawers cover it while open.
 */
export const MobileTabBar: React.FC<MobileTabBarProps> = ({
  page,
  openDrawer,
  groups,
  design = "teatro",
  unread = 0,
  onPage,
  onDrawer,
  onSearch,
}) => {
  const [moreOpen, setMoreOpen] = useState(false);
  const modern = design !== "teatro";

  useEffect(() => {
    if (!moreOpen) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setMoreOpen(false);
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [moreOpen]);

  const noOverlay = openDrawer === null && !moreOpen;

  // ── Teatro (clásico) ───────────────────────────────────────────────────────────────────────
  const moreActiveClassic = moreOpen || page === "agents" || (openDrawer !== null && openDrawer !== "calendar");
  const classicTabs = [
    { key: "chat", label: "Chat", icon: MessageSquare, active: page === "chat" && noOverlay },
    { key: "notes", label: "Notas", icon: NotebookPen, active: page === "notes" && noOverlay },
    { key: "life", label: "Vida", icon: HeartPulse, active: page === "life" && noOverlay },
    { key: "calendar", label: "Calendario", icon: CalendarDays, active: openDrawer === "calendar" && !moreOpen },
    { key: "more", label: "Más", icon: LayoutGrid, active: moreActiveClassic && !(openDrawer === "calendar") },
  ] as const;

  const pressClassic = (key: (typeof classicTabs)[number]["key"]) => {
    if (key === "more") {
      setMoreOpen((v) => !v);
      return;
    }
    setMoreOpen(false);
    if (key === "calendar") onDrawer("calendar");
    else onPage(key);
  };

  const classicSheetGroups = [
    { id: "pages", label: "Páginas", items: [{ id: "page:agents", label: "Agentes", icon: Bot }, { id: "page:system", label: "Sistema", icon: SlidersHorizontal }] },
    ...groups.map((g) => ({ ...g, items: g.items.filter((it) => it.id !== "calendar") })).filter((g) => g.items.length),
  ];

  // ── Visión / Juguete ───────────────────────────────────────────────────────────────────────
  const go = (entry: NavEntry) => {
    setMoreOpen(false);
    if (entry.target.kind === "page") onPage(entry.target.page);
    else onDrawer(entry.target.drawer);
  };
  const primary = MOBILE_PRIMARY_IDS.map((id) => NAV[id]);
  const primaryOn = primary.some((e) => isActive(e, page, openDrawer));
  const moreActiveModern = moreOpen || !primaryOn;

  return (
    <>
      {moreOpen && (
        <div className="md:hidden fixed inset-0 z-[45]" role="dialog" aria-modal="true" aria-label="Más">
          <button
            type="button"
            aria-label="Cerrar"
            onClick={() => setMoreOpen(false)}
            className="absolute inset-0 bg-black/50 backdrop-blur-[2px] animate-[fade-in_160ms_ease-out]"
          />
          <div className="mtab-sheet absolute inset-x-0 bottom-0 bg-popover rounded-t-3xl border-t border-line px-4 pt-2 pb-[calc(4.75rem+var(--sab))] shadow-2xl animate-[sheet-up_220ms_cubic-bezier(0.32,0.72,0.0,1)] max-h-[86dvh] overflow-y-auto">
            <div className="mx-auto mb-2 h-1 w-10 rounded-full bg-fg/20" aria-hidden="true" />
            <div className="flex items-center justify-between mb-1">
              <p className="font-display text-lg text-fg">Más</p>
              <button
                type="button"
                onClick={() => setMoreOpen(false)}
                aria-label="Cerrar"
                className="pressable w-11 h-11 rounded-full flex items-center justify-center text-fg-2 hover:text-fg"
              >
                <X className="w-4 h-4" aria-hidden="true" />
              </button>
            </div>

            {modern && onSearch && (
              <button
                type="button"
                onClick={() => {
                  setMoreOpen(false);
                  onSearch();
                }}
                className="mtab-sheet__search pressable mt-1 w-full min-h-[48px] rounded-2xl px-3.5 text-left text-[13px] font-medium flex items-center gap-2.5 bg-surface border border-line text-fg-2"
              >
                <Search className="w-4 h-4 shrink-0 text-fg-3" aria-hidden="true" />
                Buscar vistas, agentes, notas o acciones…
              </button>
            )}

            {modern
              ? MOBILE_MORE_GROUPS.map((g) => (
                  <div key={g.id} className="mt-3">
                    <p className="px-1 pb-1.5 text-[11px] font-semibold uppercase tracking-[0.12em] text-fg-3">{g.label}</p>
                    <div className="grid grid-cols-2 gap-2">
                      {g.ids.map((id) => {
                        const entry = NAV[id];
                        const Icon = navIcon(entry, design);
                        const active = isActive(entry, page, openDrawer);
                        return (
                          <button
                            key={id}
                            type="button"
                            onClick={() => go(entry)}
                            aria-current={active ? "page" : undefined}
                            className={`mtab-sheet__item pressable min-h-[52px] rounded-2xl px-3.5 text-left text-[13px] font-medium flex items-center gap-2.5 border ${
                              active ? "is-active bg-accent/14 border-accent/40 text-fg" : "bg-surface border-line text-fg"
                            }`}
                          >
                            <Icon className={`w-4 h-4 shrink-0 ${active ? "text-accent" : "text-fg-3"}`} />
                            <span className="leading-tight flex-1">{navLabel(entry, design)}</span>
                            {id === "notifications" && unread > 0 && <span className="nav-badge nav-badge--inline">{unread > 9 ? "9+" : unread}</span>}
                          </button>
                        );
                      })}
                    </div>
                  </div>
                ))
              : classicSheetGroups.map((g) => (
                  <div key={g.id} className="mt-3">
                    <p className="px-1 pb-1.5 text-[11px] font-semibold uppercase tracking-[0.12em] text-fg-3">{g.label}</p>
                    <div className="grid grid-cols-2 gap-2">
                      {g.items.map((it) => {
                        const Icon = it.icon;
                        const isPage = it.id.startsWith("page:");
                        const active = isPage ? page === it.id.slice(5) && openDrawer === null : openDrawer === it.id;
                        return (
                          <button
                            key={it.id}
                            type="button"
                            onClick={() => {
                              setMoreOpen(false);
                              if (isPage) onPage(it.id.slice(5) as AppPage);
                              else onDrawer(it.id as NonNullable<DrawerKind>);
                            }}
                            className={`pressable min-h-[52px] rounded-2xl px-3.5 text-left text-[13px] font-medium flex items-center gap-2.5 border ${
                              active ? "bg-accent/14 border-accent/40 text-fg" : "bg-surface border-line text-fg"
                            }`}
                          >
                            <Icon className={`w-4 h-4 shrink-0 ${active ? "text-accent" : "text-fg-3"}`} />
                            <span className="leading-tight">{it.label}</span>
                          </button>
                        );
                      })}
                    </div>
                  </div>
                ))}
          </div>
        </div>
      )}

      <nav
        aria-label="Navegación"
        className="mtab md:hidden relative z-[46] shrink-0 border-t border-line bg-[color:var(--glass-bg)] backdrop-blur-xl px-1.5 pt-1 pb-[max(0.375rem,var(--sab))] grid grid-cols-5"
      >
        {modern
          ? (
            <>
              {primary.map((entry) => {
                const Icon = navIcon(entry, design);
                const active = isActive(entry, page, openDrawer) && !moreOpen;
                return (
                  <button
                    key={entry.id}
                    type="button"
                    onClick={() => go(entry)}
                    aria-current={active ? "page" : undefined}
                    className={`mtab__item pressable ${active ? "is-active text-accent" : "text-fg-3"}`}
                  >
                    <span className="mtab__pip">
                      <Icon className="w-[19px] h-[19px]" aria-hidden="true" />
                    </span>
                    <span>{navLabel(entry, design)}</span>
                  </button>
                );
              })}
              <button
                type="button"
                onClick={() => setMoreOpen((v) => !v)}
                aria-current={moreActiveModern ? "true" : undefined}
                aria-expanded={moreOpen}
                aria-haspopup="dialog"
                className={`mtab__item pressable ${moreActiveModern ? "is-active text-accent" : "text-fg-3"}`}
              >
                <span className="mtab__pip relative">
                  <LayoutGrid className="w-[19px] h-[19px]" aria-hidden="true" />
                  {unread > 0 && <span className="nav-badge nav-badge--dot" aria-hidden="true" />}
                </span>
                <span>Más</span>
              </button>
            </>
          )
          : classicTabs.map((t) => {
              const Icon = t.icon;
              return (
                <button
                  key={t.key}
                  type="button"
                  onClick={() => pressClassic(t.key)}
                  aria-current={t.active ? "page" : undefined}
                  className={`pressable min-h-[50px] rounded-xl flex flex-col items-center justify-center gap-1 text-[10.5px] font-medium transition-colors ${
                    t.active ? "text-accent" : "text-fg-3"
                  }`}
                >
                  <span className={`flex items-center justify-center w-12 h-7 rounded-full transition-colors ${t.active ? "bg-accent/15" : ""}`}>
                    <Icon className="w-[19px] h-[19px]" aria-hidden="true" />
                  </span>
                  <span>{t.label}</span>
                </button>
              );
            })}
      </nav>
    </>
  );
};

export default MobileTabBar;
