import React, { useState } from "react";
import { Bell, BellOff, Calendar, Check, CheckCheck, FileText } from "lucide-react";
import type { NotificationsResponse, ReminderItem } from "../types";
import { DrawerShell } from "./uiMotion";
import { MarkdownContent } from "./MarkdownContent";
import { Button, DrawerHeader, EmptyState, IconButton, SectionLabel, Segmented } from "./ui/kit";
import { fmtDayTime, plural } from "../utils/format";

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
  schedule: "Tarea programada",
};

/** Dates in the user's timezone (sent by the API), never the browser's. */
function when(iso: string | null | undefined, tz?: string): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso.slice(0, 16);
  try {
    return fmtDayTime(d, tz);
  } catch {
    return fmtDayTime(d);
  }
}

/** Bodies are markdown, but plain notices rely on single line breaks ("De: …\n…"): keep them. */
function keepLineBreaks(body: string): string {
  return body.replace(/([^\n])\n(?!\n)/g, "$1  \n");
}

const CHIP = "text-[10.5px] font-medium px-1.5 py-0.5 rounded-md border";

const ReminderRow: React.FC<{
  r: ReminderItem;
  tz?: string;
  past?: boolean;
  onOpenNote: (path: string) => void;
  onComplete: (id: number) => void;
}> = ({ r, tz, past, onOpenNote, onComplete }) => (
  <div
    className={`rounded-2xl p-4 border flex items-start justify-between gap-3 ${
      past ? "border-line bg-transparent" : "border-line bg-surface"
    }`}
  >
    <div className={`space-y-1 min-w-0 ${past ? "opacity-70" : ""}`}>
      <div className="flex items-center gap-2 flex-wrap">
        {past ? (
          <span className={`${CHIP} border-line text-fg-3`}>Avisado</span>
        ) : (
          <span className={`${CHIP} border-accent/35 bg-accent/10 text-fg`}>Pendiente</span>
        )}
        {r.due_at && (
          <span className={`text-[11px] flex items-center gap-1 ${past ? "text-fg-3" : "text-fg-2"}`}>
            <Calendar className="w-3 h-3" aria-hidden="true" />
            {when(r.due_at, tz)}
          </span>
        )}
        {r.calendar_event_id && <span className={`${CHIP} border-line text-fg-3`}>En el calendario</span>}
      </div>
      <h3 className={`text-sm font-medium ${past ? "text-fg-2" : "text-fg"}`}>{r.title}</h3>
      {r.notes && <p className="text-xs text-fg-2">{r.notes}</p>}
    </div>

    <div className="flex items-center gap-1 shrink-0">
      {r.obsidian_path && (
        <IconButton label="Abrir la nota del recordatorio" onClick={() => onOpenNote(r.obsidian_path)}>
          <FileText className="w-4 h-4" aria-hidden="true" />
        </IconButton>
      )}
      <Button size="sm" variant={past ? "secondary" : "primary"} icon={Check} onClick={() => onComplete(r.id)}>
        Completar
      </Button>
    </div>
  </div>
);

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

  const tz = (data as (NotificationsResponse & { timezone?: string }) | null)?.timezone || undefined;
  const notifications = data?.notifications || [];
  const reminders = data?.reminders || [];
  const unreadCount = data?.unread_count || 0;
  const pendingReminders = reminders.filter((r) => r.status === "pending");
  const notifiedReminders = reminders.filter((r) => r.status !== "pending" && r.status !== "done");
  const doneReminders = reminders.filter((r) => r.status === "done");

  return (
    <DrawerShell open={open} onClose={onClose} labelledBy="notifications-drawer-title" maxWidthClass="max-w-2xl">
      <DrawerHeader
        id="notifications-drawer-title"
        icon={Bell}
        tint="amber"
        title="Avisos y recordatorios"
        subtitle={`${unreadCount ? `${plural(unreadCount, "aviso sin leer", "avisos sin leer")}` : "Todo leído"} · ${plural(
          pendingReminders.length,
          "recordatorio pendiente",
          "recordatorios pendientes",
        )}`}
        onRefresh={onRefresh}
        refreshing={loading}
        onClose={onClose}
        actions={
          tab === "inbox" && unreadCount > 0 ? (
            <Button size="sm" variant="ghost" icon={CheckCheck} onClick={onMarkAllRead} className="mr-1">
              Marcar todo leído
            </Button>
          ) : null
        }
      >
        <Segmented
          label="Sección"
          value={tab}
          onChange={setTab}
          options={[
            { id: "inbox", label: "Avisos", count: unreadCount || undefined },
            { id: "reminders", label: "Recordatorios", count: pendingReminders.length },
          ]}
        />
      </DrawerHeader>

      <div className="flex-1 overflow-y-auto px-4 sm:px-6 py-4 sm:py-5 space-y-3">
        {tab === "inbox" ? (
          notifications.length === 0 ? (
            <EmptyState
              icon={Bell}
              title="No hay avisos todavía"
              hint="Cuando venza un recordatorio o se acerque un evento de tu calendario, aparecerá aquí y en Telegram."
            />
          ) : (
            notifications.map((n) => (
              <article
                key={n.id}
                className={`rounded-2xl p-4 border transition-colors ${
                  n.is_read ? "border-line bg-surface" : "border-accent/35 bg-accent/[0.06]"
                }`}
              >
                <div className="flex items-start justify-between gap-3">
                  <div className="space-y-1.5 min-w-0 flex-1">
                    <div className="flex items-center gap-2 flex-wrap">
                      {!n.is_read && (
                        <span className="w-2 h-2 rounded-full bg-accent shrink-0" aria-label="Sin leer" role="img" />
                      )}
                      <span className={`${CHIP} border-line text-fg-2`}>{KIND_LABELS[n.kind] ?? "Aviso"}</span>
                      <span className="text-[11px] text-fg-3">{when(n.created_at, tz)}</span>
                    </div>
                    <h3 className="text-sm font-medium text-fg">{n.title}</h3>
                    {n.body && <MarkdownContent content={keepLineBreaks(n.body)} className="text-[13px] text-fg-2" />}
                    {(n.kind === "autonomy_gmail" || n.link_path) && (
                      <div className="flex flex-wrap gap-2 pt-1">
                        {n.link_path && (
                          <Button size="sm" icon={FileText} onClick={() => onOpenNote(n.link_path)}>
                            Ver nota
                          </Button>
                        )}
                        {n.kind === "autonomy_gmail" && (
                          <Button
                            size="sm"
                            variant="ghost"
                            icon={BellOff}
                            onClick={() => void handleMute(n.id)}
                            disabled={mutingId === n.id}
                            title="No volveré a avisarte de correos de este remitente"
                          >
                            No me interesa este remitente
                          </Button>
                        )}
                      </div>
                    )}
                  </div>
                  {!n.is_read && (
                    <IconButton label="Marcar como leído" onClick={() => onMarkRead(n.id)} className="shrink-0 -mr-2 -mt-2">
                      <Check className="w-4 h-4" aria-hidden="true" />
                    </IconButton>
                  )}
                </div>
              </article>
            ))
          )
        ) : (
          <div className="space-y-3">
            {reminders.length === 0 && (
              <EmptyState
                icon={Bell}
                title="Sin recordatorios aún"
                hint="Pídele a Ian algo como «recuérdame mañana a las 18:00 llamar al dentista»."
              />
            )}

            {pendingReminders.map((r) => (
              <ReminderRow key={r.id} r={r} tz={tz} onOpenNote={onOpenNote} onComplete={onCompleteReminder} />
            ))}

            {notifiedReminders.length > 0 && (
              <div className="pt-2 space-y-2">
                <SectionLabel>Ya avisados</SectionLabel>
                {notifiedReminders.map((r) => (
                  <ReminderRow key={r.id} r={r} tz={tz} past onOpenNote={onOpenNote} onComplete={onCompleteReminder} />
                ))}
              </div>
            )}

            {doneReminders.length > 0 && (
              <div className="pt-2 space-y-2">
                <SectionLabel>Completados</SectionLabel>
                {doneReminders.slice(0, 10).map((r) => (
                  <div
                    key={r.id}
                    className="rounded-xl px-4 py-2.5 border border-line flex items-center justify-between gap-2 opacity-60"
                  >
                    <span className="text-xs text-fg-2 line-through truncate">{r.title}</span>
                    <span className="text-[10.5px] text-fg-3 shrink-0">{when((r as ReminderItem & { completed_at?: string | null }).completed_at || r.updated_at, tz)}</span>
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
