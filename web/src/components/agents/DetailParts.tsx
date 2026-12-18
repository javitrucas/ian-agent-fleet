import React, { useRef } from "react";
import { AlertTriangle, ArrowRight, Eye, Globe, Hand, KeyRound, Layers, MousePointerClick, PencilLine, Send, ShieldCheck, Trash2, type LucideIcon } from "lucide-react";
import { fmtNumber, plural } from "../../utils/format";
import { absTime, toolDisplayName } from "../../pages/agents/agentUtils";
import { failureReason, type ToolCallRecord } from "../../pages/agents/activityTypes";

/* ───────────── Pestañas de la ficha (Visión y Juguete): desplazables, con insignia de errores ───────────── */

export interface AgentTabDef<T extends string> {
  id: T;
  label: string;
  /** Insignia roja (p. ej. errores de hoy); lleva su propio texto accesible. */
  badge?: { count: number; label: string };
}

export function AgentTabs<T extends string>({
  tabs,
  value,
  onChange,
  label,
  idBase,
}: {
  tabs: ReadonlyArray<AgentTabDef<T>>;
  value: T;
  onChange: (v: T) => void;
  label: string;
  idBase: string;
}) {
  const ref = useRef<HTMLDivElement | null>(null);
  const onKey = (e: React.KeyboardEvent) => {
    const i = tabs.findIndex((t) => t.id === value);
    let n = -1;
    if (e.key === "ArrowRight") n = (i + 1) % tabs.length;
    else if (e.key === "ArrowLeft") n = (i - 1 + tabs.length) % tabs.length;
    else if (e.key === "Home") n = 0;
    else if (e.key === "End") n = tabs.length - 1;
    if (n < 0) return;
    e.preventDefault();
    onChange(tabs[n].id);
    window.requestAnimationFrame(() => ref.current?.querySelector<HTMLElement>(`[data-tab="${tabs[n].id}"]`)?.focus());
  };
  return (
    <div className="ag-tabs-scroll">
      <div ref={ref} role="tablist" aria-label={label} className="ag-tabs" onKeyDown={onKey}>
        {tabs.map((t) => (
          <button
            key={t.id}
            type="button"
            role="tab"
            id={`${idBase}-tab-${t.id}`}
            data-tab={t.id}
            aria-selected={t.id === value}
            aria-controls={`${idBase}-panel`}
            tabIndex={t.id === value ? 0 : -1}
            onClick={() => onChange(t.id)}
            className="ag-tab pressable"
          >
            {t.label}
            {t.badge && t.badge.count > 0 && (
              <span className="ag-tab__badge font-mono-tabular" aria-label={t.badge.label}>
                {t.badge.count}
              </span>
            )}
          </button>
        ))}
      </div>
    </div>
  );
}

/* ───────────── Herramientas usadas y fallidas ───────────── */

export interface ToolStat {
  name: string;
  count: number;
  errors: number;
}

/** Una fila por herramienta: usos, fallos y % de error; con fallos, un botón lleva al Registro filtrado. */
export const ToolHealthList: React.FC<{
  tools: ToolStat[];
  color: string;
  nameOf?: (name: string) => string;
  onShowErrors?: (name: string) => void;
}> = ({ tools, color, nameOf = toolDisplayName, onShowErrors }) => {
  const max = Math.max(1, ...tools.map((t) => t.count));
  return (
    <ul className="ag-toolhealth">
      {tools.map((t) => {
        const ok = Math.max(0, t.count - t.errors);
        const pct = t.count ? (100 * t.errors) / t.count : 0;
        return (
          <li key={t.name} className={t.errors ? "has-errors" : undefined}>
            <div className="ag-toolhealth__top">
              <span className="ag-toolhealth__name">
                <span className="first-letter:uppercase">{nameOf(t.name)}</span>
                <code className="font-mono-tabular">{t.name}</code>
              </span>
              <span className="ag-toolhealth__nums font-mono-tabular">
                <span>{plural(t.count, "uso", "usos")}</span>
                {t.errors > 0 ? (
                  <span className="is-bad">
                    <AlertTriangle className="w-3.5 h-3.5" aria-hidden="true" />
                    {plural(t.errors, "fallo", "fallos")} · {fmtNumber(pct, 0)} %
                  </span>
                ) : (
                  <span className="is-ok">sin fallos</span>
                )}
              </span>
            </div>
            <div
              className="ag-toolhealth__bar"
              role="img"
              aria-label={`${ok} correctas y ${t.errors} con error de ${t.count}`}
              style={{ width: `${(100 * t.count) / max}%` }}
            >
              <i className="is-ok" style={{ flexGrow: ok, background: color }} />
              {t.errors > 0 && <i className="is-bad" style={{ flexGrow: t.errors }} />}
            </div>
            {t.errors > 0 && onShowErrors && (
              <button type="button" className="ag-linkbtn pressable" onClick={() => onShowErrors(t.name)}>
                {t.errors === 1 ? "Ver el fallo" : `Ver los ${t.errors} fallos`}
                <ArrowRight className="w-3.5 h-3.5" aria-hidden="true" />
              </button>
            )}
          </li>
        );
      })}
    </ul>
  );
};

