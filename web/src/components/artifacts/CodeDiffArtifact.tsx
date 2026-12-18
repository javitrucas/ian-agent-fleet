import React, { useState } from "react";
import { CheckCircle2, FileCode2, Play, XCircle } from "lucide-react";
import type { ArtifactAction } from "../../types";

interface CodeDiffArtifactProps {
  payload: Record<string, unknown>;
  actions?: ArtifactAction[];
}

/** "✓ passed" / "3 failed" → texto en español; si es un mensaje propio, se respeta. */
function humanTestsResult(raw: string, passed: boolean): string {
  const clean = raw.replace(/[✓✔✗✘]/g, "").trim();
  if (!clean || /^(passed|ok|success|green)$/i.test(clean)) return passed ? "Tests correctos" : "Tests fallidos";
  if (/^(failed|failure|error|red)$/i.test(clean)) return clean.toLowerCase() === "error" ? "Error en los tests" : "Tests fallidos";
  const m = /^(\d+)\s+passed(?:[,\s]+(\d+)\s+failed)?/i.exec(clean);
  if (m) {
    const ok = Number(m[1]);
    const ko = Number(m[2] || 0);
    return ko ? `${ok} correctos, ${ko} fallidos` : `Tests correctos (${ok})`;
  }
  const f = /^(\d+)\s+failed/i.exec(clean);
  if (f) return `Tests fallidos (${f[1]})`;
  return clean;
}

export const CodeDiffArtifact: React.FC<CodeDiffArtifactProps> = ({ payload, actions }) => {
  const files = Array.isArray(payload.files) ? (payload.files as unknown[]).map(String) : [];
  const diff = String(payload.diff ?? "");
  const testsResult = String(payload.tests_result ?? payload.checks ?? "");
  const testsPassed = payload.tests_passed !== false;
  const testsLabel = humanTestsResult(testsResult, testsPassed);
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
      setActionStatus(resp.ok ? String(data.message || "Acción ejecutada correctamente.") : String(data.detail || "No se pudo completar la acción."));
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
            <span
              title={branch}
              className="art-chip font-mono-tabular px-2 py-0.5 rounded-md bg-fg/[0.05] border border-line text-ink-indigo truncate max-w-[18rem]"
            >
              {branch}
            </span>
          )}
          {testsResult && (
            <span
              className={`art-chip inline-flex items-center gap-1 px-2 py-0.5 rounded-md border ${
                testsPassed
                  ? "bg-emerald-500/15 text-ink-emerald border-emerald-400/25"
                  : "bg-rose-500/15 text-ink-rose border-rose-400/25"
              }`}
            >
              {testsPassed ? (
                <CheckCircle2 className="w-3.5 h-3.5" aria-hidden="true" />
              ) : (
                <XCircle className="w-3.5 h-3.5" aria-hidden="true" />
              )}
              {testsLabel}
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
                className="art-action pressable inline-flex items-center gap-1.5 min-h-[36px] px-3 py-1.5 rounded-xl font-medium bg-accent/20 hover:bg-accent/30 border border-accent/40 text-fg disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70"
              >
                <Play className="w-3 h-3" aria-hidden="true" />
                {runningId === act.id ? "Ejecutando…" : act.label}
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
              className="art-chip inline-flex items-center gap-1 font-mono-tabular text-[11px] px-2 py-0.5 rounded bg-fg/[0.04] border border-line text-fg-2"
            >
              <FileCode2 className="w-3 h-3 text-ink-indigo" aria-hidden="true" />
              {f}
            </span>
          ))}
        </div>
      )}

      {diff && (
        <pre className="art-diff p-3 rounded-xl bg-well border border-line overflow-x-auto max-h-72 text-[11px] leading-relaxed font-mono">
          {diff.split(/\r?\n/).map((line, i) => {
            const cls = line.startsWith("+") && !line.startsWith("+++")
              ? "text-ink-emerald"
              : line.startsWith("-") && !line.startsWith("---")
              ? "text-ink-rose"
              : line.startsWith("@@")
              ? "text-ink-amber"
              : "text-fg-2";
            return (
              <div key={i} className={cls}>
                {line || " "}
              </div>
            );
          })}
        </pre>
      )}

      {actionStatus && (
        <p className="text-[11px] text-ink-amber bg-amber-500/10 border border-amber-400/25 rounded-lg px-2.5 py-1.5">
          {actionStatus}
        </p>
      )}
    </div>
  );
};

export default CodeDiffArtifact;
