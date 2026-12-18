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
  Send,
  Square,
  Trash2,
  XCircle,
} from "lucide-react";
import { DrawerShell } from "./uiMotion";
import { Button, DrawerHeader, IconButton, SectionLabel } from "./ui/kit";
import { fmtRelative, fmtTime, plural } from "../utils/format";
import { hasToolLabel, humanToolLabel } from "../utils/toolLabels";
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
import { statusLabel } from "../utils/workshop";

interface WorkshopPanelProps {
  /** Si es false el panel queda en reposo (no carga ni sondea). Por defecto, siempre activo. */
  open?: boolean;
  /** Sin `onClose` la cabecera no pinta la X (p. ej. dentro de una ventana flotante). */
  onClose?: () => void;
  authToken?: string;
  /** Pinta la cabecera propia. Por defecto sí. */
  showHeader?: boolean;
}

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
  queued: "bg-fg-3/15 text-fg border-fg-3/25",
  preparing: "bg-sky-500/15 text-ink-sky border-sky-400/25",
  coding: "bg-indigo-500/15 text-ink-indigo border-indigo-400/25",
  testing: "bg-amber-500/15 text-ink-amber border-amber-400/25",
  fixing: "bg-orange-500/15 text-ink-amber border-orange-400/25",
  committing: "bg-sky-500/15 text-ink-sky border-sky-400/25",
  pushing: "bg-sky-500/15 text-ink-sky border-sky-400/25",
  pr_open: "bg-ian/12 text-ink-indigo border-ian/30",
  ci_running: "bg-ian/12 text-ink-indigo border-ian/30",
  ready: "bg-emerald-500/15 text-ink-emerald border-emerald-400/25",
  ci_failed: "bg-rose-500/15 text-ink-rose border-rose-400/25",
  tests_failed: "bg-rose-500/15 text-ink-rose border-rose-400/25",
  needs_input: "bg-amber-500/15 text-ink-amber border-amber-400/25",
  error: "bg-rose-500/15 text-ink-rose border-rose-400/25",
  cancelled: "bg-fg-3/15 text-fg-2 border-fg-3/25",
  merged: "bg-emerald-500/20 text-ink-emerald border-emerald-400/35",
  discarded: "bg-fg-3/10 text-fg-2 border-fg-3/20",
};

const StatusPill: React.FC<{ task: Pick<EngineeringTask, "status" | "status_label"> }> = ({ task }) => (
  <span
    data-status={task.status}
    className={`drw-status inline-flex items-center gap-1 px-2 py-0.5 rounded-full border text-[11px] font-medium whitespace-nowrap ${
      STATUS_STYLE[task.status] || STATUS_STYLE.queued
    }`}
  >
    {isActive(task.status) && <Loader2 className="w-3 h-3 animate-spin" aria-hidden="true" />}
    {statusLabel(task)}
  </span>
);

function testsBadge(status: string): { label: string; cls: string; icon: React.ReactNode } {
  if (status === "passed")
    return { label: "Tests correctos", cls: "text-ink-emerald bg-emerald-500/15 border-emerald-400/25", icon: <CheckCircle2 className="w-3.5 h-3.5" /> };
  if (!status) return { label: "Sin tests", cls: "text-fg-2 bg-fg/[0.04] border-line", icon: <CircleDot className="w-3.5 h-3.5" /> };
  const TESTS: Record<string, string> = { failed: "Tests fallidos", error: "Error en los tests", running: "Tests en curso", skipped: "Tests omitidos" };
  return { label: TESTS[status] || "Tests fallidos", cls: "text-ink-rose bg-rose-500/15 border-rose-400/25", icon: <XCircle className="w-3.5 h-3.5" /> };
}

function ciBadge(status: string): { label: string; cls: string } {
  switch (status) {
    case "success":
      return { label: "Comprobaciones correctas", cls: "text-ink-emerald bg-emerald-500/15 border-emerald-400/25" };
    case "failure":
      return { label: "Comprobaciones fallidas", cls: "text-ink-rose bg-rose-500/15 border-rose-400/25" };
    case "pending":
      return { label: "Comprobaciones en curso", cls: "text-ink-indigo bg-ian/12 border-ian/30" };
    case "":
      return { label: "Sin comprobaciones", cls: "text-fg-2 bg-fg/[0.04] border-line" };
    default:
      return { label: `Comprobaciones: ${status}`, cls: "text-fg-2 bg-fg/[0.04] border-line" };
  }
}

