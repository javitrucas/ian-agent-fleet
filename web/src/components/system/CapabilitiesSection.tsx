import React, { useCallback, useState } from "react";
import { Check, Plug, Puzzle, Sparkles } from "lucide-react";
import type { McpResponse, McpServer, McpTool, SkillsResponse } from "../../types/system";
import { apiSend, errorText } from "./api";
import { ActionStatus, Chip, ConfirmButton, Empty, ErrorNotice, SkeletonRows } from "./parts";
import type { Resource } from "./useResource";
import { plural } from "../../utils/format";

interface CapabilitiesProps {
  mcp: Resource<McpResponse>;
  skills: Resource<SkillsResponse>;
}

const TOOL_STATUS: Record<string, { label: string; tone: "ok" | "warn" | "bad" | "neutral" }> = {
  pending: { label: "Pendiente de aprobar", tone: "warn" },
  changed: { label: "Ha cambiado: revisa", tone: "warn" },
  approved: { label: "Aprobada", tone: "ok" },
  disabled: { label: "Desactivada", tone: "neutral" },
};

const ToolRow: React.FC<{ t: McpTool; onAct: (t: McpTool, kind: "approve" | "disable") => Promise<void> }> = ({ t, onAct }) => {
  const st = TOOL_STATUS[t.status] ?? { label: t.status, tone: "neutral" as const };
  const needsDecision = t.status === "pending" || t.status === "changed";
  return (
    <li className={`sys-mcptool ${needsDecision ? "sys-mcptool--pending" : ""}`}>
      <div className="sys-item__row">
        <div className="min-w-0 flex-1">
          <p className="sys-item__title font-mono-tabular">{t.tool}</p>
          <p className="sys-item__meta">
            Huella <code>{(t.fingerprint || "").slice(0, 10) || "—"}</code>
            {t.read_only_hint === true && " · dice ser solo de lectura"}
            {t.destructive_hint === true && " · dice ser destructiva"}
          </p>
        </div>
        <Chip tone={st.tone}>{st.label}</Chip>
      </div>
      {t.description && <p className="sys-mcptool__desc">{t.description}</p>}
      {t.status === "changed" && t.prev_description && (
        <p className="sys-mcptool__prev">
          <b>Antes decía:</b> {t.prev_description}
        </p>
      )}
      <div className="sys-item__actions">
        {t.status !== "approved" && (
          <ConfirmButton
            label={t.status === "disabled" ? "Volver a activar" : "Aprobar"}
            icon={Check}
            variant="primary"
            question={`¿Dejar que Ian use ${t.tool}?`}
            confirmLabel="Sí, aprobar"
            ariaLabel={`Aprobar la herramienta ${t.tool} de ${t.server}`}
            onConfirm={() => onAct(t, "approve")}
          />
        )}
        {t.status !== "disabled" && (
          <ConfirmButton
            label="Desactivar"
            variant="secondary"
            question={`¿Bloquear ${t.tool}?`}
            confirmLabel="Sí, desactivar"
            ariaLabel={`Desactivar la herramienta ${t.tool} de ${t.server}`}
            onConfirm={() => onAct(t, "disable")}
          />
        )}
      </div>
    </li>
  );
};

const ServerCard: React.FC<{
  server: McpServer | null;
  name: string;
  tools: McpTool[];
  onAct: (t: McpTool, kind: "approve" | "disable") => Promise<void>;
  onServer: (name: string, kind: "approve" | "disable") => Promise<void>;
}> = ({ server, name, tools, onAct, onServer }) => {
  const pendingN = tools.filter((t) => t.status === "pending" || t.status === "changed").length;
  const state = !server ? { label: "Sin configurar", tone: "neutral" as const } : !server.enabled ? { label: "Desactivado", tone: "neutral" as const } : server.active ? { label: "Conectado", tone: "ok" as const } : { label: "Sin conexión", tone: "warn" as const };
  return (
    <li className="sys-mcp">
      <div className="sys-item__row">
        <span className="sys-item__icon" aria-hidden="true">
          <Plug className="w-4 h-4" />
        </span>
        <div className="min-w-0 flex-1">
          <p className="sys-item__title font-mono-tabular">{name}</p>
          <p className="sys-item__meta">
            {server ? `${server.transport}${server.read_only ? " · solo lectura" : ""}` : "Hay herramientas guardadas, pero el servidor ya no está en la configuración"} ·{" "}
            {plural(tools.length, "herramienta", "herramientas")}
          </p>
        </div>
        <Chip tone={state.tone}>{state.label}</Chip>
      </div>
      {server?.last_error && (
        <p className="sys-notice sys-notice--error" role="note">
          Último error: {server.last_error}
        </p>
      )}
      <div className="sys-item__actions">
        {pendingN > 0 && (
          <ConfirmButton
            label={`Aprobar las ${pendingN} pendientes`}
            icon={Check}
            variant="primary"
            question={`¿Aprobar ${plural(pendingN, "herramienta", "herramientas")} de ${name}?`}
            confirmLabel="Sí, aprobar"
            onConfirm={() => onServer(name, "approve")}
          />
        )}
        {server && server.enabled && (
          <ConfirmButton
            label="Desactivar servidor"
            question={`¿Bloquear todo ${name}?`}
            confirmLabel="Sí, desactivar"
            onConfirm={() => onServer(name, "disable")}
          />
        )}
      </div>
      {tools.length > 0 && (
        <ul className="sys-mcptools">
          {tools.map((t) => (
            <ToolRow key={t.exposed_name || `${t.server}/${t.tool}`} t={t} onAct={onAct} />
          ))}
        </ul>
      )}
    </li>
  );
};

