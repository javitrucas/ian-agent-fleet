import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  ChevronDown,
  CircleDot,
  Clock,
  ExternalLink,
  FileCode2,
  GitBranch,
  GitMerge,
  GitPullRequest,
  Hammer,
  Loader2,
  Play,
  Plus,
  RefreshCw,
  Send,
  Square,
  Trash2,
  X,
  XCircle,
} from "lucide-react";
import { DrawerShell } from "./uiMotion";
import { MarkdownContent } from "./MarkdownContent";
import { CodeDiffArtifact } from "./artifacts/CodeDiffArtifact";
import {
  ACTIVE_ENGINEERING_STATUSES,
  type EngineeringTask,
  type EngineeringTaskCreatePayload,
  type EngineeringTaskDiffResponse,
  type EngineeringTaskListResponse,
  type EngineeringTaskStatus,
} from "../types/engineering";

interface WorkshopDrawerProps {
  open: boolean;
  onClose: () => void;
  authToken?: string;
}

const POLL_MS = 3000;

async function apiFetch<T>(path: string, authToken: string | undefined, init?: RequestInit): Promise<T> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (authToken) headers.Authorization = `Bearer ${authToken}`;
  const resp = await fetch(path, { ...init, headers: { ...headers, ...(init?.headers as Record<string, string> | undefined) } });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    const detail = (data as { detail?: unknown }).detail;
    const msg = typeof detail === "string" ? detail : Array.isArray(detail) ? "Revisa los campos del formulario." : `Error ${resp.status}`;
    throw new Error(msg);
  }
  return data as T;
}

function isActive(status: EngineeringTaskStatus | string): boolean {
  return (ACTIVE_ENGINEERING_STATUSES as readonly string[]).includes(status);
}

const STATUS_STYLE: Record<string, string> = {
  queued: "bg-slate-500/15 text-slate-200 border-slate-400/25",
  preparing: "bg-sky-500/15 text-sky-200 border-sky-400/25",
  coding: "bg-indigo-500/15 text-indigo-200 border-indigo-400/25",
  testing: "bg-amber-500/15 text-amber-200 border-amber-400/25",
  fixing: "bg-orange-500/15 text-orange-200 border-orange-400/25",
  committing: "bg-sky-500/15 text-sky-200 border-sky-400/25",
  pushing: "bg-sky-500/15 text-sky-200 border-sky-400/25",
  pr_open: "bg-violet-500/15 text-violet-200 border-violet-400/25",
  ci_running: "bg-violet-500/15 text-violet-200 border-violet-400/25",
  ready: "bg-emerald-500/15 text-emerald-200 border-emerald-400/25",
  ci_failed: "bg-rose-500/15 text-rose-200 border-rose-400/25",
  tests_failed: "bg-rose-500/15 text-rose-200 border-rose-400/25",
  needs_input: "bg-amber-500/15 text-amber-200 border-amber-400/25",
  error: "bg-rose-500/15 text-rose-200 border-rose-400/25",
  cancelled: "bg-slate-500/15 text-slate-300 border-slate-400/25",
  merged: "bg-emerald-500/20 text-emerald-100 border-emerald-400/35",
  discarded: "bg-slate-500/10 text-slate-400 border-slate-400/20",
};