/** Últimos fallos con su causa (lo que dice el resultado de la herramienta). */
export const RecentFailures: React.FC<{ calls: ToolCallRecord[]; onOpenLog: () => void; limit?: number }> = ({ calls, onOpenLog, limit = 4 }) => {
  const errs = calls.filter((c) => c.is_error);
  if (errs.length === 0) {
    return (
      <p className="ag-allgood">
        <ShieldCheck className="w-4 h-4" aria-hidden="true" />
        Ninguna llamada ha fallado en las últimas {calls.length}.
      </p>
    );
  }
  return (
    <div className="space-y-2">
      <ul className="ag-failures">
        {errs.slice(0, limit).map((c) => (
          <li key={c.id}>
            <div className="ag-failures__top">
              <b className="first-letter:uppercase">{toolDisplayName(c.tool_name)}</b>
              <time dateTime={c.created_at}>{absTime(c.created_at)}</time>
            </div>
            <p className="ag-failures__why">{failureReason(c)}</p>
          </li>
        ))}
      </ul>
      <button type="button" className="ag-linkbtn pressable" onClick={onOpenLog}>
        {errs.length === 1 ? "Ver el fallo en el registro" : `Ver los ${errs.length} en el registro`}
        <ArrowRight className="w-3.5 h-3.5" aria-hidden="true" />
      </button>
    </div>
  );
};

/* ───────────── Permisos y efecto por herramienta (GET /api/agents/{id} → tools[]) ───────────── */

export interface ToolPolicyInfo {
  effect?: string;
  confirm?: boolean;
  taint_gated?: boolean;
  grantable?: boolean;
}

interface EffectDef {
  label: string;
  /** Etiqueta corta para el filtro. */
  short: string;
  icon: LucideIcon;
  tone: string;
  help: string;
}

/** Orden = el de la leyenda y el del filtro. */
const EFFECTS: Record<string, EffectDef> = {
  read: { label: "Lectura", short: "Lectura", icon: Eye, tone: "read", help: "Solo mira: no cambia nada." },
  write_reversible: { label: "Escritura reversible", short: "Escritura", icon: PencilLine, tone: "write", help: "Cambia algo que se puede deshacer (una nota, un evento…)." },
  write_irreversible: { label: "Irreversible", short: "Irreversible", icon: Trash2, tone: "danger", help: "Hace algo que no se puede deshacer." },
  outward: { label: "Hacia fuera", short: "Hacia fuera", icon: Send, tone: "out", help: "Sale del sistema: correo, publicaciones, despliegues." },
  interactive: { label: "Interactiva", short: "Interactiva", icon: MousePointerClick, tone: "ui", help: "Maneja una pantalla (por ejemplo, el navegador)." },
  meta: { label: "Orquestación", short: "Orquestación", icon: Layers, tone: "meta", help: "Coordina a otros agentes; no toca tus datos." },
};
const EFFECT_ORDER = Object.keys(EFFECTS);

