import React, { useState } from "react";
import { Bell, BellOff, Calendar, Check, CheckCheck, FileText, RefreshCw, X } from "lucide-react";
import type { NotificationsResponse } from "../types";
import { DrawerShell } from "./uiMotion";

interface NotificationsDrawerProps {
  open: boolean;
  loading: boolean;
  data: NotificationsResponse | null;
  onRefresh: () => void;
  onMarkRead: (id: number) => void;
  onMarkAllRead: () => void;
  onMuteSender: (id: number) => Promise<void> | void;
  onCompleteReminder: (id: number) => void;
  onOpenNote: (path: string) => void;
  onClose: () => void;
}

const KIND_LABELS: Record<string, string> = {
  calendar: "Agenda",
  reminder: "Recordatorio",
  autonomy_gmail: "Correo",
  autonomy_travel: "Viaje",
};

function formatShortDate(iso: string): string {
  if (!iso) return "";
  try {
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso.slice(0, 16);
    return d.toLocaleString("es-ES", {
      day: "2-digit",
      month: "short",
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return iso.slice(0, 16);
  }
}

export const NotificationsDrawer: React.FC<NotificationsDrawerProps> = ({
  open,
  loading,
  data,
  onRefresh,
  onMarkRead,
  onMarkAllRead,
  onMuteSender,
  onCompleteReminder,
  onOpenNote,
  onClose,
}) => {
  const [tab, setTab] = useState<"inbox" | "reminders">("inbox");
  const [mutingId, setMutingId] = useState<number | null>(null);

  const handleMute = async (id: number) => {
    setMutingId(id);
    try {
      await onMuteSender(id);
    } finally {
      setMutingId(null);
    }
  };

  const notifications = data?.notifications || [];
  const reminders = data?.reminders || [];
  const unreadCount = data?.unread_count || 0;
  const pendingReminders = reminders.filter((r) => r.status !== "done");
  const doneReminders = reminders.filter((r) => r.status === "done");

  return (
    <DrawerShell open={open} onClose={onClose} labelledBy="notifications-drawer-title" maxWidthClass="max-w-2xl">
      <div className="flex items-center justify-between px-6 py-5 border-b border-white/10">
        <div className="flex items-center gap-3">
          <div className="w-9 h-9 rounded-xl bg-amber-500/15 border border-amber-400/25 flex items-center justify-center text-amber-300">
            <Bell className="w-4 h-4" />
          </div>
          <div>
            <h2 id="notifications-drawer-title" className="text-base font-medium text-white tracking-tight">
              Buzón &amp; Recordatorios
            </h2>
            <p className="text-xs text-slate-400">
              Avisos proactivos de Aitor y Claudia · {unreadCount} sin leer · {pendingReminders.length} pendientes
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          {tab === "inbox" && unreadCount > 0 && (
            <button
              type="button"
              onClick={onMarkAllRead}
              className="pressable px-2.5 py-1.5 rounded-lg bg-white/5 hover:bg-white/10 border border-white/10 text-[11px] text-slate-300 flex items-center gap-1.5"
            >
              <CheckCheck className="w-3.5 h-3.5 text-emerald-300" />
              Todo leído
            </button>
          )}
          <button
            type="button"
            onClick={onRefresh}
            disabled={loading}
            className="pressable p-2 rounded-lg text-slate-400 hover:text-white hover:bg-white/5 transition-colors disabled:opacity-40"
            aria-label="Actualizar notificaciones"
          >
            <RefreshCw className={`w-4 h-4 ${loading ? "animate-spin" : ""}`} />
          </button>
          <button
            type="button"
            onClick={onClose}
            className="pressable p-2 rounded-lg text-slate-400 hover:text-white hover:bg-white/5 transition-colors"
            aria-label="Cerrar panel de notificaciones"
          >
            <X className="w-4 h-4" />
          </button>
        </div>
      </div>

      {/* Tabs */}
      <div className="px-6 py-3 border-b border-white/10 flex items-center gap-2">
        <button
          type="button"
          onClick={() => setTab("inbox")}
          className={`px-3 py-1.5 rounded-lg text-xs font-medium transition-colors flex items-center gap-1.5 ${
            tab === "inbox"
              ? "bg-amber-500/20 text-amber-200 border border-amber-400/35"
              : "text-slate-400 hover:text-white bg-white/[0.03] border border-white/10"
          }`}
        >
          <span>Buzón</span>
          {unreadCount > 0 && (
            <span className="px-1.5 py-0.5 rounded-full bg-amber-400 text-slate-950 text-[10px] font-semibold leading-none">
              {unreadCount}
            </span>
          )}
        </button>

        <button
          type="button"
          onClick={() => setTab("reminders")}
          className={`px-3 py-1.5 rounded-lg text-xs font-medium transition-colors flex items-center gap-1.5 ${
            tab === "reminders"
              ? "bg-sky-500/20 text-sky-200 border border-sky-400/35"
              : "text-slate-400 hover:text-white bg-white/[0.03] border border-white/10"
          }`}
        >
          <span>Recordatorios</span>
          <span className="text-[10px] opacity-75">({pendingReminders.length})</span>
        </button>
      </div>

      <div className="flex-1 overflow-y-auto px-6 py-5 space-y-3">
        {tab === "inbox" ? (
          notifications.length === 0 ? (
            <div className="rounded-xl bg-white/[0.02] border border-white/10 p-6 text-center space-y-1.5">
              <p className="text-sm text-slate-200">No hay avisos todavía.</p>
              <p className="text-xs text-slate-400">
                Cuando venza un recordatorio o se acerque un evento de tu calendario personal, aparecerá aquí y en Telegram.
              </p>
            </div>
          ) : (
            notifications.map((n) => (
              <div
                key={n.id}
                className={`rounded-xl p-4 border transition-colors ${
                  n.is_read
                    ? "bg-white/[0.02] border-white/10 opacity-75"
                    : "bg-amber-500/[0.07] border-amber-400/30"
                }`}
              >
                <div className="flex items-start justify-between gap-3">
                  <div className="space-y-1 min-w-0">
                    <div className="flex items-center gap-2">
                      {!n.is_read && <span className="w-2 h-2 rounded-full bg-amber-400 shrink-0" />}
                      <span
                        className={`text-[10px] uppercase tracking-wider px-1.5 py-0.5 rounded border ${
                          n.kind === "calendar" || n.kind === "autonomy_travel"
                            ? "border-sky-400/30 text-sky-300 bg-sky-500/10"
                            : "border-amber-400/30 text-amber-300 bg-amber-500/10"
                        }`}
                      >
                        {KIND_LABELS[n.kind] ?? "Recordatorio"}
                      </span>
                      <span className="text-[11px] text-slate-400">{formatShortDate(n.created_at)}</span>
                    </div>
                    <h3 className="text-sm font-medium text-white truncate">{n.title}</h3>
                    <p className="text-xs text-slate-300 leading-relaxed whitespace-pre-line">{n.body}</p>
                    {n.kind === "autonomy_gmail" && (
                      <button
                        type="button"
                        onClick={() => void handleMute(n.id)}
                        disabled={mutingId === n.id}
                        className="pressable mt-1.5 px-2.5 py-1 rounded-lg bg-white/5 hover:bg-white/10 border border-white/10 text-[11px] text-slate-300 hover:text-rose-200 flex items-center gap-1.5 disabled:opacity-40"
                        title="No volveré a avisarte de correos de este remitente"
                      >
                        <BellOff className="w-3 h-3 text-rose-300" />
                        No me interesa este remitente
                      </button>
                    )}
                  </div>

                  <div className="flex items-center gap-1.5 shrink-0">
                    {n.link_path && (
                      <button
                        type="button"
                        onClick={() => onOpenNote(n.link_path)}
                        className="pressable px-2.5 py-1 rounded-lg bg-white/5 hover:bg-white/10 border border-white/10 text-[11px] text-slate-200 flex items-center gap-1"
                      >
                        <FileText className="w-3 h-3 text-amber-300" />
                        Ver nota
                      </button>
                    )}
                    {!n.is_read && (
                      <button
                        type="button"
                        onClick={() => onMarkRead(n.id)}
                        className="pressable p-1.5 rounded-lg bg-white/5 hover:bg-white/10 border border-white/10 text-slate-300 hover:text-emerald-300"
                        title="Marcar como leído"
                      >
                        <Check className="w-3.5 h-3.5" />
                      </button>
                    )}
                  </div>
                </div>
              </div>
            ))
          )
        ) : (
          <div className="space-y-4">
            {pendingReminders.length === 0 && doneReminders.length === 0 && (
              <div className="rounded-xl bg-white/[0.02] border border-white/10 p-6 text-center space-y-1.5">
                <p className="text-sm text-slate-200">Sin recordatorios aún.</p>
                <p className="text-xs text-slate-400">
                  Pídele a Ian o Aitor algo como &ldquo;recuérdame mañana a las 18:00 llamar al dentista&rdquo;.
                </p>
              </div>
            )}

            {pendingReminders.map((r) => (
              <div
                key={r.id}
                className="rounded-xl p-4 bg-white/[0.03] border border-white/10 flex items-start justify-between gap-3"
              >
                <div className="space-y-1 min-w-0">
                  <div className="flex items-center gap-2 flex-wrap">
                    <span
                      className={`text-[10px] uppercase tracking-wider px-1.5 py-0.5 rounded border ${
                        r.status === "notified"
                          ? "border-amber-400/35 text-amber-300 bg-amber-500/10"
                          : "border-sky-400/35 text-sky-300 bg-sky-500/10"
                      }`}
                    >
                      {r.status === "notified" ? "Avisado" : "Pendiente"}
                    </span>
                    {r.due_at && (
                      <span className="text-[11px] text-slate-400 flex items-center gap-1 font-mono">
                        <Calendar className="w-3 h-3" />
                        {formatShortDate(r.due_at)}
                      </span>
                    )}
                    {r.calendar_event_id && (
                      <span className="text-[10px] text-emerald-300/90 bg-emerald-500/10 border border-emerald-400/25 px-1.5 py-0.5 rounded">
                        En calendario
                      </span>
                    )}
                  </div>
                  <h3 className="text-sm font-medium text-white">{r.title}</h3>
                  {r.notes && <p className="text-xs text-slate-400">{r.notes}</p>}
                </div>

                <div className="flex items-center gap-1.5 shrink-0">
                  {r.obsidian_path && (
                    <button
                      type="button"
                      onClick={() => onOpenNote(r.obsidian_path)}
                      className="pressable p-1.5 rounded-lg bg-white/5 hover:bg-white/10 border border-white/10 text-slate-300 hover:text-amber-300"
                      title="Abrir en Obsidian"
                    >
                      <FileText className="w-3.5 h-3.5" />
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => onCompleteReminder(r.id)}
                    className="pressable px-2.5 py-1.5 rounded-lg bg-emerald-500/15 hover:bg-emerald-500/25 border border-emerald-400/30 text-xs text-emerald-200 flex items-center gap-1"
                  >
                    <Check className="w-3.5 h-3.5" />
                    Completar
                  </button>
                </div>
              </div>
            ))}

            {doneReminders.length > 0 && (
              <div className="pt-2 space-y-2">
                <p className="text-[11px] uppercase tracking-wider text-slate-500">Completados recientes</p>
                {doneReminders.slice(0, 10).map((r) => (
                  <div
                    key={r.id}
                    className="rounded-xl px-4 py-2.5 bg-white/[0.015] border border-white/5 flex items-center justify-between gap-2 opacity-60"
                  >
                    <span className="text-xs text-slate-300 line-through truncate">{r.title}</span>
                    <span className="text-[10px] text-slate-500 shrink-0">{formatShortDate(r.updated_at)}</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </div>
    </DrawerShell>
  );
};
