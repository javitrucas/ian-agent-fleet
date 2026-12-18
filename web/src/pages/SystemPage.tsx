import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { BellRing, ChevronLeft, Cpu, Handshake, KeyRound, Layers, ListChecks, Plug, RefreshCw, ShieldAlert } from "lucide-react";
import { IconButton } from "../components/ui/kit";
import { PopoutButton } from "../components/windows/popout";
import { useResource } from "../components/system/useResource";
import { ApprovalsSection } from "../components/system/ApprovalsSection";
import { ActionLogSection } from "../components/system/ActionLogSection";
import { AttentionSection } from "../components/system/AttentionSection";
import { GrantsSection } from "../components/system/GrantsSection";
import { CapabilitiesSection } from "../components/system/CapabilitiesSection";
import { MemorySection } from "../components/system/MemorySection";
import { CommitmentsSection } from "../components/system/CommitmentsSection";
import { JobsSection } from "../components/system/JobsSection";
import type {
  ActionsResponse,
  ApprovalStats,
  ApprovalsResponse,
  AttentionNotification,
  AttentionOverview,
  CommitmentsResponse,
  ExecutorStats,
  GrantsResponse,
  LiveJobsResponse,
  McpResponse,
  MergesResponse,
  SkillsResponse,
  VerifyResult,
} from "../types/system";
import { plural } from "../utils/format";

type SectionId = "approvals" | "log" | "attention" | "grants" | "capabilities" | "memory" | "commitments" | "jobs";
type Tone = "alert" | "ok" | "idle";

interface SectionMeta {
  id: SectionId;
  title: string;
  /** Qué mola da color a la tesela en «Juguete». */
  mola: "ian" | "val" | "nat" | "eli";
  icon: React.ComponentType<{ className?: string }>;
}

const SECTIONS: SectionMeta[] = [
  { id: "approvals", title: "Aprobaciones pendientes", mola: "ian", icon: ShieldAlert },
  { id: "log", title: "Registro de acciones", mola: "val", icon: ListChecks },
  { id: "attention", title: "Atención", mola: "nat", icon: BellRing },
  { id: "grants", title: "Permisos permanentes", mola: "eli", icon: KeyRound },
  { id: "capabilities", title: "Capacidades", mola: "val", icon: Plug },
  { id: "memory", title: "Memoria", mola: "ian", icon: Layers },
  { id: "commitments", title: "Compromisos", mola: "nat", icon: Handshake },
  { id: "jobs", title: "Cola de trabajos", mola: "eli", icon: Cpu },
];
const NAV_NAME: Record<SectionId, string> = {
  approvals: "Aprobaciones",
  log: "Registro",
  attention: "Atención",
  grants: "Permisos",
  capabilities: "Capacidades",
  memory: "Memoria",
  commitments: "Compromisos",
  jobs: "Cola",
};

const STORE_KEY = "ian_system_section";
function readStored(): SectionId {
  try {
    const v = window.localStorage.getItem(STORE_KEY);
    if (v && SECTIONS.some((s) => s.id === v)) return v as SectionId;
  } catch {
    /* sin almacenamiento */
  }
  return "approvals";
}

