import React, { useState } from "react";
import { CheckCircle2, FileCode2, Play, XCircle } from "lucide-react";
import type { ArtifactAction } from "../../types";

interface CodeDiffArtifactProps {
  payload: Record<string, unknown>;
  actions?: ArtifactAction[];
}

export const CodeDiffArtifact: React.FC<CodeDiffArtifactProps> = ({ payload, actions }) => {
  const files = Array.isArray(payload.files) ? (payload.files as unknown[]).map(String) : [];
  const diff = String(payload.diff ?? "");
  const testsResult = String(payload.tests_result ?? payload.checks ?? "");
  const testsPassed = payload.tests_passed !== false;
  const branch = String(payload.branch ?? "");
  const [actionStatus, setActionStatus] = useState<string | null>(null);
  const [runningId, setRunningId] = useState<string | null>(null);

  const runAction = async (act: ArtifactAction) => {
    if (runningId) return;
    setRunningId(act.id);
    setActionStatus(null);
    try {
      const resp = await fetch(act.endpoint, {
        method: act.method || "POST",
        headers: { "Content-Type": "application/json" },
        body: act.body ? JSON.stringify(act.body) : undefined,
      });
      const data = await resp.json().catch(() => ({}));
      setActionStatus(resp.ok ? String(data.message || "Acción ejecutada correctamente.") : String(data.detail || "Error ejecutando acción."));
    } catch {
      setActionStatus("No se pudo conectar con el servidor.");
    } finally {
      setRunningId(null);
    }
  };

  return (
    <div className="p-3.5 sm:p-4 space-y-3 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          {branch && (
            <span className="font-mono-tabular px-2 py-0.5 rounded-md bg-white/[0.05] border border-white/10 text-amber-200">
              {branch}
            </span>
          )}
          {testsResult && (
            <span
              className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-md border ${
                testsPassed
                  ? "bg-emerald-500/15 text-emerald-200 border-emerald-400/25"
                  : "bg-rose-500/15 text-rose-200 border-rose-400/25"
              }`}
            >
              {testsPassed ? (
                <CheckCircle2 className="w-3.5 h-3.5" aria-hidden="true" />
              ) : (
                <XCircle className="w-3.5 h-3.5" aria-hidden="true" />
              )}
              {testsResult}
            </span>
          )}
        </div>
        {actions && actions.length > 0 && (
          <div className="flex flex-wrap gap-1.5">
            {actions.map((act) => (
              <button
                key={act.id}
                type="button"
                disabled={Boolean(runningId)}
                onClick={() => runAction(act)}
                className="pressable inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg font-medium bg-amber-500/20 hover:bg-amber-500/30 border border-amber-400/35 text-amber-100 disabled:opacity-50"
              >
                <Play className="w-3 h-3" aria-hidden="true" />
                {runningId === act.id ? "Ejecutando..." : act.label}
              </button>
            ))}
          </div>
        )}
      </div>

      {files.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {files.map((f) => (
            <span
              key={f}
              className="inline-flex items-center gap-1 font-mono-tabular text-[11px] px-2 py-0.5 rounded bg-white/[0.04] border border-white/8 text-slate-300"
            >
              <FileCode2 className="w-3 h-3 text-indigo-300" aria-hidden="true" />
              {f}
            </span>
          ))}
        </div>
      )}

      {diff && (
        <pre className="p-3 rounded-xl bg-black/35 border border-white/10 overflow-x-auto max-h-72 text-[11px] leading-relaxed font-mono">
          {diff.split(/\r?\n/).map((line, i) => {
            const cls = line.startsWith("+") && !line.startsWith("+++")
              ? "text-emerald-300"
              : line.startsWith("-") && !line.startsWith("---")
              ? "text-rose-300"
              : line.startsWith("@@")
              ? "text-amber-300"
              : "text-slate-300";
            return (
              <div key={i} className={cls}>
                {line || " "}
              </div>
            );
          })}
        </pre>
      )}

      {actionStatus && (
        <p className="text-[11px] text-amber-200 bg-amber-500/10 border border-amber-400/25 rounded-lg px-2.5 py-1.5">
          {actionStatus}
        </p>
      )}
    </div>
  );
};

export default CodeDiffArtifact;
