import React, { useEffect, useState } from "react";
import { Bot, Calendar, HeartPulse, LayoutGrid, MessageSquare, X } from "lucide-react";
import type { DrawerKind } from "../types";
import type { AppPage } from "../utils/route";

export interface MobileMenuGroup {
  id: string;
  label: string;
  items: ReadonlyArray<{ id: string; label: string; dot: string }>;
}

interface MobileTabBarProps {
  page: AppPage;
  openDrawer: DrawerKind | null;
  groups: ReadonlyArray<MobileMenuGroup>;
  onPage: (page: AppPage) => void;
  onDrawer: (kind: NonNullable<DrawerKind>) => void;
}

/**
 * Phone navigation (iPhone-style tab bar): one place for pages + the rest of the
 * views behind "Más". Sits above the home indicator (safe-area-inset-bottom).
 */
export const MobileTabBar: React.FC<MobileTabBarProps> = ({ page, openDrawer, groups, onPage, onDrawer }) => {
  const [moreOpen, setMoreOpen] = useState(false);

  useEffect(() => {
    if (!moreOpen) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setMoreOpen(false);
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [moreOpen]);

  const moreActive = moreOpen || (openDrawer !== null && openDrawer !== "calendar");
  const tabs = [
    { key: "chat", label: "Chat", icon: MessageSquare, active: page === "chat" && openDrawer === null && !moreOpen },
    { key: "agents", label: "Agentes", icon: Bot, active: page === "agents" && openDrawer === null && !moreOpen },
    { key: "life", label: "Vida", icon: HeartPulse, active: page === "life" && openDrawer === null && !moreOpen },
    { key: "calendar", label: "Agenda", icon: Calendar, active: openDrawer === "calendar" && !moreOpen },
    { key: "more", label: "Más", icon: LayoutGrid, active: moreActive },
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

  return (
    <>
      {moreOpen && (
        <div className="md:hidden fixed inset-0 z-[45]" role="dialog" aria-modal="true" aria-label="Más vistas">
          <button
            type="button"
            aria-label="Cerrar"
            onClick={() => setMoreOpen(false)}
            className="absolute inset-0 bg-black/50 backdrop-blur-[2px] animate-[fade-in_160ms_ease-out]"
          />
          <div className="absolute inset-x-0 bottom-0 glass-dropdown rounded-t-3xl border-t border-white/10 px-4 pt-2 pb-[calc(4.75rem+env(safe-area-inset-bottom))] shadow-2xl animate-[sheet-up_220ms_cubic-bezier(0.32,0.72,0,1)]">
            <div className="mx-auto mb-2 h-1 w-10 rounded-full bg-white/20" aria-hidden="true" />
            <div className="flex items-center justify-between mb-1">
              <p className="text-sm font-semibold text-slate-100">Más</p>
              <button
                type="button"
                onClick={() => setMoreOpen(false)}
                aria-label="Cerrar"
                className="pressable w-9 h-9 rounded-full flex items-center justify-center text-slate-400 hover:text-white"
              >
                <X className="w-4 h-4" aria-hidden="true" />
              </button>
            </div>
            {groups.map((g) => (
              <div key={g.id} className="mt-2">
                <p className="px-1 pb-1.5 text-[10.5px] uppercase tracking-[0.16em] text-slate-500">{g.label}</p>
                <div className="grid grid-cols-2 gap-2">
                  {g.items.map((it) => (
                    <button
                      key={it.id}
                      type="button"
                      onClick={() => {
                        setMoreOpen(false);
                        onDrawer(it.id as NonNullable<DrawerKind>);
                      }}
                      className={`pressable min-h-[48px] rounded-2xl px-3.5 text-left text-[13px] font-medium flex items-center gap-2.5 border ${
                        openDrawer === it.id
                          ? "bg-white/10 border-amber-400/40 text-white"
                          : "bg-white/[0.04] border-white/8 text-slate-200"
                      }`}
                    >
                      <span className={`w-2 h-2 rounded-full shrink-0 ${it.dot}`} aria-hidden="true" />
                      <span className="leading-tight">{it.label}</span>
                    </button>
                  ))}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      <nav
        aria-label="Navegación"
        className="md:hidden relative z-[46] shrink-0 border-t border-white/10 bg-[color:var(--glass-bg)] backdrop-blur-xl px-1.5 pt-1 pb-[max(0.375rem,env(safe-area-inset-bottom))] grid grid-cols-5"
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
                t.active ? "text-amber-200" : "text-slate-400"
              }`}
            >
              <span
                className={`flex items-center justify-center w-12 h-7 rounded-full transition-colors ${
                  t.active ? "bg-amber-500/20" : ""
                }`}
              >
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