/** `true` en móvil (< 768 px): ahí las secciones son una lista y ninguna está «seleccionada» hasta abrirla. */
function useIsMobile(): boolean {
  const query = "(max-width: 767px)";
  const [m, setM] = useState(() => typeof window !== "undefined" && window.matchMedia(query).matches);
  useEffect(() => {
    const mq = window.matchMedia(query);
    const on = () => setM(mq.matches);
    on();
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, []);
  return m;
}

/** «Sistema»: aprobaciones, registro de acciones, atención, permisos, capacidades, memoria, compromisos y cola. */
export const SystemPage: React.FC = () => {
  const [selected, setSelected] = useState<SectionId>(readStored);
  const isMobile = useIsMobile();
  const [detailOpen, setDetailOpen] = useState(false);
  const [statsDays, setStatsDays] = useState(30);
  const [onlyUndoable, setOnlyUndoable] = useState(false);
  const [limit, setLimit] = useState(50);
  const [showAllGrants, setShowAllGrants] = useState(false);

  const approvals = useResource<ApprovalsResponse>("/api/confirmations", 12_000);
  const stats = useResource<ApprovalStats>(`/api/confirmations/stats?days=${statsDays}`, 60_000);
  const actions = useResource<ActionsResponse>(`/api/actions?limit=${limit}&undoable=${onlyUndoable}`, 30_000);
  const verify = useResource<VerifyResult>("/api/actions/verify");
  const attention = useResource<AttentionOverview>("/api/attention", 30_000);
  const notifications = useResource<{ timezone?: string; notifications: AttentionNotification[] }>("/api/notifications", 60_000);
  const grants = useResource<GrantsResponse>(`/api/grants?active_only=${!showAllGrants}`, 60_000);
  const mcp = useResource<McpResponse>("/api/mcp", 60_000);
  const skills = useResource<SkillsResponse>("/api/skills", 120_000);
  const merges = useResource<MergesResponse>("/api/memory/merges?limit=50", 120_000);
  const commitments = useResource<CommitmentsResponse>("/api/commitments?limit=100", 60_000);
  const live = useResource<LiveJobsResponse>("/api/agents/live", 4_000);
  const executor = useResource<ExecutorStats>("/api/jobs/executor", 4_000);

  const tz = notifications.data?.timezone || attention.data?.config?.timezone || undefined;

  const select = useCallback((id: SectionId) => {
    setSelected(id);
    setDetailOpen(true);
    try {
      window.localStorage.setItem(STORE_KEY, id);
    } catch {
      /* sin almacenamiento */
    }
  }, []);

  // Al abrir el detalle en móvil, el foco y la vista saltan al título; al volver, a la lista.
  const headingRef = useRef<HTMLHeadingElement | null>(null);
  const navRef = useRef<HTMLElement | null>(null);
  const prevOpen = useRef(detailOpen);
  useEffect(() => {
    if (prevOpen.current === detailOpen) return;
    prevOpen.current = detailOpen;
    if (detailOpen) headingRef.current?.focus({ preventScroll: true });
    else navRef.current?.querySelector<HTMLButtonElement>(`[data-sec="${selected}"]`)?.focus({ preventScroll: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [detailOpen]);

  const summaries = useMemo(() => {
    const out: Record<SectionId, { line: string; badge?: number; tone: Tone }> = {
      approvals: { line: "Cargando…", tone: "idle" },
      log: { line: "Cargando…", tone: "idle" },
      attention: { line: "Cargando…", tone: "idle" },
      grants: { line: "Cargando…", tone: "idle" },
      capabilities: { line: "Cargando…", tone: "idle" },
      memory: { line: "Cargando…", tone: "idle" },
      commitments: { line: "Cargando…", tone: "idle" },
      jobs: { line: "Cargando…", tone: "idle" },
    };
    if (approvals.data) {
      const n = approvals.data.pending.length;
      out.approvals = { line: n ? `${n === 1 ? "1 espera" : `${n} esperan`} tu OK` : "Nada pendiente", badge: n || undefined, tone: n ? "alert" : "ok" };
    } else if (approvals.error) out.approvals = { line: "No se pudo cargar", tone: "idle" };

    if (verify.data) {
      out.log = verify.data.ok
        ? { line: verify.data.checked ? `Cadena verificada ✓ · ${plural(verify.data.checked, "entrada", "entradas")}` : "Cadena verificada ✓", tone: "ok" }
        : { line: "Cadena alterada", tone: "alert", badge: 1 };
    } else if (verify.error) out.log = { line: "No se pudo verificar", tone: "idle" };
    else if (actions.data) out.log = { line: plural(actions.data.actions.length, "acción reciente", "acciones recientes"), tone: "idle" };

    if (attention.data) {
      const q = attention.data.queued.length;
      out.attention = { line: `${plural(attention.data.pushes_today, "push", "pushes")} hoy · ${q} en cola`, tone: "idle" };
    } else if (attention.error) out.attention = { line: "No se pudo cargar", tone: "idle" };

    if (grants.data) {
      const n = grants.data.grants.filter((g) => g.active).length;
      out.grants = { line: n ? plural(n, "permiso activo", "permisos activos") : "Ian pregunta cada vez", tone: "idle" };
    } else if (grants.error) out.grants = { line: "No se pudo cargar", tone: "idle" };

    if (mcp.data || skills.data) {
      const pend = (mcp.data?.tools ?? []).filter((t) => t.status === "pending" || t.status === "changed").length;
      const sv = new Set([...(mcp.data?.servers ?? []).map((s) => s.server), ...(mcp.data?.tools ?? []).map((t) => t.server)]).size;
      const sk = skills.data?.skills.length ?? 0;
      out.capabilities = {
        line: pend ? `${plural(pend, "herramienta por aprobar", "herramientas por aprobar")}` : `${plural(sv, "servidor", "servidores")} · ${plural(sk, "skill", "skills")}`,
        badge: pend || undefined,
        tone: pend ? "alert" : "idle",
      };
    } else if (mcp.error && skills.error) out.capabilities = { line: "No se pudo cargar", tone: "idle" };

    if (merges.data) {
      const n = merges.data.merges.filter((m) => !m.undone).length;
      out.memory = { line: n ? plural(n, "fusión reciente", "fusiones recientes") : "Sin fusiones", tone: "idle" };
    } else if (merges.error) out.memory = { line: "No se pudo cargar", tone: "idle" };

    if (commitments.data) {
      const list = commitments.data.commitments;
      const overdue = list.filter((c) => c.status === "vencido" || (c.due_at && new Date(c.due_at).getTime() < Date.now())).length;
      out.commitments = {
        line: list.length ? `${plural(list.length, "abierto", "abiertos")}${overdue ? ` · ${overdue} vencido${overdue > 1 ? "s" : ""}` : ""}` : "Sin compromisos abiertos",
        badge: overdue || undefined,
        tone: overdue ? "alert" : "idle",
      };
    } else if (commitments.error) out.commitments = { line: "No se pudo cargar", tone: "idle" };

    if (live.data || executor.data) {
      const run = live.data?.running.length ?? executor.data?.running ?? 0;
      const q = live.data?.queued?.length ?? executor.data?.queued ?? 0;
      out.jobs = { line: run + q ? `${run} en curso · ${q} en cola` : "Nada en marcha", badge: run + q || undefined, tone: "idle" };
    } else if (live.error) out.jobs = { line: "No se pudo cargar", tone: "idle" };
    return out;
  }, [approvals.data, approvals.error, verify.data, verify.error, actions.data, attention.data, attention.error, grants.data, grants.error, mcp.data, mcp.error, skills.data, skills.error, merges.data, merges.error, commitments.data, commitments.error, live.data, live.error, executor.data]);

  const refreshAll = useCallback(() => {
    void Promise.all([approvals, stats, actions, verify, attention, notifications, grants, mcp, skills, merges, commitments, live, executor].map((r) => r.refresh()));
  }, [approvals, stats, actions, verify, attention, notifications, grants, mcp, skills, merges, commitments, live, executor]);
  const anyRefreshing = [approvals, stats, actions, attention, grants, mcp, commitments, live].some((r) => r.refreshing);

  const meta = SECTIONS.find((s) => s.id === selected) ?? SECTIONS[0];
  const Icon = meta.icon;

  const body = (() => {
    switch (selected) {
      case "approvals":
        return <ApprovalsSection approvals={approvals} stats={stats} statsDays={statsDays} onStatsDays={setStatsDays} />;
      case "log":
        return (
          <ActionLogSection
            actions={actions}
            verify={verify}
            onlyUndoable={onlyUndoable}
            onOnlyUndoable={(v) => {
              setOnlyUndoable(v);
              setLimit(50);
            }}
            limit={limit}
            onMore={() => setLimit((l) => Math.min(500, l + 50))}
            tz={tz}
          />
        );
      case "attention":
        return <AttentionSection attention={attention} notifications={notifications} />;
      case "grants":
        return <GrantsSection grants={grants} showAll={showAllGrants} onShowAll={setShowAllGrants} tz={tz} />;
      case "capabilities":
        return <CapabilitiesSection mcp={mcp} skills={skills} />;
      case "memory":
        return <MemorySection merges={merges} tz={tz} />;
      case "commitments":
        return <CommitmentsSection commitments={commitments} tz={tz} />;
      case "jobs":
        return <JobsSection live={live} executor={executor} />;
    }
  })();

  return (
    <section className="sys" data-sec={selected} data-detail={detailOpen ? "open" : "closed"} aria-label="Sistema">
      <header className="sys-head">
        <div className="min-w-0">
          <h1 className="sys-head__title font-display">Sistema</h1>
          <p className="sys-head__sub">Lo que Ian hace, lo que le has dejado hacer y cómo deshacerlo.</p>
        </div>
        <div className="flex items-center gap-1 shrink-0">
          <PopoutButton id="system" />
          <IconButton label="Actualizar todo" onClick={refreshAll}>
            <RefreshCw className={`w-4 h-4 ${anyRefreshing ? "animate-spin" : ""}`} aria-hidden="true" />
          </IconButton>
        </div>
      </header>

      <div className="sys-layout">
        <nav ref={navRef} className="sys-nav" aria-label="Secciones del sistema">
          <ul>
            {SECTIONS.map((s) => {
              const sm = summaries[s.id];
              const I = s.icon;
              return (
                <li key={s.id}>
                  <button
                    type="button"
                    className="sys-nav__item pressable"
                    data-sec={s.id}
                    data-mola={s.mola}
                    data-tone={sm.tone}
                    aria-current={selected === s.id && !isMobile ? "true" : undefined}
                    onClick={() => select(s.id)}
                  >
                    <span className="sys-nav__icon" aria-hidden="true">
                      <I className="w-[18px] h-[18px]" />
                    </span>
                    <span className="sys-nav__text">
                      <span className="sys-nav__name">
                        <span className="sys-nav__name-long">{s.title}</span>
                        <span className="sys-nav__name-short">{NAV_NAME[s.id]}</span>
                      </span>
                      <span className="sys-nav__line">{sm.line}</span>
                    </span>
                    {sm.badge ? (
                      <span className="sys-nav__badge font-mono-tabular" aria-label={`${sm.badge} pendientes`}>
                        {sm.badge}
                      </span>
                    ) : null}
                  </button>
                </li>
              );
            })}
          </ul>
        </nav>

        <div className="sys-detail" role="region" aria-labelledby="sys-detail-title" data-mola={meta.mola}>
          <div className="sys-detail__bar">
            <button type="button" className="sys-back pressable" onClick={() => setDetailOpen(false)}>
              <ChevronLeft className="w-4 h-4" aria-hidden="true" />
              Sistema
            </button>
            <span className="sys-detail__icon" aria-hidden="true">
              <Icon className="w-[18px] h-[18px]" />
            </span>
            <h2 id="sys-detail-title" ref={headingRef} tabIndex={-1} className="sys-detail__title font-display">
              {meta.title}
            </h2>
            <span className="sys-detail__line">{summaries[selected].line}</span>
          </div>
          <div className="sys-detail__body">{body}</div>
        </div>
      </div>
    </section>
  );
};
