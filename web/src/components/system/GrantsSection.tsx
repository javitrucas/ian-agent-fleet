import React, { useCallback, useId, useState } from "react";
import { KeyRound, Loader2, Plus, ShieldCheck, Trash2, X } from "lucide-react";
import { Button, Segmented } from "../ui/kit";
import type { Grant, GrantDraft, GrantsResponse } from "../../types/system";
import { apiSend, errorText } from "./api";
import { ActionStatus, Chip, ConfirmButton, Empty, ErrorNotice, SkeletonRows } from "./parts";
import type { Resource } from "./useResource";
import { toolTitle, untilText, whenText } from "./text";

interface GrantsProps {
  grants: Resource<GrantsResponse>;
  showAll: boolean;
  onShowAll: (v: boolean) => void;
  tz?: string;
}

type Op = "prefix" | "equals" | "in";
interface ConstraintRow {
  arg: string;
  op: Op;
  value: string;
}

const ARG_HINTS: Record<string, string[]> = {
  delete_note: ["relative_path"],
  update_event: ["event_id", "calendar_id"],
  quick_reschedule: ["event_id", "calendar_id"],
  correct_expense: ["row_id", "categoria"],
};
const OP_LABEL: Record<Op, string> = { prefix: "empieza por", equals: "es igual a", in: "es uno de (separados por comas)" };

function constraintText(arg: string, rule: unknown): string {
  if (rule && typeof rule === "object") {
    const r = rule as Record<string, unknown>;
    if ("prefix" in r) return `${arg} empieza por «${String(r.prefix)}»`;
    if ("equals" in r) return `${arg} = «${String(r.equals)}»`;
    if ("in" in r && Array.isArray(r.in)) return `${arg} ∈ ${r.in.map(String).join(", ")}`;
  }
  return `${arg} = «${String(rule)}»`;
}

const PRESET_DAYS = [1, 7, 30];

