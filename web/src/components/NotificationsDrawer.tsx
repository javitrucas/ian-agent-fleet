import React, { useCallback, useEffect, useRef, useState } from "react";
import { Bell, BellOff, Calendar, Check, CheckCheck, Clock, FileText, ThumbsDown, ThumbsUp } from "lucide-react";
import type { NotificationItem, NotificationsResponse, ReminderItem } from "../types";

/** Un aviso con los campos que añade la capa de atención (urgencia P1–P4, tema, posposición, valoración). */
type Notif = NotificationItem & { urgency?: number; topic?: string; snoozed_until?: string; feedback?: string };
import { DrawerShell } from "./uiMotion";
import { MarkdownContent } from "./MarkdownContent";
import { Button, DrawerHeader, EmptyState, IconButton, SectionLabel, Segmented } from "./ui/kit";
import { fmtDayTime, plural } from "../utils/format";

interface NotificationsPanelProps {
  loading: boolean;
  data: NotificationsResponse | null;
  onRefresh: () => void;
  onMarkRead: (id: number) => void;
  onMarkAllRead: () => void;
  onMuteSender: (id: number) => Promise<void> | void;
  onCompleteReminder: (id: number) => void;
  onOpenNote: (path: string) => void;
  /** Sin `onClose` la cabecera no pinta la X (p. ej. dentro de una ventana flotante). */
  onClose?: () => void;
}

type NotificationsDrawerProps = Omit<NotificationsPanelProps, "onClose"> & { open: boolean; onClose: () => void };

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

/** Urgencias de la capa de atención (P1 crítico … P4 informativo). 0 = aviso anterior, sin urgencia. */
const URGENCY_NAME: Record<number, string> = { 1: "Crítico", 2: "Importante", 3: "Normal", 4: "Informativo" };

