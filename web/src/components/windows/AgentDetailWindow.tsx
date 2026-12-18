import React, { Suspense, lazy, useEffect, useMemo, useState } from "react";
import { Loader2 } from "lucide-react";
import type { LiveAgentsSnapshot, RuntimeSettingsResponse } from "../../types";
import { groupJobsByAgent, type FleetAgent } from "../../pages/agents/agentUtils";

const AgentDetail = lazy(() => import("../../pages/agents/AgentDetail"));

interface Props {
  agentId: string;
  liveJobs: LiveAgentsSnapshot;
  activeAgents: string[];
  runtimeSettings: RuntimeSettingsResponse | null;
  onUpdateControl: (agentId: string, updates: { model?: string; thinkingLevel?: string }) => Promise<void>;
  onCancelJob: (jobId: string) => Promise<void>;
}

/** Detalle de un agente dentro de una ventana: lo mismo que ve la página «Agentes», con su propio scroll. */
export const AgentDetailWindow: React.FC<Props> = ({ agentId, liveJobs, activeAgents, runtimeSettings, onUpdateControl, onCancelJob }) => {
  const [agents, setAgents] = useState<FleetAgent[] | null>(null);
  useEffect(() => {
    let alive = true;
    fetch("/api/agents")
      .then((r) => (r.ok ? r.json() : { agents: [] }))
      .then((d) => alive && setAgents((d.agents || []) as FleetAgent[]))
      .catch(() => alive && setAgents([]));
    return () => {
      alive = false;
    };
  }, []);
  const jobs = useMemo(() => groupJobsByAgent(liveJobs).get(agentId), [liveJobs, agentId]);
  const working = (jobs?.running.length || 0) > 0 || activeAgents.includes(agentId);
  return (
    <div className="ian-win__scroll">
      <Suspense
        fallback={
          <div className="ian-win__loading">
            <Loader2 className="w-5 h-5 animate-spin" aria-hidden="true" />
          </div>
        }
      >
        <AgentDetail
          agentId={agentId}
          meta={agents?.find((a) => a.id === agentId)}
          jobs={jobs}
          working={working}
          embedded
          onBack={() => undefined}
          runtimeSettings={runtimeSettings}
          onUpdateControl={onUpdateControl}
          onCancelJob={onCancelJob}
        />
      </Suspense>
    </div>
  );
};
