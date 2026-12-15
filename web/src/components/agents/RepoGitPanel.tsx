import React, { useCallback, useEffect, useState } from "react";
import { ExternalLink, GitBranch, GitCommit, GitPullRequest, Loader2, RefreshCw } from "lucide-react";
import type { RepoGitPanelResponse } from "../../types";
import { EmptyState, IconButton, SectionLabel } from "../ui/kit";

/** Valencia's view of the repository: branch, pending changes, recent commits and their diff. Read-only. */
export const RepoGitPanel: React.FC = () => {
  const [repoGit, setRepoGit] = useState<RepoGitPanelResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState(false);

  const load = useCallback(async (path?: string, commit?: string) => {
    setLoading(true);
    setFailed(false);
    try {
      const params = new URLSearchParams();
      if (path) params.set("path", path);
      if (commit) params.set("commit", commit);
      const q = params.toString();
      const res = await fetch(`/api/repo/git${q ? `?${q}` : ""}`);
      if (res.ok) setRepoGit((await res.json()) as RepoGitPanelResponse);
      else setFailed(true);
    } catch {
      setFailed(true);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  if (!repoGit) {
    return loading ? (
      <div className="flex items-center justify-center py-10 text-fg-2">
        <Loader2 className="w-5 h-5 animate-spin" aria-hidden="true" />
      </div>
    ) : (
      <EmptyState icon={GitBranch} title={failed ? "No he podido leer el repositorio" : "Sin datos del repositorio"} />
    );
  }

  const chip = "inline-flex items-center gap-1.5 min-h-[32px] px-2.5 rounded-xl border text-xs";
  return (
    <div className="space-y-4 text-xs text-fg-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className={`${chip} border-line bg-surface text-fg font-mono-tabular`}>
            <GitBranch className="w-3.5 h-3.5" aria-hidden="true" />
            {repoGit.current_branch || "main"}
          </span>
          {repoGit.github_url && (
            <a href={repoGit.github_url} target="_blank" rel="noreferrer noopener" className={`${chip} border-line text-fg-2 hover:text-fg`}>
              <ExternalLink className="w-3.5 h-3.5" aria-hidden="true" /> {repoGit.github_repo || "GitHub"}
            </a>
          )}
          {repoGit.compare_url && (
            <a href={repoGit.compare_url} target="_blank" rel="noreferrer noopener" className={`${chip} border-accent/40 bg-accent/15 text-fg`}>
              <GitPullRequest className="w-3.5 h-3.5" aria-hidden="true" /> Abrir PR
            </a>
          )}
        </div>
        <IconButton label="Actualizar repositorio" onClick={() => void load()}>
          <RefreshCw className={`w-4 h-4 ${loading ? "animate-spin" : ""}`} aria-hidden="true" />
        </IconButton>
      </div>

      {repoGit.message && <p className="text-fg-2">{repoGit.message}</p>}

      {repoGit.changed_files && repoGit.changed_files.length > 0 && (
        <div className="space-y-2">
          <SectionLabel>Cambios sin confirmar ({repoGit.changed_files.length})</SectionLabel>
          <div className="space-y-1 max-h-48 overflow-y-auto">
            {repoGit.changed_files.map((f) => (
              <button
                key={f.path}
                type="button"
                onClick={() => void load(f.path)}
                className="pressable w-full text-left flex items-center justify-between gap-2 min-h-[36px] px-2.5 rounded-xl bg-fg/[0.03] hover:bg-fg/[0.07] border border-line focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70"
              >
                <span className="font-mono-tabular text-[11px] text-fg truncate">
                  <span className="text-ink-amber mr-1.5">{f.status}</span>
                  {f.path}
                </span>
                <span className="font-mono-tabular text-[10.5px] shrink-0">
                  <span className="text-ink-emerald">+{f.additions}</span> <span className="text-ink-rose">-{f.deletions}</span>
                </span>
              </button>
            ))}
          </div>
        </div>
      )}

      {repoGit.recent_commits && repoGit.recent_commits.length > 0 && (
        <div className="space-y-2">
          <SectionLabel>Últimos commits</SectionLabel>
          <div className="space-y-1 max-h-56 overflow-y-auto">
            {repoGit.recent_commits.slice(0, 8).map((c) => (
              <button
                key={c.hash}
                type="button"
                onClick={() => void load(undefined, c.hash)}
                className="pressable w-full text-left flex items-center justify-between gap-2 min-h-[36px] px-2.5 rounded-xl bg-fg/[0.02] hover:bg-fg/[0.06] border border-line focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70"
              >
                <span className="flex items-center gap-1.5 min-w-0">
                  <GitCommit className="w-3.5 h-3.5 text-fg-3 shrink-0" aria-hidden="true" />
                  <span className="font-mono-tabular text-[10.5px] text-ink-amber shrink-0">{c.hash}</span>
                  <span className="text-[12px] text-fg truncate">{c.message}</span>
                </span>
                <span className="font-mono-tabular text-[10.5px] text-fg-3 shrink-0">{c.date}</span>
              </button>
            ))}
          </div>
        </div>
      )}

      {repoGit.unified_diff && (
        <div className="space-y-2">
          <SectionLabel>Cambios ({repoGit.diff_target || "HEAD"})</SectionLabel>
          <pre className="rounded-2xl border border-line bg-well p-3 max-h-80 overflow-auto font-mono text-[10.5px] leading-relaxed whitespace-pre-wrap break-words">
            {repoGit.unified_diff
              .split("\n")
              .slice(0, 200)
              .map((ln, idx) => {
                const cls =
                  ln.startsWith("+") && !ln.startsWith("+++")
                    ? "text-ink-emerald"
                    : ln.startsWith("-") && !ln.startsWith("---")
                      ? "text-ink-rose"
                      : ln.startsWith("@@")
                        ? "text-ink-amber"
                        : ln.startsWith("diff --git")
                          ? "text-ink-indigo font-semibold"
                          : "text-fg-2";
                return (
                  <div key={idx} className={cls}>
                    {ln}
                  </div>
                );
              })}
          </pre>
        </div>
      )}
    </div>
  );
};

export default RepoGitPanel;
