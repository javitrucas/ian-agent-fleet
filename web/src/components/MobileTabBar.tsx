import React, { useEffect, useState } from "react";
import { Bot, CalendarDays, HeartPulse, LayoutGrid, MessageSquare, NotebookPen, X } from "lucide-react";
import type { DrawerKind } from "../types";
import type { AppPage } from "../utils/route";

export interface MobileMenuGroup {
  id: string;
  label: string;
  items: ReadonlyArray<{ id: string; label: string; icon: React.ComponentType<{ className?: string }> }>;
}

interface MobileTabBarProps {
  page: AppPage;
  openDrawer: DrawerKind | null;
  groups: ReadonlyArray<MobileMenuGroup>;
  onPage: (page: AppPage) => void;
  onDrawer: (kind: NonNullable<DrawerKind>) => void;
}

/**
 * Phone navigation (iPhone-style tab bar): the four everyday places + "Más" for the rest.
 * Sits above the home indicator (safe-area-inset-bottom). Drawers cover it while open.
 */
export const MobileTabBar: React.FC<MobileTabBarProps> = ({ page, openDrawer, groups, onPage, onDrawer }) => {
  const [moreOpen, setMoreOpen] = useState(false);

  useEffect(() => {
    if (!moreOpen) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setMoreOpen(false);
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [moreOpen]);

  const noOverlay = openDrawer === null && !moreOpen;
  const moreActive = moreOpen || page === "agents" || (openDrawer !== null && openDrawer !== "calendar");
  const tabs = [
    { key: "chat", label: "Chat", icon: MessageSquare, active: page === "chat" && noOverlay },
    { key: "notes", label: "Notas", icon: NotebookPen, active: page === "notes" && noOverlay },
    { key: "life", label: "Vida", icon: HeartPulse, active: page === "life" && noOverlay },
    { key: "calendar", label: "Calendario", icon: CalendarDays, active: openDrawer === "calendar" && !moreOpen },
    { key: "more", label: "Más", icon: LayoutGrid, active: moreActive && !(openDrawer === "calendar") },
  ] as const;

  const press = (key: (typeof tabs)[number]["key"]) => {
    if (key === "more") {
      setMoreOpen((v) => !v);
      return;
    }
    setMoreOpen(false);
    if (key === "calendar") onDrawer("calendar");
    else onPage(key);
  };

  const sheetGroups = [
    { id: "pages", label: "Páginas", items: [{ id: "page:agents", label: "Agentes", icon: Bot }] },
    ...groups.map((g) => ({ ...g, items: g.items.filter((it) => it.id !== "calendar") })).filter((g) => g.items.length),
  ];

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
          <div className="absolute inset-x-0 bottom-0 bg-popover rounded-t-3xl border-t border-line px-4 pt-2 pb-[calc(4.75rem+var(--sab))] shadow-2xl animate-[sheet-up_220ms_cubic-bezier(0.32,0.72,0,1)]">
            <div className="mx-auto mb-2 h-1 w-10 rounded-full bg-fg/20" aria-hidden="true" />
            <div className="flex items-center justify-between mb-1">
              <p className="font-display text-lg text-fg">Más</p>
              <button
                type="button"
                onClick={() => setMoreOpen(false)}
                aria-label="Cerrar"
                className="pressable w-10 h-10 rounded-full flex items-center justify-center text-fg-2 hover:text-fg"
              >
                <X className="w-4 h-4" aria-hidden="true" />
              </button>
            </div>
            {sheetGroups.map((g) => (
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
        className="md:hidden relative z-[46] shrink-0 border-t border-line bg-[color:var(--glass-bg)] backdrop-blur-xl px-1.5 pt-1 pb-[max(0.375rem,var(--sab))] grid grid-cols-5"
      >
        {tabs.map((t) => {
          const Icon = t.icon;
          return (
            <button
              key={t.key}
              type="button"
              onClick={() => press(t.key)}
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
