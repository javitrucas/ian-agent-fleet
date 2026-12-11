// Types for "el Taller de Valencia" (autonomous engineering tasks, /api/engineering).

export type EngineeringTaskStatus =
  | "queued"
  | "preparing"
  | "coding"
  | "testing"
  | "fixing"
  | "committing"
  | "pushing"
  | "pr_open"
  | "ci_running"
  | "ready"
  | "ci_failed"
  | "tests_failed"
  | "needs_input"
  | "error"
  | "cancelled"
  | "merged"
  | "discarded";

export const ACTIVE_ENGINEERING_STATUSES: readonly EngineeringTaskStatus[] = [
  "queued",
  "preparing",
  "coding",
  "testing",
  "fixing",
  "committing",
  "pushing",
  "pr_open",
  "ci_running",
];

export interface EngineeringFileChange {
  path: string;
  additions: number;
  deletions: number;
}

export interface EngineeringTaskEvent {
  id: number;
  at: string;
  kind: string;
  message: string;
  data: Record<string, unknown>;
}

export interface EngineeringTask {
  id: string;
  title: string;
  instructions?: string;
  status: EngineeringTaskStatus;
  status_label: string;
  active: boolean;
  branch: string;
  base_branch: string;
  worktree_path?: string;
  engine: string;
  model: string;
  session_id?: string;
  created_at: string;
  updated_at: string;
  started_at: string;
  finished_at: string;
  summary: string;
  files_changed: EngineeringFileChange[];
  diffstat: string;
  test_status: string;
  test_output_tail: string;
  web_check_status: string;
  pr_number: number | null;
  pr_url: string;
  pr_draft: boolean;
  ci_status: string;
  ci_url: string;
  head_sha: string;
  remote_kind: string;
  note: string;
  error: string;
  iteration: number;
  fix_rounds: number;
  input_tokens: number;
  output_tokens: number;
  events?: EngineeringTaskEvent[];
}

export interface EngineeringTaskListResponse {
  tasks: EngineeringTask[];
  active: number;
}

export interface EngineeringTaskDiffResponse {
  task_id: string;
  branch: string;
  base_branch: string;
  diff: string;
  truncated: boolean;
  files_changed: EngineeringFileChange[];
  diffstat: string;
}

export interface EngineeringTaskCreatePayload {
  title: string;
  instructions: string;
  base_branch: string;
}