/** Minutos desde ahora hasta las `hh:mm` de hoy (+`dayOffset` días) en la zona del usuario (la de la API). */
function minutesUntilLocal(tz: string | undefined, dayOffset: number, hh: number, mm: number): number {
  let h = new Date().getHours();
  let m = new Date().getMinutes();
  try {
    const parts = new Intl.DateTimeFormat("en-GB", { timeZone: tz, hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).formatToParts(new Date());
    h = Number(parts.find((p) => p.type === "hour")?.value ?? h);
    m = Number(parts.find((p) => p.type === "minute")?.value ?? m);
  } catch {
    /* zona desconocida: la del navegador */
  }
  return dayOffset * 1440 + hh * 60 + mm - (h * 60 + m);
}

interface SnoozeOption {
  id: string;
  label: string;
  minutes: number;
}

/** 1 h · esta tarde (17:00, solo si falta más de media hora) · mañana (09:00). */
function snoozeOptions(tz: string | undefined): SnoozeOption[] {
  const opts: SnoozeOption[] = [{ id: "1h", label: "1 h", minutes: 60 }];
  const tarde = minutesUntilLocal(tz, 0, 17, 0);
  if (tarde >= 30) opts.push({ id: "tarde", label: "Esta tarde", minutes: tarde });
  opts.push({ id: "manana", label: "Mañana", minutes: Math.max(60, minutesUntilLocal(tz, 1, 9, 0)) });
  return opts;
}

async function postJson(url: string, body: unknown): Promise<{ ok: boolean; data: Record<string, unknown> | null }> {
  try {
    const res = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const data = (await res.json().catch(() => null)) as Record<string, unknown> | null;
    return { ok: res.ok, data };
  } catch {
    return { ok: false, data: null };
  }
}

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

/** Contenido del cajón de avisos, sin marco: se reutiliza dentro de una ventana flotante. */
export const NotificationsPanel: React.FC<NotificationsPanelProps> = ({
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
  const [snoozeOpenId, setSnoozeOpenId] = useState<number | null>(null);
  const [snoozingId, setSnoozingId] = useState<number | null>(null);
  /** Avisos que acabo de posponer desde aquí (desaparecen de la lista; se recuerdan para el contador y el mensaje). */
  const [snoozedHere, setSnoozedHere] = useState<Record<number, { until: string; unread: boolean; title: string }>>({});
  /** Valoración «¿útil?» (lo que dice el servidor, más lo que acabo de marcar). */
  const [votes, setVotes] = useState<Record<number, "useful" | "noise" | "">>({});
  const [votingId, setVotingId] = useState<number | null>(null);
  const [note, setNote] = useState<{ tone: "ok" | "error"; text: string } | null>(null);
  const noteTimer = useRef<number | null>(null);

  const flash = useCallback((tone: "ok" | "error", text: string) => {
    setNote({ tone, text });
    if (noteTimer.current) window.clearTimeout(noteTimer.current);
    noteTimer.current = window.setTimeout(() => setNote(null), 7000);
  }, []);
  useEffect(() => () => {
    if (noteTimer.current) window.clearTimeout(noteTimer.current);
  }, []);

  const handleMute = async (id: number) => {
    setMutingId(id);
    try {
      await onMuteSender(id);
    } finally {
      setMutingId(null);
    }
  };

  const tz = data?.timezone || undefined;

  const handleSnooze = async (n: Notif, opt: SnoozeOption) => {
    setSnoozingId(n.id);
    const { ok, data: res } = await postJson(`/api/notifications/${n.id}/snooze`, { minutes: opt.minutes });
    setSnoozingId(null);
    if (!ok) {
      flash("error", "No se pudo posponer el aviso. Inténtalo de nuevo.");
      return;
    }
    const until = String(res?.until || new Date(Date.now() + opt.minutes * 60000).toISOString());
    setSnoozedHere((prev) => ({ ...prev, [n.id]: { until, unread: !n.is_read, title: n.title } }));
    setSnoozeOpenId(null);
    flash("ok", `Pospuesto «${n.title}» hasta ${when(until, tz)}. Volverá a avisarte entonces.`);
    onRefresh();
  };

  const handleVote = async (id: number, useful: boolean) => {
    const prev = votes[id] ?? "";
    const next = useful ? "useful" : "noise";
    setVotes((v) => ({ ...v, [id]: next }));
    setVotingId(id);
    const { ok } = await postJson(`/api/notifications/${id}/feedback`, { useful });
    setVotingId(null);
    if (!ok) {
      setVotes((v) => ({ ...v, [id]: prev }));
      flash("error", "No se pudo guardar tu valoración.");
    } else {
      flash("ok", useful ? "Anotado: te resultó útil." : "Anotado: era ruido. Ian ajustará los avisos de este tema.");
    }
  };

  const notifications = (data?.notifications || []) as Notif[];
  const isSnoozed = (n: Notif) => Boolean(n.snoozed_until) && new Date(n.snoozed_until as string).getTime() > Date.now();
  const reminders = data?.reminders || [];
  // `unread_count` del servidor ya excluye lo pospuesto. Solo mientras la lista aún trae un aviso que
  // acabo de posponer (la recarga no ha llegado) se descuenta aquí, para no contarlo dos veces.
  const activeSnoozed = Object.values(snoozedHere).filter((x) => new Date(x.until).getTime() > Date.now());
  const listedIds = new Set(notifications.map((n) => n.id));
  const snoozedUnread = Object.entries(snoozedHere).filter(([id, x]) => x.unread && new Date(x.until).getTime() > Date.now() && listedIds.has(Number(id))).length;
  const unreadCount = Math.max(0, (data?.unread_count || 0) - snoozedUnread);
  const pendingReminders = reminders.filter((r) => r.status === "pending");
  const notifiedReminders = reminders.filter((r) => r.status !== "pending" && r.status !== "done");
  const doneReminders = reminders.filter((r) => r.status === "done");

  return (
    <>
      <DrawerHeader
        id="notifications-drawer-title"
        icon={Bell}
        tint="amber"
        title="Avisos y recordatorios"
        subtitle={`${unreadCount ? `${plural(unreadCount, "aviso sin leer", "avisos sin leer")}` : "Todo leído"} · ${plural(
          pendingReminders.length,
          "recordatorio pendiente",
          "recordatorios pendientes",
        )}${activeSnoozed.length ? ` · ${plural(activeSnoozed.length, "pospuesto", "pospuestos")}` : ""}`}
        onRefresh={onRefresh}
        refreshing={loading}
        onClose={onClose}
        popout="notifications"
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
        <div role="status" aria-live="polite">
          {note && (
            <p
              className={`rounded-xl px-3 py-2 text-xs ${
                note.tone === "ok" ? "bg-emerald-500/10 text-fg-2 border border-emerald-400/25" : "bg-rose-500/10 text-ink-rose border border-rose-400/30"
              }`}
            >
              {note.text}
            </p>
          )}
        </div>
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
                  n.is_read
                    ? "border-line bg-surface"
                    : n.urgency === 1
                      ? "border-rose-400/45 bg-rose-500/[0.07]"
                      : "border-accent/35 bg-accent/[0.06]"
                }`}
              >
                <div className="flex items-start justify-between gap-3">
                  <div className="space-y-1.5 min-w-0 flex-1">
                    <div className="flex items-center gap-2 flex-wrap">
                      {!n.is_read && (
                        <span className="w-2 h-2 rounded-full bg-accent shrink-0" aria-label="Sin leer" role="img" />
                      )}
                      <span className={`${CHIP} border-line text-fg-2`}>{KIND_LABELS[n.kind] ?? "Aviso"}</span>
                      {n.urgency && n.urgency >= 1 && n.urgency <= 4 ? (
                        <span className="ntf-urg" data-p={n.urgency} title={`Urgencia P${n.urgency}: ${URGENCY_NAME[n.urgency]}`}>
                          P{n.urgency} · {URGENCY_NAME[n.urgency]}
                        </span>
                      ) : null}
                      <span className="text-[11px] text-fg-3">{when(n.created_at, tz)}</span>
                      {isSnoozed(n) && (
                        <span className={`${CHIP} border-line text-fg-3 inline-flex items-center gap-1`}>
                          <Clock className="w-3 h-3" aria-hidden="true" />
                          Pospuesto hasta {when(n.snoozed_until, tz)}
                        </span>
                      )}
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
                    {!isSnoozed(n) && (
                      <div className="ntf-actions">
                        {snoozeOpenId === n.id ? (
                          <span className="ntf-snooze" role="group" aria-label={`Posponer «${n.title}»`}>
                            <span className="ntf-snooze__label">Avisarme…</span>
                            {snoozeOptions(tz).map((o) => (
                              <button
                                key={o.id}
                                type="button"
                                className="ntf-snooze__opt pressable"
                                disabled={snoozingId === n.id}
                                onClick={() => void handleSnooze(n, o)}
                              >
                                {o.label}
                              </button>
                            ))}
                            <button type="button" className="ntf-snooze__opt pressable" onClick={() => setSnoozeOpenId(null)}>
                              Cancelar
                            </button>
                          </span>
                        ) : (
                          <Button size="sm" variant="ghost" icon={Clock} onClick={() => setSnoozeOpenId(n.id)} aria-label={`Posponer: ${n.title}`}>
                            Posponer
                          </Button>
                        )}
                        <span className="ntf-useful" role="group" aria-label="¿Te ha resultado útil este aviso?">
                          <span className="ntf-useful__q" aria-hidden="true">
                            ¿Útil?
                          </span>
                          <button
                            type="button"
                            className="ntf-useful__btn pressable"
                            data-kind="useful"
                            aria-pressed={(votes[n.id] ?? n.feedback ?? "") === "useful"}
                            aria-label="Útil"
                            title="Útil"
                            disabled={votingId === n.id}
                            onClick={() => void handleVote(n.id, true)}
                          >
                            <ThumbsUp className="w-4 h-4" aria-hidden="true" />
                          </button>
                          <button
                            type="button"
                            className="ntf-useful__btn pressable"
                            data-kind="noise"
                            aria-pressed={(votes[n.id] ?? n.feedback ?? "") === "noise"}
                            aria-label="Era ruido"
                            title="Era ruido"
                            disabled={votingId === n.id}
                            onClick={() => void handleVote(n.id, false)}
                          >
                            <ThumbsDown className="w-4 h-4" aria-hidden="true" />
                          </button>
                        </span>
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
                    <span className="text-[10.5px] text-fg-3 shrink-0">{when(r.completed_at || r.updated_at, tz)}</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </div>
    </>
  );
};

export const NotificationsDrawer: React.FC<NotificationsDrawerProps> = ({ open, onClose, ...panel }) => (
  <DrawerShell open={open} onClose={onClose} labelledBy="notifications-drawer-title" maxWidthClass="max-w-2xl">
    <NotificationsPanel onClose={onClose} {...panel} />
  </DrawerShell>
);