const FLAG_HELP = {
  confirm: "Siempre te pide permiso antes de ejecutarse.",
  taint: "Te pide permiso si en este turno ha leído contenido de fuera (un correo, una web).",
  grant: "Puedes darle un permiso permanente en Sistema para que no pregunte cada vez.",
};

export function hasPolicy(p: ToolPolicyInfo | undefined): p is ToolPolicyInfo {
  return !!p && (p.effect !== undefined || p.confirm !== undefined || p.taint_gated !== undefined || p.grantable !== undefined);
}

const Chip: React.FC<{ tone: string; icon: LucideIcon; children: React.ReactNode; title?: string; ask?: boolean }> = ({ tone, icon: Icon, children, title, ask }) => (
  <span className={`ag-chip ${ask ? "is-ask" : ""}`} data-tone={tone} title={title}>
    <Icon className="w-3 h-3 shrink-0" aria-hidden="true" />
    {children}
  </span>
);

export const ToolPolicyChips: React.FC<{ policy: ToolPolicyInfo }> = ({ policy }) => {
  const eff = policy.effect ? EFFECTS[policy.effect] : undefined;
  return (
    <span className="ag-policy">
      {policy.effect && (eff ? <Chip tone={eff.tone} icon={eff.icon} title={eff.help}>{eff.label}</Chip> : <span className="ag-chip" data-tone="meta">{policy.effect}</span>)}
      {policy.confirm && <Chip tone="ask" icon={Hand} ask title={FLAG_HELP.confirm}>Pide aprobación</Chip>}
      {!policy.confirm && policy.taint_gated && <Chip tone="ask" icon={Globe} ask title={FLAG_HELP.taint}>Tras contenido externo</Chip>}
      {policy.grantable && <Chip tone="grant" icon={KeyRound} title={FLAG_HELP.grant}>Permiso permanente posible</Chip>}
    </span>
  );
};

/** Leyenda breve y plegable de las etiquetas de herramienta. */
export const ToolPolicyLegend: React.FC = () => (
  <details className="ag-legend">
    <summary>¿Qué significan las etiquetas?</summary>
    <dl>
      {EFFECT_ORDER.map((k) => (
        <div key={k}>
          <dt><Chip tone={EFFECTS[k].tone} icon={EFFECTS[k].icon}>{EFFECTS[k].label}</Chip></dt>
          <dd>{EFFECTS[k].help}</dd>
        </div>
      ))}
      <div><dt><Chip tone="ask" icon={Hand} ask>Pide aprobación</Chip></dt><dd>{FLAG_HELP.confirm}</dd></div>
      <div><dt><Chip tone="ask" icon={Globe} ask>Tras contenido externo</Chip></dt><dd>{FLAG_HELP.taint}</dd></div>
      <div><dt><Chip tone="grant" icon={KeyRound}>Permiso permanente posible</Chip></dt><dd>{FLAG_HELP.grant}</dd></div>
    </dl>
  </details>
);

/** Filtro por efecto (solo con los efectos que existen en la lista, con contador). */
export function ToolEffectFilter({ tools, value, onChange }: { tools: ReadonlyArray<ToolPolicyInfo>; value: string; onChange: (v: string) => void }) {
  const counts = new Map<string, number>();
  for (const t of tools) if (t.effect) counts.set(t.effect, (counts.get(t.effect) || 0) + 1);
  const present = EFFECT_ORDER.filter((k) => counts.has(k));
  if (present.length < 2) return null;
  const opts: Array<{ id: string; label: string; n: number; tone?: string }> = [
    { id: "all", label: "Todas", n: tools.length },
    ...present.map((k) => ({ id: k, label: EFFECTS[k].short, n: counts.get(k) || 0, tone: EFFECTS[k].tone })),
  ];
  return (
    <div role="group" aria-label="Filtrar herramientas por efecto" className="ag-efilter">
      {opts.map((o) => (
        <button key={o.id} type="button" className="ag-efilter__b pressable" data-tone={o.tone} aria-pressed={value === o.id} onClick={() => onChange(value === o.id && o.id !== "all" ? "all" : o.id)}>
          {o.label}
          <span className="font-mono-tabular">{o.n}</span>
        </button>
      ))}
    </div>
  );
}