export const CapabilitiesSection: React.FC<CapabilitiesProps> = ({ mcp, skills }) => {
  const [message, setMessage] = useState<{ tone: "ok" | "error"; text: string } | null>(null);
  const dismiss = useCallback(() => setMessage(null), []);

  const act = async (server: string, tool: string | null, kind: "approve" | "disable") => {
    try {
      await apiSend("POST", `/api/mcp/${encodeURIComponent(server)}/${kind}`, tool ? { tool } : {});
      setMessage({ tone: "ok", text: `${kind === "approve" ? "Aprobado" : "Desactivado"}: ${tool ? `${server} · ${tool}` : server}.` });
    } catch (err) {
      setMessage({ tone: "error", text: `No se pudo ${kind === "approve" ? "aprobar" : "desactivar"}: ${errorText(err)}` });
    } finally {
      await mcp.refresh();
    }
  };

  const servers = mcp.data?.servers ?? [];
  const tools = mcp.data?.tools ?? [];
  const names = Array.from(new Set([...servers.map((s) => s.server), ...tools.map((t) => t.server)]));
  const skillList = skills.data?.skills ?? [];

  return (
    <div className="sys-stack">
      <ActionStatus message={message} onDismiss={dismiss} />

      <section className="sys-sub" aria-label="Servidores MCP">
        <h3 className="sys-sub__title">Servidores MCP</h3>
        {tools.some((t) => t.read_only_hint !== null || t.destructive_hint !== null) && (
          <p className="sys-muted">Las pistas «solo lectura» y «destructiva» las declara el propio servidor: no son una garantía.</p>
        )}
        {mcp.error && <ErrorNotice error={mcp.error} onRetry={() => void mcp.refresh()} compact />}
        {mcp.loading ? (
          <SkeletonRows rows={2} label="Cargando servidores" />
        ) : names.length === 0 ? (
          !mcp.error && (
            <Empty
              icon={Plug}
              title="Ningún servidor MCP conectado"
              hint="Cuando conectes uno, sus herramientas aparecerán aquí y no podrán usarse hasta que las apruebes tú una a una."
            />
          )
        ) : (
          <ul className="sys-list">
            {names.map((n) => (
              <ServerCard
                key={n}
                name={n}
                server={servers.find((s) => s.server === n) ?? null}
                tools={tools.filter((t) => t.server === n)}
                onAct={(t, k) => act(t.server, t.tool, k)}
                onServer={(s, k) => act(s, null, k)}
              />
            ))}
          </ul>
        )}
      </section>

      <section className="sys-sub" aria-label="Skills instaladas">
        <h3 className="sys-sub__title">Skills instaladas</h3>
        {skills.error && <ErrorNotice error={skills.error} onRetry={() => void skills.refresh()} compact />}
        {skills.loading ? (
          <SkeletonRows rows={2} label="Cargando skills" />
        ) : skillList.length === 0 ? (
          !skills.error && (
            <Empty
              icon={Puzzle}
              title="Aún no hay skills instaladas"
              hint="Una skill es una carpeta con un SKILL.md que Ian carga cuando la necesita. Las que añadas aparecerán aquí."
            />
          )
        ) : (
          <ul className="sys-list">
            {skillList.map((s) => (
              <li key={s.name} className="sys-item">
                <span className="sys-item__icon" aria-hidden="true">
                  <Sparkles className="w-4 h-4" />
                </span>
                <div className="min-w-0 flex-1">
                  <p className="sys-item__title">{s.name}</p>
                  {s.description && <p className="sys-item__meta sys-item__meta--wrap">{s.description}</p>}
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
};