function formatWhen(iso: string): string {
  if (!iso || Number.isNaN(Date.parse(iso))) return "—";
  return fmtRelative(iso);
}

function formatTime(iso: string): string {
  if (!iso || Number.isNaN(Date.parse(iso))) return "—";
  return fmtTime(iso);
}

const FIELD =
  "drw-field mt-1 w-full min-h-[40px] rounded-xl bg-popover border border-line px-3 py-2 text-sm text-fg placeholder:text-fg-3 focus:outline-none focus:border-accent/50 focus-visible:ring-2 focus-visible:ring-accent/40";

/**
 * Contenido del Taller de Valencia, sin marco de cajón: lo monta `WorkshopDrawer` (superposición)
 * y podrá montarlo una ventana flotante. Solo depende de `/api/engineering/*`.
 */
export const WorkshopPanel: React.FC<WorkshopPanelProps> = ({ open = true, onClose, authToken, showHeader = true }) => {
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
      setFlash("Tarea lanzada. Valencia te avisará al terminar (aquí y por Telegram).");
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
        setFlash(String(res.message || "Fusionada. Al subirse a main se lanzan las comprobaciones y el despliegue en el servidor."));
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
      setError(err instanceof Error ? err.message : "No se pudieron cargar los cambios.");
    } finally {
      setDiffLoading(false);
    }
  };

  const activeCount = tasks.filter((t) => isActive(t.status)).length;
  const canCreate = draft.title.trim().length > 0 && draft.instructions.trim().length >= 10;

  // Con el panel de detalle visible (escritorio), selecciona la primera tarea al abrir.
  const autoSelectedRef = useRef(false);
  useEffect(() => {
    if (!open) {
      autoSelectedRef.current = false;
      return;
    }
    if (autoSelectedRef.current || selectedRef.current || tasks.length === 0) return;
    autoSelectedRef.current = true;
    if (typeof window !== "undefined" && window.matchMedia("(min-width: 768px)").matches) selectTask(tasks[0].id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, tasks]);

  const listPane = (
    <div className="drw-list flex flex-col min-h-0 h-full">
      <div className="drw-list__head px-4 sm:px-5 py-3 border-b border-line space-y-3">
        <Button
          variant="primary"
          className="w-full justify-between"
          onClick={() => setComposerOpen((v) => !v)}
          aria-expanded={composerOpen}
        >
          <span className="inline-flex items-center gap-1.5">
            <Plus className="w-4 h-4" aria-hidden="true" />
            Nueva tarea
          </span>
          <ChevronDown className={`w-4 h-4 transition-transform ${composerOpen ? "rotate-180" : ""}`} aria-hidden="true" />
        </Button>
        {composerOpen && (
          <form onSubmit={submitTask} className="space-y-2">
            <label className="block text-xs text-fg-2">
              Título
              <input
                value={draft.title}
                onChange={(e) => setDraft({ ...draft, title: e.target.value })}
                maxLength={140}
                placeholder="Ej.: Añadir exportación CSV de gastos"
                className={FIELD}
              />
            </label>
            <label className="block text-xs text-fg-2">
              Instrucciones
              <textarea
                value={draft.instructions}
                onChange={(e) => setDraft({ ...draft, instructions: e.target.value })}
                rows={6}
                placeholder="Qué hay que cambiar, dónde, cómo saber que está bien y qué tests añadir."
                className={`${FIELD} resize-y`}
              />
            </label>
            <div className="flex items-end gap-2">
              <label className="block flex-1 text-xs text-fg-2">
                Rama base
                <input
                  value={draft.base_branch}
                  onChange={(e) => setDraft({ ...draft, base_branch: e.target.value })}
                  className={`${FIELD} font-mono-tabular`}
                />
              </label>
              <Button type="submit" variant="primary" disabled={!canCreate || submitting}>
                {submitting ? <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" /> : <Play className="w-4 h-4" aria-hidden="true" />}
                Lanzar
              </Button>
            </div>
            <p className="text-[11px] text-fg-3 leading-snug">
              Se trabaja en una rama aparte: nunca toca main ni el servidor hasta que tú la fusiones.
            </p>
          </form>
        )}
      </div>
      <div className="flex-1 overflow-y-auto px-3 sm:px-4 py-3 space-y-2">
        {tasks.length === 0 && !loading && (
          <div className="drw-card rounded-2xl bg-fg/[0.02] border border-line p-5 text-center space-y-1">
            <p className="text-sm text-fg">Aún no hay tareas.</p>
            <p className="text-xs text-fg-2">Pídeselas a Valencia en el chat o lanza una desde aquí.</p>
          </div>
        )}
        {tasks.map((t) => (
          <button
            key={t.id}
            type="button"
            onClick={() => selectTask(t.id)}
            aria-current={selectedId === t.id ? "true" : undefined}
            data-status={t.status}
            className={`pressable drw-task-item w-full text-left rounded-xl border px-3 py-2.5 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70 ${
              selectedId === t.id ? "bg-accent/10 border-accent/40" : "bg-fg/[0.02] border-line hover:bg-fg/[0.05]"
            }`}
          >
            <div className="flex items-start justify-between gap-2">
              <span className="text-sm text-fg leading-snug line-clamp-2">{t.title}</span>
              <StatusPill task={t} />
            </div>
            <div className="mt-1.5 flex items-center gap-x-2 text-[11px] text-fg-2 min-w-0">
              <span className="font-mono-tabular shrink-0">#{t.id}</span>
              <span className="inline-flex items-center gap-1 min-w-0" title={t.branch}>
                <GitBranch className="w-3 h-3 shrink-0" aria-hidden="true" />
                <span className="font-mono-tabular truncate">{t.branch || "—"}</span>
              </span>
              <span className="inline-flex items-center gap-1 shrink-0 ml-auto">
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
    const mergeHint = active
      ? "Se podrá fusionar cuando Valencia termine."
      : !t.pr_number
        ? "No se puede fusionar: no hay PR en GitHub (falta el token o el repositorio remoto)."
        : t.ci_status !== "success"
          ? "Se podrá fusionar cuando las comprobaciones estén en verde."
          : t.test_status !== "passed"
            ? "No se puede fusionar: los tests no han pasado."
            : "";
    const events = [...(t.events || [])].reverse().slice(0, 60);

    return (
      <div className="drw-detail space-y-4">
        <div className="drw-detail__head space-y-2">
          <div className="flex items-start justify-between gap-3">
            <h3 className="font-display text-lg text-fg font-semibold leading-snug">{t.title}</h3>
            <StatusPill task={t} />
          </div>
          <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
            <span
              className="px-2 py-0.5 rounded-md bg-fg/[0.05] border border-line text-ink-indigo inline-flex items-center gap-1 min-w-0 max-w-full"
              title={t.branch}
            >
              <GitBranch className="w-3 h-3 shrink-0" aria-hidden="true" />
              <span className="font-mono-tabular truncate max-w-[16rem]">{t.branch || "—"}</span>
            </span>
            <span className="text-fg-3">desde</span>
            <span className="font-mono-tabular px-2 py-0.5 rounded-md bg-fg/[0.03] border border-line text-fg-2">{t.base_branch}</span>
            <span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-md border ${tb.cls}`}>
              {tb.icon}
              {tb.label}
            </span>
            {t.ci_url ? (
              <a href={t.ci_url} target="_blank" rel="noreferrer" className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-md border hover:brightness-110 ${cb.cls}`}>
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
                className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md border border-ian/30 bg-ian/10 text-ink-indigo hover:brightness-110"
              >
                <GitPullRequest className="w-3 h-3" aria-hidden="true" />
                PR #{t.pr_number}
                {t.pr_draft ? " (borrador)" : ""}
              </a>
            )}
          </div>
          <p className="text-[11px] text-fg-3">
            #{t.id} · {plural(t.iteration || 1, "iteración", "iteraciones")} · motor {t.engine}
            {t.model ? ` · ${t.model}` : ""} · {formatWhen(t.updated_at)}
          </p>
          {t.note && <p data-kind="warn" className="drw-note text-xs text-ink-amber bg-amber-500/10 border border-amber-400/20 rounded-xl px-3 py-2">{t.note}</p>}
          {t.error && (
            <p data-kind="error" className="drw-note text-xs text-ink-rose bg-rose-500/10 border border-rose-400/25 rounded-xl px-3 py-2 whitespace-pre-wrap">{t.error}</p>
          )}
        </div>

        {/* Acciones */}
        {!closed && (
          <div className="space-y-1.5">
            <div className="flex flex-wrap gap-2">
              {active && (
                <Button icon={Square} onClick={() => runAction("cancel")} disabled={Boolean(busyAction)}>
                  Cancelar
                </Button>
              )}
              <Button
                variant="primary"
                icon={GitMerge}
                onClick={() => {
                  setConfirmMerge(true);
                  setConfirmDiscard(false);
                }}
                disabled={!mergeable || Boolean(busyAction)}
                aria-describedby={!mergeable && mergeHint ? `merge-hint-${t.id}` : undefined}
              >
                Fusionar
              </Button>
              {!active && (
                <Button
                  variant="danger"
                  icon={Trash2}
                  onClick={() => {
                    setConfirmDiscard(true);
                    setConfirmMerge(false);
                  }}
                  disabled={Boolean(busyAction)}
                >
                  Descartar
                </Button>
              )}
            </div>
            {!mergeable && mergeHint && (
              <p id={`merge-hint-${t.id}`} className="text-xs text-fg-2 flex items-start gap-1.5">
                <AlertTriangle className="w-3.5 h-3.5 shrink-0 mt-0.5 text-ink-amber" aria-hidden="true" />
                {mergeHint}
              </p>
            )}
          </div>
        )}

        {confirmMerge && (
          <div className="drw-note rounded-xl border border-amber-400/35 bg-amber-500/10 p-3 space-y-2" data-kind="warn" role="alertdialog" aria-label="Confirmar fusión">
            <p className="text-xs text-ink-amber flex items-start gap-2">
              <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" aria-hidden="true" />
              <span>
                Se fusionará la PR #{t.pr_number} en <span className="font-mono-tabular">{t.base_branch}</span> en un solo commit. Al subirse a
                main se lanzan las comprobaciones y el despliegue automático en el servidor.
              </span>
            </p>
            <div className="flex gap-2 justify-end">
              <Button variant="ghost" onClick={() => setConfirmMerge(false)}>
                No
              </Button>
              <Button variant="primary" onClick={() => runAction("merge", { method: "squash" })} disabled={Boolean(busyAction)}>
                {busyAction === "merge" ? <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" /> : <GitMerge className="w-4 h-4" aria-hidden="true" />}
                Sí, fusionar y desplegar
              </Button>
            </div>
          </div>
        )}
        {confirmDiscard && (
          <div className="drw-note rounded-xl border border-rose-400/35 bg-rose-500/10 p-3 space-y-2" data-kind="error" role="alertdialog" aria-label="Confirmar descarte">
            <p className="text-xs text-ink-rose">Se cerrará la PR (si existe) y se borrarán la rama remota y la copia de trabajo. No se puede deshacer.</p>
            <div className="flex gap-2 justify-end">
              <Button variant="ghost" onClick={() => setConfirmDiscard(false)}>
                No
              </Button>
              <Button variant="danger" onClick={() => runAction("discard")} disabled={Boolean(busyAction)}>
                {busyAction === "discard" ? <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" /> : <Trash2 className="w-4 h-4" aria-hidden="true" />}
                Sí, descartar
              </Button>
            </div>
          </div>
        )}

        {/* Resumen */}
        <section className="drw-card rounded-2xl bg-surface border border-line p-4 space-y-2" data-tone="amber">
          <SectionLabel>Resumen de Valencia</SectionLabel>
          {t.summary ? (
            <MarkdownContent
              content={t.summary}
              className="text-sm text-fg [&_h1]:text-sm [&_h2]:text-sm [&_h3]:text-sm [&_h4]:text-sm"
            />
          ) : (
            <p className="text-sm text-fg-2">{active ? "Trabajando… el resumen aparecerá al terminar." : "Sin resumen."}</p>
          )}
        </section>

        {/* Archivos y cambios */}
        {(t.files_changed?.length || 0) > 0 && (
          <section className="drw-card rounded-2xl bg-surface border border-line p-4 space-y-2" data-tone="indigo">
            <SectionLabel right={t.diffstat ? <span className="text-[11px] text-fg-2 font-mono-tabular">{t.diffstat}</span> : undefined}>
              Archivos
            </SectionLabel>
            <ul className="space-y-1">
              {t.files_changed.map((f) => (
                <li key={f.path} className="flex items-center justify-between gap-2 text-xs font-mono-tabular">
                  <span className="inline-flex items-center gap-1.5 text-fg min-w-0" title={f.path}>
                    <FileCode2 className="w-3 h-3 text-ink-indigo shrink-0" aria-hidden="true" />
                    <span className="truncate">{f.path}</span>
                  </span>
                  <span className="shrink-0">
                    <span className="text-ink-emerald">+{f.additions}</span> <span className="text-ink-rose">-{f.deletions}</span>
                  </span>
                </li>
              ))}
            </ul>
            {diff ? (
              <div className="rounded-xl border border-line bg-well -mx-1">
                <CodeDiffArtifact payload={{ diff: diff.diff, branch: diff.branch }} />
                {diff.truncated && <p className="px-4 pb-3 text-[11px] text-fg-3">Cambios recortados (~200 KB).</p>}
              </div>
            ) : (
              <Button size="sm" onClick={loadDiff} disabled={diffLoading}>
                {diffLoading ? <Loader2 className="w-3.5 h-3.5 animate-spin" aria-hidden="true" /> : <FileCode2 className="w-3.5 h-3.5" aria-hidden="true" />}
                Ver cambios
              </Button>
            )}
          </section>
        )}

        {/* Verificación */}
        {(t.test_status || t.test_output_tail) && (
          <section className="drw-card rounded-2xl bg-surface border border-line p-4 space-y-2" data-tone="emerald">
            <SectionLabel
              right={
                <span className="text-[11px] text-fg-2">
                  {t.fix_rounds ? plural(t.fix_rounds, "ronda de corrección", "rondas de corrección") : ""}
                  {t.web_check_status ? `${t.fix_rounds ? " · " : ""}web: ${t.web_check_status}` : ""}
                </span>
              }
            >
              Verificación
            </SectionLabel>
            <span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-md border text-xs ${tb.cls}`}>
              {tb.icon}
              {tb.label}
            </span>
            {t.test_output_tail && (
              <details className="group">
                <summary className="cursor-pointer text-xs text-fg-2 hover:text-fg select-none min-h-[32px] flex items-center">Ver salida de los tests</summary>
                <pre className="mt-2 p-3 rounded-xl bg-well border border-line overflow-x-auto max-h-72 text-[11px] leading-relaxed font-mono text-fg-2 whitespace-pre">
                  {t.test_output_tail}
                </pre>
              </details>
            )}
          </section>
        )}

        {/* Iterar */}
        {!closed && (
          <section className="drw-card rounded-2xl bg-surface border border-line p-4 space-y-2" data-tone="sky">
            <SectionLabel>Pedir cambios</SectionLabel>
            <textarea
              value={feedback}
              onChange={(e) => setFeedback(e.target.value)}
              rows={3}
              disabled={active}
              aria-label="Qué quieres que cambie"
              placeholder={active ? "Espera a que termine esta ejecución para pedir cambios." : "Qué quieres que cambie o corrija (misma rama y PR)."}
              className={`${FIELD} mt-0 resize-y disabled:opacity-50`}
            />
            <div className="flex justify-end">
              <Button
                variant="primary"
                onClick={() => runAction("continue", { feedback })}
                disabled={active || feedback.trim().length < 3 || Boolean(busyAction)}
              >
                {busyAction === "continue" ? <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" /> : <Send className="w-4 h-4" aria-hidden="true" />}
                Enviar
              </Button>
            </div>
          </section>
        )}

        {/* Actividad */}
        <section className="drw-card rounded-2xl bg-surface border border-line p-4 space-y-2" data-tone="rose">
          <SectionLabel>Actividad</SectionLabel>
          {events.length === 0 ? (
            <p className="text-xs text-fg-2">Sin actividad todavía.</p>
          ) : (
            <ol className="space-y-1.5">
              {events.map((ev) => (
                <li key={ev.id} className="flex gap-2 text-xs leading-snug">
                  <span className="shrink-0 font-mono-tabular text-[11px] text-fg-3 w-12">{formatTime(ev.at)}</span>
                  <span
                    className={`shrink-0 w-1.5 h-1.5 mt-1.5 rounded-full ${
                      ev.kind === "status" ? "bg-accent" : ev.kind === "tool" ? "bg-ian" : ev.kind === "edit" ? "bg-emerald-500" : "bg-fg-3"
                    }`}
                    aria-hidden="true"
                  />
                  {ev.kind === "tool" && hasToolLabel(ev.message) ? (
                    <span className="min-w-0 break-words text-fg-2 first-letter:uppercase" title={ev.message}>
                      {humanToolLabel(ev.message)}
                    </span>
                  ) : (
                    <span className={`min-w-0 break-words ${ev.kind === "tool" ? "font-mono text-fg-2" : "text-fg"}`}>{ev.message}</span>
                  )}
                </li>
              ))}
            </ol>
          )}
        </section>
      </div>
    );
  };

  return (
    <div className="drw-panel flex-1 min-h-0 flex flex-col" data-drawer="workshop">
      {showHeader ? (
        <DrawerHeader
          id="workshop-drawer-title"
          icon={Hammer}
          tint="indigo"
          title="Taller de Valencia"
          subtitle={`Cambios en ramas aparte, con tests y revisión · ${activeCount > 0 ? `${activeCount} en marcha` : "nada en marcha"}`}
          actions={
            selectedId ? (
              <IconButton label="Volver a la lista de tareas" className="md:hidden" onClick={() => selectTask(null)}>
                <ArrowLeft className="w-4 h-4" aria-hidden="true" />
              </IconButton>
            ) : undefined
          }
          onRefresh={refresh}
          refreshing={loading}
          onClose={onClose}
          popout="workshop"
        />
      ) : (
        selectedId && (
          <div className="px-4 pt-3 md:hidden">
            <Button size="sm" variant="ghost" icon={ArrowLeft} onClick={() => selectTask(null)}>
              Volver a la lista
            </Button>
          </div>
        )
      )}

      {(error || flash) && (
        <div className="px-4 sm:px-6 pt-3 space-y-2">
          {error && (
            <p data-kind="error" className="drw-note text-xs text-ink-rose bg-rose-500/10 border border-rose-400/25 rounded-xl px-3 py-2 flex items-start gap-2" role="alert">
              <AlertTriangle className="w-3.5 h-3.5 shrink-0 mt-0.5" aria-hidden="true" />
              {error}
            </p>
          )}
          {flash && (
            <p data-kind="ok" className="drw-note text-xs text-ink-emerald bg-emerald-500/10 border border-emerald-400/25 rounded-xl px-3 py-2" role="status">
              {flash}
            </p>
          )}
        </div>
      )}

      <div className="drw-split flex-1 min-h-0 flex">
        <div className={`drw-split__list ${selectedId ? "hidden md:flex" : "flex"} flex-col w-full md:w-80 md:shrink-0 md:border-r border-line min-h-0`}>{listPane}</div>
        <div className={`drw-split__detail drw-body ${selectedId ? "flex" : "hidden md:flex"} flex-1 flex-col min-h-0 overflow-y-auto px-4 sm:px-6 py-4`}>
          {selectedId ? (
            detail ? (
              renderDetail(detail)
            ) : (
              <div className="flex items-center gap-2 text-xs text-fg-2">
                <Loader2 className="w-3.5 h-3.5 animate-spin" aria-hidden="true" />
                Cargando tarea…
              </div>
            )
          ) : (
            <div className="m-auto max-w-sm text-center space-y-2">
              <Hammer className="w-6 h-6 mx-auto text-ink-indigo" aria-hidden="true" />
              <p className="text-sm text-fg">Elige una tarea para ver cómo va.</p>
              <p className="text-xs text-fg-2">
                Valencia programa en una rama aparte, pasa los tests, abre la PR y espera a las comprobaciones. Tú decides si pedir cambios, fusionar o descartar.
              </p>
            </div>
          )}
        </div>
      </div>
    </div>
  );
};

export const WorkshopDrawer: React.FC<WorkshopDrawerProps> = ({ open, onClose, authToken }) => (
  <DrawerShell open={open} onClose={onClose} labelledBy="workshop-drawer-title" maxWidthClass="max-w-5xl">
    <WorkshopPanel open={open} onClose={onClose} authToken={authToken} />
  </DrawerShell>
);

export default WorkshopDrawer;