const NewGrantForm: React.FC<{ tools: string[]; onCreated: (g: Grant | null) => void; onCancel: () => void }> = ({ tools, onCreated, onCancel }) => {
  const uid = useId();
  const [tool, setTool] = useState(tools[0] ?? "");
  const [days, setDays] = useState("7");
  const [maxPerDay, setMaxPerDay] = useState("10");
  const [note, setNote] = useState("");
  const [rows, setRows] = useState<ConstraintRow[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const daysN = Number(days.replace(",", "."));
  const maxN = Number(maxPerDay);
  const valid = tool && Number.isFinite(daysN) && daysN > 0 && daysN <= 30 && Number.isInteger(maxN) && maxN >= 1 && maxN <= 100;

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!valid || busy) return;
    const constraints: Record<string, unknown> = {};
    for (const r of rows) {
      const arg = r.arg.trim();
      const val = r.value.trim();
      if (!arg || !val) continue;
      constraints[arg] = r.op === "in" ? { in: val.split(",").map((s) => s.trim()).filter(Boolean) } : { [r.op]: val };
    }
    const body: GrantDraft = { tool, days: daysN, max_per_day: maxN, note: note.trim() };
    if (Object.keys(constraints).length) body.constraints = constraints;
    setBusy(true);
    setError("");
    try {
      const res = await apiSend<{ grant: Grant | null }>("POST", "/api/grants", body);
      onCreated(res.grant ?? null);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  const field = "sys-input";
  return (
    <form className="sys-form" onSubmit={submit} aria-label="Nuevo permiso permanente">
      <div className="sys-form__grid">
        <label className="sys-field" htmlFor={`${uid}-tool`}>
          <span>Herramienta</span>
          <select id={`${uid}-tool`} className={field} value={tool} onChange={(e) => setTool(e.target.value)}>
            {tools.map((t) => (
              <option key={t} value={t}>
                {toolTitle(t)} ({t})
              </option>
            ))}
          </select>
        </label>
        <div className="sys-field">
          <span id={`${uid}-days-l`}>Duración (días, máx. 30)</span>
          <div className="sys-field__row">
            <input
              aria-labelledby={`${uid}-days-l`}
              className={field}
              inputMode="decimal"
              value={days}
              onChange={(e) => setDays(e.target.value)}
              aria-invalid={!(daysN > 0 && daysN <= 30)}
            />
            {PRESET_DAYS.map((d) => (
              <button key={d} type="button" className="sys-preset pressable" aria-pressed={daysN === d} onClick={() => setDays(String(d))}>
                {d} {d === 1 ? "día" : "días"}
              </button>
            ))}
          </div>
        </div>
        <label className="sys-field" htmlFor={`${uid}-max`}>
          <span>Máximo por día (1–100)</span>
          <input
            id={`${uid}-max`}
            className={field}
            inputMode="numeric"
            value={maxPerDay}
            onChange={(e) => setMaxPerDay(e.target.value)}
            aria-invalid={!(Number.isInteger(maxN) && maxN >= 1 && maxN <= 100)}
          />
        </label>
        <label className="sys-field" htmlFor={`${uid}-note`}>
          <span>Nota (opcional)</span>
          <input id={`${uid}-note`} className={field} maxLength={200} value={note} onChange={(e) => setNote(e.target.value)} placeholder="Por qué lo permites" />
        </label>
      </div>

      <fieldset className="sys-fieldset">
        <legend>Restricciones (opcional)</legend>
        <p className="sys-muted">Solo se aplica si el argumento cumple la regla. Sin restricciones, vale para cualquier uso de la herramienta.</p>
        {rows.map((r, i) => (
          <div key={i} className="sys-constraint">
            <input
              className={field}
              list={`${uid}-args`}
              placeholder="argumento"
              aria-label={`Restricción ${i + 1}: argumento`}
              value={r.arg}
              onChange={(e) => setRows(rows.map((x, j) => (j === i ? { ...x, arg: e.target.value } : x)))}
            />
            <select
              className={field}
              aria-label={`Restricción ${i + 1}: regla`}
              value={r.op}
              onChange={(e) => setRows(rows.map((x, j) => (j === i ? { ...x, op: e.target.value as Op } : x)))}
            >
              {(Object.keys(OP_LABEL) as Op[]).map((o) => (
                <option key={o} value={o}>
                  {OP_LABEL[o]}
                </option>
              ))}
            </select>
            <input
              className={field}
              placeholder="valor"
              aria-label={`Restricción ${i + 1}: valor`}
              value={r.value}
              onChange={(e) => setRows(rows.map((x, j) => (j === i ? { ...x, value: e.target.value } : x)))}
            />
            <button type="button" className="sys-iconbtn pressable" aria-label={`Quitar la restricción ${i + 1}`} onClick={() => setRows(rows.filter((_, j) => j !== i))}>
              <X className="w-4 h-4" aria-hidden="true" />
            </button>
          </div>
        ))}
        <datalist id={`${uid}-args`}>
          {(ARG_HINTS[tool] ?? []).map((a) => (
            <option key={a} value={a} />
          ))}
        </datalist>
        <Button size="sm" variant="ghost" icon={Plus} onClick={() => setRows([...rows, { arg: ARG_HINTS[tool]?.[0] ?? "", op: "prefix", value: "" }])}>
          Añadir restricción
        </Button>
      </fieldset>

      {error && (
        <p className="sys-notice sys-notice--error" role="alert">
          {error}
        </p>
      )}
      <div className="sys-form__actions">
        <Button type="submit" variant="primary" icon={busy ? undefined : ShieldCheck} disabled={!valid || busy}>
          {busy && <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" />}
          Conceder permiso
        </Button>
        <Button variant="ghost" onClick={onCancel} disabled={busy}>
          Cancelar
        </Button>
      </div>
    </form>
  );
};

export const GrantsSection: React.FC<GrantsProps> = ({ grants, showAll, onShowAll, tz }) => {
  const [creating, setCreating] = useState(false);
  const [message, setMessage] = useState<{ tone: "ok" | "error"; text: string } | null>(null);
  const dismiss = useCallback(() => setMessage(null), []);

  const revoke = async (g: Grant) => {
    try {
      await apiSend("DELETE", `/api/grants/${g.id}`);
      setMessage({ tone: "ok", text: `Permiso revocado: ${toolTitle(g.tool)}. Ian volverá a preguntarte.` });
    } catch (err) {
      setMessage({ tone: "error", text: `No se pudo revocar: ${errorText(err)}` });
    } finally {
      await grants.refresh();
    }
  };

  const list = grants.data?.grants ?? [];
  const tools = grants.data?.grantable_tools ?? [];
  return (
    <div className="sys-stack">
      <p className="sys-intro">
        Un permiso permanente deja que Ian haga una acción reversible sin preguntarte, durante un tiempo y un número de veces al día. Nunca se usa si en esa conversación leyó contenido externo, y solo tú puedes crearlo o revocarlo.
      </p>
      <div className="sys-toolbar">
        <Segmented
          label="Qué permisos ver"
          size="sm"
          value={showAll ? "all" : "active"}
          onChange={(v) => onShowAll(v === "all")}
          options={[
            { id: "active", label: "Activos" },
            { id: "all", label: "Con los caducados" },
          ]}
        />
        {!creating && (
          <Button variant="primary" size="sm" icon={Plus} onClick={() => setCreating(true)} disabled={!tools.length} className="ml-auto">
            Nuevo permiso
          </Button>
        )}
      </div>

      <ActionStatus message={message} onDismiss={dismiss} />
      {creating && (
        <NewGrantForm
          tools={tools}
          onCancel={() => setCreating(false)}
          onCreated={async (g) => {
            setCreating(false);
            setMessage({ tone: "ok", text: g ? `Permiso concedido: ${toolTitle(g.tool)} hasta ${whenText(g.expires_at, tz)}.` : "Permiso concedido." });
            await grants.refresh();
          }}
        />
      )}
      {grants.error && <ErrorNotice error={grants.error} onRetry={() => void grants.refresh()} />}

      {grants.loading ? (
        <SkeletonRows rows={2} label="Cargando permisos" />
      ) : list.length === 0 ? (
        !grants.error && (
          <Empty
            icon={KeyRound}
            title="Ian te pregunta cada vez"
            hint="No hay permisos permanentes. Si apruebas siempre lo mismo, créalo aquí con un límite de tiempo y de usos."
            action={
              !creating && tools.length > 0 ? (
                <Button size="sm" icon={Plus} onClick={() => setCreating(true)}>
                  Crear el primero
                </Button>
              ) : undefined
            }
          />
        )
      ) : (
        <ul className="sys-list">
          {list.map((g) => {
            const cons = Object.entries(g.constraints || {});
            return (
              <li key={g.id} className={`sys-item sys-item--col ${g.active ? "" : "sys-item--dim"}`}>
                <div className="sys-item__row">
                  <span className="sys-item__icon" aria-hidden="true">
                    <KeyRound className="w-4 h-4" />
                  </span>
                  <div className="min-w-0 flex-1">
                    <p className="sys-item__title">{toolTitle(g.tool)}</p>
                    <p className="sys-item__meta">
                      {g.active ? `caduca ${untilText(g.expires_at)}` : g.revoked_at ? "revocado" : "caducado"} · hoy{" "}
                      {g.uses_day && new Date().toISOString().slice(0, 10) === g.uses_day ? g.uses_today : 0}/{g.max_per_day} · {g.uses_total} en total
                    </p>
                  </div>
                  {g.active ? (
                    <ConfirmButton
                      label="Revocar"
                      icon={Trash2}
                      variant="danger"
                      question="¿Revocar este permiso?"
                      confirmLabel="Sí, revocar"
                      ariaLabel={`Revocar el permiso: ${toolTitle(g.tool)}`}
                      onConfirm={() => revoke(g)}
                    />
                  ) : (
                    <Chip>{g.revoked_at ? "Revocado" : "Caducado"}</Chip>
                  )}
                </div>
                {(cons.length > 0 || g.note) && (
                  <div className="sys-item__chips">
                    {cons.map(([k, v]) => (
                      <Chip key={k} mono>
                        {constraintText(k, v)}
                      </Chip>
                    ))}
                    {g.note && <span className="sys-muted">{g.note}</span>}
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
};