const StatusPill: React.FC<{ task: Pick<EngineeringTask, "status" | "status_label"> }> = ({ task }) => (
  <span
    className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full border text-[10.5px] font-medium whitespace-nowrap ${
      STATUS_STYLE[task.status] || STATUS_STYLE.queued
    }`}
  >
    {isActive(task.status) && <Loader2 className="w-3 h-3 animate-spin" aria-hidden="true" />}
    {task.status_label || task.status}
  </span>
);

function testsBadge(status: string): { label: string; cls: string; icon: React.ReactNode } {
  if (status === "passed")
    return { label: "Tests OK", cls: "text-emerald-200 bg-emerald-500/15 border-emerald-400/25", icon: <CheckCircle2 className="w-3.5 h-3.5" /> };
  if (!status) return { label: "Tests —", cls: "text-slate-300 bg-white/[0.04] border-white/10", icon: <CircleDot className="w-3.5 h-3.5" /> };
  return { label: `Tests ${status}`, cls: "text-rose-200 bg-rose-500/15 border-rose-400/25", icon: <XCircle className="w-3.5 h-3.5" /> };
}

function ciBadge(status: string): { label: string; cls: string } {
  switch (status) {
    case "success":
      return { label: "CI verde", cls: "text-emerald-200 bg-emerald-500/15 border-emerald-400/25" };
    case "failure":
      return { label: "CI roja", cls: "text-rose-200 bg-rose-500/15 border-rose-400/25" };
    case "pending":
      return { label: "CI en curso", cls: "text-violet-200 bg-violet-500/15 border-violet-400/25" };
    case "":
      return { label: "Sin CI", cls: "text-slate-300 bg-white/[0.04] border-white/10" };
    default:
      return { label: `CI ${status}`, cls: "text-slate-300 bg-white/[0.04] border-white/10" };
  }
}

function formatWhen(iso: string): string {
  if (!iso) return "";
  const ts = Date.parse(iso);
  if (Number.isNaN(ts)) return iso;
  const diff = Math.round((Date.now() - ts) / 1000);
  if (diff < 60) return "hace un momento";
  if (diff < 3600) return `hace ${Math.round(diff / 60)} min`;
  if (diff < 86400) return `hace ${Math.round(diff / 3600)} h`;
  return new Date(ts).toLocaleString("es-ES", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
}

function formatTime(iso: string): string {
  const ts = Date.parse(iso);
  if (Number.isNaN(ts)) return "";
  return new Date(ts).toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

export const WorkshopDrawer: React.FC<WorkshopDrawerProps> = ({ open, onClose, authToken }) => {
  const [tasks, setTasks] = useState<EngineeringTask[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<EngineeringTask | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [flash, setFlash] = useState<string | null>(null);
  const [composerOpen, setComposerOpen] = useState(false);
  const [draft, setDraft] = useState<EngineeringTaskCreatePayload>({ title: "", instructions: "", base_branch: "main" });
  const [submitting, setSubmitting] = useState(false);
  const [feedback, setFeedback] = useState("");
  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [confirmMerge, setConfirmMerge] = useState(false);
  const [confirmDiscard, setConfirmDiscard] = useState(false);
  const [diff, setDiff] = useState<EngineeringTaskDiffResponse | null>(null);
  const [diffLoading, setDiffLoading] = useState(false);
  const selectedRef = useRef<string | null>(null);
  selectedRef.current = selectedId;

  const fetchList = useCallback(async () => {
    const data = await apiFetch<EngineeringTaskListResponse>("/api/engineering/tasks?limit=60", authToken);
    setTasks(data.tasks || []);
    return data;
  }, [authToken]);

  const fetchDetail = useCallback(
    async (id: string) => {
      const data = await apiFetch<EngineeringTask>(`/api/engineering/tasks/${encodeURIComponent(id)}`, authToken);
      if (selectedRef.current === id) setDetail(data);
      return data;
    },
    [authToken],
  );

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      await fetchList();
      if (selectedRef.current) await fetchDetail(selectedRef.current);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "No se pudo cargar el Taller.");
    } finally {
      setLoading(false);
    }
  }, [fetchDetail, fetchList]);

  useEffect(() => {
    if (open) refresh();
  }, [open, refresh]);

  const anyActive = useMemo(() => tasks.some((t) => isActive(t.status)) || Boolean(detail && isActive(detail.status)), [tasks, detail]);

  // Live progress: poll every 3 s while any task is active.
  useEffect(() => {
    if (!open || !anyActive) return;
    const timer = window.setInterval(() => {
      fetchList().catch(() => undefined);
      if (selectedRef.current) fetchDetail(selectedRef.current).catch(() => undefined);
    }, POLL_MS);
    return () => window.clearInterval(timer);
  }, [open, anyActive, fetchList, fetchDetail]);

  const selectTask = (id: string | null) => {
    setSelectedId(id);
    selectedRef.current = id;
    setDetail(null);
    setDiff(null);
    setFeedback("");
    setConfirmMerge(false);
    setConfirmDiscard(false);
    setFlash(null);
    if (id) fetchDetail(id).catch((e) => setError(e instanceof Error ? e.message : String(e)));
  };

  const submitTask = async (e: React.FormEvent) => {
    e.preventDefault();
    if (submitting) return;
    setSubmitting(true);
    setError(null);
    try {
      const created = await apiFetch<EngineeringTask>("/api/engineering/tasks", authToken, {
        method: "POST",
        body: JSON.stringify({ ...draft, base_branch: draft.base_branch.trim() || "main" }),
      });
      setDraft({ title: "", instructions: "", base_branch: draft.base_branch || "main" });
      setComposerOpen(false);
      await fetchList();
      selectTask(created.id);
      setFlash("Tarea lanzada. Valencia te avisará al terminar (web + Telegram).");
    } catch (err) {
      setError(err instanceof Error ? err.message : "No se pudo lanzar la tarea.");
    } finally {
      setSubmitting(false);
    }
  };

  const runAction = async (kind: "continue" | "merge" | "discard" | "cancel", body?: Record<string, unknown>) => {
    if (!detail || busyAction) return;
    setBusyAction(kind);
    setError(null);
    setFlash(null);
    try {
      const res = await apiFetch<Record<string, unknown>>(`/api/engineering/tasks/${encodeURIComponent(detail.id)}/${kind}`, authToken, {
        method: "POST",
        body: body ? JSON.stringify(body) : undefined,
      });
      if (kind === "continue") {
        setFeedback("");
        setFlash("Nueva iteración en marcha sobre la misma rama.");
      } else if (kind === "merge") {
        setFlash(String(res.message || "Mergeada. El push a main dispara la CI y el despliegue en el VPS."));
      } else if (kind === "discard") {
        setFlash("Tarea descartada: PR cerrada, rama y worktree borrados.");
      } else {
        setFlash("Cancelación solicitada; se detendrá en el siguiente paso.");
      }
      setConfirmMerge(false);
      setConfirmDiscard(false);
      setDiff(null);
      await fetchList();
      await fetchDetail(detail.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "La acción falló.");
    } finally {
      setBusyAction(null);
    }
  };

  const loadDiff = async () => {
    if (!detail) return;
    setDiffLoading(true);
    try {
      const data = await apiFetch<EngineeringTaskDiffResponse>(`/api/engineering/tasks/${encodeURIComponent(detail.id)}/diff`, authToken);
      setDiff(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "No se pudo cargar el diff.");
    } finally {
      setDiffLoading(false);
    }
  };

  const activeCount = tasks.filter((t) => isActive(t.status)).length;
  const canCreate = draft.title.trim().length > 0 && draft.instructions.trim().length >= 10;

  const listPane = (
    <div className="flex flex-col min-h-0 h-full">
      <div className="px-4 sm:px-5 py-3 border-b border-white/10 space-y-3">
        <button
          type="button"
          onClick={() => setComposerOpen((v) => !v)}
          aria-expanded={composerOpen}
          className="pressable w-full inline-flex items-center justify-between gap-2 px-3 py-2 rounded-xl bg-amber-500/15 hover:bg-amber-500/25 border border-amber-400/30 text-amber-100 text-xs font-medium"
        >
          <span className="inline-flex items-center gap-1.5">
            <Plus className="w-3.5 h-3.5" aria-hidden="true" />
            Nueva tarea
          </span>
          <ChevronDown className={`w-3.5 h-3.5 transition-transform ${composerOpen ? "rotate-180" : ""}`} aria-hidden="true" />
        </button>
        {composerOpen && (
          <form onSubmit={submitTask} className="space-y-2">
            <label className="block text-[11px] text-slate-400">
              Título
              <input
                value={draft.title}
                onChange={(e) => setDraft({ ...draft, title: e.target.value })}
                maxLength={140}
                placeholder="Ej: Añadir exportación CSV de gastos"
                className="mt-1 w-full rounded-lg bg-black/25 border border-white/10 px-2.5 py-1.5 text-sm text-white placeholder:text-slate-500 focus:outline-none focus:border-amber-400/50"
              />
            </label>
            <label className="block text-[11px] text-slate-400">
              Instrucciones
              <textarea
                value={draft.instructions}
                onChange={(e) => setDraft({ ...draft, instructions: e.target.value })}
                rows={6}
                placeholder="Qué hay que cambiar, dónde, criterios de aceptación y qué tests añadir."
                className="mt-1 w-full rounded-lg bg-black/25 border border-white/10 px-2.5 py-1.5 text-sm text-white placeholder:text-slate-500 focus:outline-none focus:border-amber-400/50 resize-y"
              />
            </label>
            <div className="flex items-end gap-2">
              <label className="block flex-1 text-[11px] text-slate-400">
                Rama base
                <input
                  value={draft.base_branch}
                  onChange={(e) => setDraft({ ...draft, base_branch: e.target.value })}
                  className="mt-1 w-full rounded-lg bg-black/25 border border-white/10 px-2.5 py-1.5 text-sm text-white font-mono focus:outline-none focus:border-amber-400/50"
                />
              </label>
              <button
                type="submit"
                disabled={!canCreate || submitting}
                className="pressable inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-amber-500/25 hover:bg-amber-500/35 border border-amber-400/40 text-amber-50 text-xs font-medium disabled:opacity-40"
              >
                {submitting ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Play className="w-3.5 h-3.5" />}
                Lanzar
              </button>
            </div>
            <p className="text-[10.5px] text-slate-500 leading-snug">
              Se trabaja en una rama y worktree aislados: nunca toca main ni el checkout del VPS hasta que tú mergees.
            </p>
          </form>
        )}
      </div>
      <div className="flex-1 overflow-y-auto px-3 sm:px-4 py-3 space-y-2">
        {tasks.length === 0 && !loading && (
          <div className="rounded-xl bg-white/[0.02] border border-white/10 p-5 text-center space-y-1">
            <p className="text-sm text-slate-200">Aún no hay tareas.</p>
            <p className="text-xs text-slate-400">Pídeselas a Valencia en el chat o lanza una desde aquí.</p>
          </div>
        )}
        {tasks.map((t) => (
          <button
            key={t.id}
            type="button"
            onClick={() => selectTask(t.id)}
            className={`pressable w-full text-left rounded-xl border px-3 py-2.5 transition-colors ${
              selectedId === t.id ? "bg-white/[0.07] border-amber-400/35" : "bg-white/[0.02] border-white/10 hover:bg-white/[0.05]"
            }`}
          >
            <div className="flex items-start justify-between gap-2">
              <span className="text-sm text-white leading-snug line-clamp-2">{t.title}</span>
              <StatusPill task={t} />
            </div>
            <div className="mt-1.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-[10.5px] text-slate-400">
              <span className="font-mono">#{t.id}</span>
              <span className="inline-flex items-center gap-1 font-mono truncate max-w-[12rem]">
                <GitBranch className="w-3 h-3" aria-hidden="true" />
                {t.branch}
              </span>
              <span className="inline-flex items-center gap-1">
                <Clock className="w-3 h-3" aria-hidden="true" />
                {formatWhen(t.updated_at)}
              </span>
            </div>
          </button>
        ))}
      </div>
    </div>
  );

  const renderDetail = (t: EngineeringTask) => {
    const tb = testsBadge(t.test_status);
    const cb = ciBadge(t.ci_status);
    const active = isActive(t.status);
    const closed = t.status === "merged" || t.status === "discarded";
    const mergeable = !active && !closed && Boolean(t.pr_number) && t.ci_status === "success" && t.test_status === "passed";
    const mergeHint = !t.pr_number
      ? "Sin PR en GitHub (falta GITHUB_TOKEN o remoto)."
      : t.ci_status !== "success"
        ? "Se habilita cuando la CI está en verde."
        : t.test_status !== "passed"
          ? "Los tests no están en verde."
          : "";
    const events = [...(t.events || [])].reverse().slice(0, 60);

    return (
      <div className="space-y-4">
        <div className="space-y-2">
          <div className="flex items-start justify-between gap-3">
            <h3 className="text-base sm:text-lg text-white font-medium leading-snug">{t.title}</h3>
            <StatusPill task={t} />
          </div>
          <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
            <span className="font-mono px-2 py-0.5 rounded-md bg-white/[0.05] border border-white/10 text-amber-200 inline-flex items-center gap-1">
              <GitBranch className="w-3 h-3" aria-hidden="true" />
              {t.branch}
            </span>
            <span className="text-slate-500">desde</span>
            <span className="font-mono px-2 py-0.5 rounded-md bg-white/[0.03] border border-white/10 text-slate-300">{t.base_branch}</span>
            <span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-md border ${tb.cls}`}>
              {tb.icon}
              {tb.label}
            </span>
            {t.ci_url ? (
              <a href={t.ci_url} target="_blank" rel="noreferrer" className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-md border hover:brightness-125 ${cb.cls}`}>
                {cb.label}
                <ExternalLink className="w-3 h-3" aria-hidden="true" />
              </a>
            ) : (
              <span className={`px-2 py-0.5 rounded-md border ${cb.cls}`}>{cb.label}</span>
            )}
            {t.pr_url && (
              <a
                href={t.pr_url}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md border border-violet-400/30 bg-violet-500/15 text-violet-100 hover:brightness-125"
              >
                <GitPullRequest className="w-3 h-3" aria-hidden="true" />
                PR #{t.pr_number}
                {t.pr_draft ? " (borrador)" : ""}
              </a>
            )}
          </div>
          <p className="text-[10.5px] text-slate-500">
            #{t.id} · iteración {t.iteration || 1} · motor {t.engine}
            {t.model ? ` · ${t.model}` : ""} · {formatWhen(t.updated_at)}
          </p>
          {t.note && <p className="text-[11px] text-amber-200/90 bg-amber-500/10 border border-amber-400/20 rounded-lg px-2.5 py-1.5">{t.note}</p>}
          {t.error && (
            <p className="text-[11px] text-rose-200 bg-rose-500/10 border border-rose-400/25 rounded-lg px-2.5 py-1.5 whitespace-pre-wrap">{t.error}</p>
          )}
        </div>

        {/* Actions */}
        <div className="flex flex-wrap gap-2">
          {active && (
            <button
              type="button"
              onClick={() => runAction("cancel")}
              disabled={Boolean(busyAction)}
              className="pressable inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-white/[0.05] hover:bg-white/[0.1] border border-white/15 text-slate-200 text-xs disabled:opacity-40"
            >
              <Square className="w-3.5 h-3.5" aria-hidden="true" />
              Cancelar
            </button>
          )}
          {!closed && (
            <button
              type="button"
              onClick={() => {
                setConfirmMerge(true);
                setConfirmDiscard(false);
              }}
              disabled={!mergeable || Boolean(busyAction)}
              title={mergeHint}
              className="pressable inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-500/20 hover:bg-emerald-500/30 border border-emerald-400/35 text-emerald-50 text-xs font-medium disabled:opacity-40"
            >
              <GitMerge className="w-3.5 h-3.5" aria-hidden="true" />
              Mergear
            </button>
          )}
          {!closed && !active && (
            <button
              type="button"
              onClick={() => {
                setConfirmDiscard(true);
                setConfirmMerge(false);
              }}
              disabled={Boolean(busyAction)}
              className="pressable inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-rose-500/10 hover:bg-rose-500/20 border border-rose-400/30 text-rose-100 text-xs disabled:opacity-40"
            >
              <Trash2 className="w-3.5 h-3.5" aria-hidden="true" />
              Descartar
            </button>
          )}
        </div>
        {!closed && !mergeable && mergeHint && !active && <p className="text-[10.5px] text-slate-500 -mt-2">{mergeHint}</p>}

        {confirmMerge && (
          <div className="rounded-xl border border-amber-400/35 bg-amber-500/10 p-3 space-y-2" role="alertdialog" aria-label="Confirmar merge">
            <p className="text-xs text-amber-100 flex items-start gap-2">
              <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" aria-hidden="true" />
              Se hará squash-merge de la PR #{t.pr_number} en <span className="font-mono">{t.base_branch}</span>. El push a main dispara la CI y
              el despliegue automático en el VPS.
            </p>
            <div className="flex gap-2 justify-end">
              <button type="button" onClick={() => setConfirmMerge(false)} className="pressable px-3 py-1.5 rounded-lg text-xs text-slate-300 hover:bg-white/5">
                No
              </button>
              <button
                type="button"
                onClick={() => runAction("merge", { method: "squash" })}
                disabled={Boolean(busyAction)}
                className="pressable inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-500/30 border border-emerald-400/45 text-emerald-50 text-xs font-medium disabled:opacity-40"
              >
                {busyAction === "merge" ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <GitMerge className="w-3.5 h-3.5" />}
                Sí, mergear y desplegar
              </button>
            </div>
          </div>
        )}
        {confirmDiscard && (
          <div className="rounded-xl border border-rose-400/35 bg-rose-500/10 p-3 space-y-2" role="alertdialog" aria-label="Confirmar descarte">
            <p className="text-xs text-rose-100">Se cerrará la PR (si existe), se borrará la rama remota y el worktree. No se puede deshacer.</p>
            <div className="flex gap-2 justify-end">
              <button type="button" onClick={() => setConfirmDiscard(false)} className="pressable px-3 py-1.5 rounded-lg text-xs text-slate-300 hover:bg-white/5">
                No
              </button>
              <button
                type="button"
                onClick={() => runAction("discard")}
                disabled={Boolean(busyAction)}
                className="pressable inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-rose-500/25 border border-rose-400/45 text-rose-50 text-xs font-medium disabled:opacity-40"
              >
                {busyAction === "discard" ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Trash2 className="w-3.5 h-3.5" />}
                Sí, descartar
              </button>
            </div>
          </div>
        )}

        {/* Summary */}
        <section className="rounded-xl bg-white/[0.02] border border-white/10 p-3 sm:p-4">
          <h4 className="text-[11px] uppercase tracking-wide text-slate-400 mb-2">Resumen de Valencia</h4>
          {t.summary ? (
            <MarkdownContent content={t.summary} className="text-sm" />
          ) : (
            <p className="text-xs text-slate-400">{active ? "Trabajando… el resumen aparecerá al terminar." : "Sin resumen."}</p>
          )}
        </section>

        {/* Files + diff */}
        {(t.files_changed?.length || 0) > 0 && (
          <section className="rounded-xl bg-white/[0.02] border border-white/10 p-3 sm:p-4 space-y-2">
            <div className="flex items-center justify-between gap-2">
              <h4 className="text-[11px] uppercase tracking-wide text-slate-400">Archivos</h4>
              {t.diffstat && <span className="text-[10.5px] text-slate-400 font-mono">{t.diffstat}</span>}
            </div>
            <ul className="space-y-1">
              {t.files_changed.map((f) => (
                <li key={f.path} className="flex items-center justify-between gap-2 text-[11.5px] font-mono">
                  <span className="inline-flex items-center gap-1.5 text-slate-200 truncate">
                    <FileCode2 className="w-3 h-3 text-indigo-300 shrink-0" aria-hidden="true" />
                    <span className="truncate">{f.path}</span>
                  </span>
                  <span className="shrink-0">
                    <span className="text-emerald-300">+{f.additions}</span> <span className="text-rose-300">-{f.deletions}</span>
                  </span>
                </li>
              ))}
            </ul>
            {diff ? (
              <div className="rounded-xl border border-white/10 bg-black/20 -mx-1">
                <CodeDiffArtifact payload={{ diff: diff.diff, branch: diff.branch }} />
                {diff.truncated && <p className="px-4 pb-3 text-[10.5px] text-slate-500">Diff recortado (~200 KB).</p>}
              </div>
            ) : (
              <button
                type="button"
                onClick={loadDiff}
                disabled={diffLoading}
                className="pressable inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-white/[0.05] hover:bg-white/[0.1] border border-white/10 text-slate-200 text-xs disabled:opacity-40"
              >
                {diffLoading ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <FileCode2 className="w-3.5 h-3.5" />}
                Ver diff
              </button>
            )}
          </section>
        )}

        {/* Tests */}
        {(t.test_status || t.test_output_tail) && (
          <section className="rounded-xl bg-white/[0.02] border border-white/10 p-3 sm:p-4 space-y-2">
            <div className="flex items-center justify-between gap-2">
              <h4 className="text-[11px] uppercase tracking-wide text-slate-400">Verificación</h4>
              <span className="text-[10.5px] text-slate-400">
                {t.fix_rounds ? `${t.fix_rounds} ronda(s) de corrección` : ""}
                {t.web_check_status ? ` · web: ${t.web_check_status}` : ""}
              </span>
            </div>
            <span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-md border text-[11px] ${tb.cls}`}>
              {tb.icon}
              {tb.label}
            </span>
            {t.test_output_tail && (
              <details className="group">
                <summary className="cursor-pointer text-[11px] text-slate-400 hover:text-slate-200 select-none">Ver salida de pytest</summary>
                <pre className="mt-2 p-3 rounded-xl bg-black/35 border border-white/10 overflow-x-auto max-h-72 text-[11px] leading-relaxed font-mono text-slate-300 whitespace-pre">
                  {t.test_output_tail}
                </pre>
              </details>
            )}
          </section>
        )}

        {/* Iterate */}
        {!closed && (
          <section className="rounded-xl bg-white/[0.02] border border-white/10 p-3 sm:p-4 space-y-2">
            <h4 className="text-[11px] uppercase tracking-wide text-slate-400">Iterar</h4>
            <textarea
              value={feedback}
              onChange={(e) => setFeedback(e.target.value)}
              rows={3}
              disabled={active}
              placeholder={active ? "Espera a que termine esta ejecución para iterar." : "Qué quieres que cambie o corrija (misma rama y PR)."}
              className="w-full rounded-lg bg-black/25 border border-white/10 px-2.5 py-1.5 text-sm text-white placeholder:text-slate-500 focus:outline-none focus:border-amber-400/50 resize-y disabled:opacity-50"
            />
            <div className="flex justify-end">
              <button
                type="button"
                onClick={() => runAction("continue", { feedback })}
                disabled={active || feedback.trim().length < 3 || Boolean(busyAction)}
                className="pressable inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-amber-500/20 hover:bg-amber-500/30 border border-amber-400/35 text-amber-50 text-xs font-medium disabled:opacity-40"
              >
                {busyAction === "continue" ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Send className="w-3.5 h-3.5" />}
                Iterar
              </button>
            </div>
          </section>
        )}

        {/* Timeline */}
        <section className="rounded-xl bg-white/[0.02] border border-white/10 p-3 sm:p-4">
          <h4 className="text-[11px] uppercase tracking-wide text-slate-400 mb-2">Actividad</h4>
          {events.length === 0 ? (
            <p className="text-xs text-slate-400">Sin eventos todavía.</p>
          ) : (
            <ol className="space-y-1.5">
              {events.map((ev) => (
                <li key={ev.id} className="flex gap-2 text-[11.5px] leading-snug">
                  <span className="shrink-0 font-mono text-[10.5px] text-slate-500 w-16">{formatTime(ev.at)}</span>
                  <span
                    className={`shrink-0 w-1.5 h-1.5 mt-1.5 rounded-full ${
                      ev.kind === "status" ? "bg-amber-300" : ev.kind === "tool" ? "bg-indigo-300" : ev.kind === "edit" ? "bg-emerald-300" : "bg-slate-400"
                    }`}
                    aria-hidden="true"
                  />
                  <span className={`min-w-0 break-words ${ev.kind === "tool" ? "font-mono text-slate-400" : "text-slate-200"}`}>{ev.message}</span>
                </li>
              ))}
            </ol>
          )}
        </section>
      </div>
    );
  };

  return (
    <DrawerShell open={open} onClose={onClose} labelledBy="workshop-drawer-title" maxWidthClass="max-w-5xl">
      <div className="flex items-center justify-between px-4 sm:px-6 py-4 sm:py-5 border-b border-white/10">
        <div className="flex items-center gap-3 min-w-0">
          {selectedId && (
            <button
              type="button"
              onClick={() => selectTask(null)}
              className="pressable md:hidden p-2 -ml-2 rounded-lg text-slate-300 hover:text-white hover:bg-white/5"
              aria-label="Volver a la lista de tareas"
            >
              <ArrowLeft className="w-4 h-4" />
            </button>
          )}
          <div className="w-9 h-9 shrink-0 rounded-xl bg-amber-500/15 border border-amber-400/25 flex items-center justify-center text-amber-300">
            <Hammer className="w-4 h-4" />
          </div>
          <div className="min-w-0">
            <h2 id="workshop-drawer-title" className="text-base font-medium text-white tracking-tight">
              Taller de Valencia
            </h2>
            <p className="text-xs text-slate-400 truncate">
              Ramas aisladas con tests, PR y CI · {activeCount > 0 ? `${activeCount} en marcha` : "nada en marcha"}
            </p>
          </div>
        </div>
        <div className="flex items-center gap-1.5">
          <button
            type="button"
            onClick={refresh}
            disabled={loading}
            className="pressable p-2 rounded-lg text-slate-400 hover:text-white hover:bg-white/5 transition-colors disabled:opacity-40"
            aria-label="Actualizar el Taller"
          >
            <RefreshCw className={`w-4 h-4 ${loading ? "animate-spin" : ""}`} />
          </button>
          <button
            type="button"
            onClick={onClose}
            className="pressable p-2 rounded-lg text-slate-400 hover:text-white hover:bg-white/5 transition-colors"
            aria-label="Cerrar el Taller"
          >
            <X className="w-4 h-4" />
          </button>
        </div>
      </div>

      {(error || flash) && (
        <div className="px-4 sm:px-6 pt-3 space-y-2">
          {error && (
            <p className="text-[11.5px] text-rose-200 bg-rose-500/10 border border-rose-400/25 rounded-lg px-3 py-2 flex items-start gap-2">
              <AlertTriangle className="w-3.5 h-3.5 shrink-0 mt-0.5" aria-hidden="true" />
              {error}
            </p>
          )}
          {flash && <p className="text-[11.5px] text-amber-100 bg-amber-500/10 border border-amber-400/25 rounded-lg px-3 py-2">{flash}</p>}
        </div>
      )}

      <div className="flex-1 min-h-0 flex">
        <div className={`${selectedId ? "hidden md:flex" : "flex"} flex-col w-full md:w-80 md:shrink-0 md:border-r border-white/10 min-h-0`}>{listPane}</div>
        <div className={`${selectedId ? "flex" : "hidden md:flex"} flex-1 flex-col min-h-0 overflow-y-auto px-4 sm:px-6 py-4`}>
          {selectedId ? (
            detail ? (
              renderDetail(detail)
            ) : (
              <div className="flex items-center gap-2 text-xs text-slate-400">
                <Loader2 className="w-3.5 h-3.5 animate-spin" aria-hidden="true" />
                Cargando tarea…
              </div>
            )
          ) : (
            <div className="m-auto max-w-sm text-center space-y-2">
              <Hammer className="w-6 h-6 mx-auto text-amber-300/80" aria-hidden="true" />
              <p className="text-sm text-slate-200">Elige una tarea para ver su progreso.</p>
              <p className="text-xs text-slate-400">
                Valencia programa en una rama aislada, ejecuta los tests, abre la PR y espera a la CI. Tú decides si iterar, mergear o descartar.
              </p>
            </div>
          )}
        </div>
      </div>
    </DrawerShell>
  );
};

export default WorkshopDrawer;
