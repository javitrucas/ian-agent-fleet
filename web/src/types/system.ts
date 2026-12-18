/** Tipos de la página «Sistema»: reflejan las respuestas de `src/interfaces/api_agentic.py` y `/api/confirmations`. */
import type { LiveAgentJob as BaseLiveJob } from "../types";

/** Trabajo en vivo; el backend también emite «queued» e «interrupted», que el tipo base no lista. */
export type LiveAgentJob = Omit<BaseLiveJob, "status"> & { status: string };

/** Una aprobación pendiente (`GET /api/confirmations`). */
export interface PendingApproval {
  confirmation_id: number;
  session_id: string;
  action_type: string;
  summary_text: string;
  created_at: string;
}
export interface ApprovalsResponse {
  ttl_hours: number;
  pending: PendingApproval[];
}

export interface ApprovalStats {
  days: number;
  total: number;
  confirmed: number;
  cancelled: number;
  pending: number;
  approval_rate: number | null;
  median_seconds_to_approve: number | null;
  note: string;
}

export interface ActionEntry {
  id: number;
  created_at: string;
  session_id: string;
  turn_id: string;
  agent: string;
  tool: string;
  effect: string;
  verdict: string;
  args_json: string;
  taint_sources: string;
  approval_id: number | null;
  status: string;
  result: unknown;
  inverse: { op?: string; label?: string; [k: string]: unknown } | null;
  undone_at: string;
  undo_note: string;
  undoable: boolean;
}
export interface ActionsResponse {
  actions: ActionEntry[];
}
export interface VerifyResult {
  ok: boolean;
  checked: number;
  first_bad_id: number | null;
}
export interface UndoResult {
  status: string;
  message?: string;
  action_id?: number;
}

export interface AttentionQueueItem {
  id: number;
  notification_id: number | null;
  topic: string;
  urgency: number;
  title: string;
  body: string;
  mode: string;
  deliver_after: string;
  state: string;
  created_at: string;
}
export interface AttentionTopicStat {
  sent: number;
  useful: number;
  noise: number;
  noise_ratio: number;
  demoted: boolean;
}
/** Horarios de atención (los añade el backend; puede faltar en un backend sin reiniciar). */
export interface AttentionConfig {
  quiet_start: string | null;
  quiet_end: string | null;
  digest_times: string[];
  max_push_per_day: number;
  timezone: string;
  local_time?: string;
}
export interface AttentionOverview {
  topics: Record<string, AttentionTopicStat>;
  queued: AttentionQueueItem[];
  pushes_today: number;
  config?: AttentionConfig | null;
}

export interface Grant {
  id: number;
  tool: string;
  constraints: Record<string, unknown>;
  max_per_day: number;
  expires_at: string;
  created_at: string;
  revoked_at: string;
  uses_total: number;
  uses_day: string;
  uses_today: number;
  note: string;
  active: boolean;
}
export interface GrantsResponse {
  grants: Grant[];
  grantable_tools: string[];
}
export interface GrantDraft {
  tool: string;
  days: number;
  max_per_day: number;
  constraints?: Record<string, unknown>;
  note?: string;
}

export interface McpServer {
  server: string;
  transport: string;
  enabled: boolean;
  read_only: boolean;
  active: boolean;
  last_error: string;
}
export type McpToolStatus = "pending" | "approved" | "changed" | "disabled" | string;
export interface McpTool {
  server: string;
  tool: string;
  exposed_name: string;
  status: McpToolStatus;
  description: string;
  prev_description: string;
  fingerprint: string;
  read_only_hint: boolean | null;
  destructive_hint: boolean | null;
  configured: boolean;
  first_seen: string;
  approved_at: string | null;
}
export interface McpResponse {
  servers: McpServer[];
  tools: McpTool[];
}
export interface SkillInfo {
  name: string;
  description: string;
  truncated?: boolean;
}
export interface SkillsResponse {
  skills: SkillInfo[];
}

export interface MemoryMerge {
  id: number;
  kept_id: number;
  dropped_id: number;
  similarity: number;
  evidence_carried: number;
  merged_at: string;
  undone_at: string;
  undone: boolean;
  kept_key: string | null;
  kept_summary: string | null;
  dropped_key: string | null;
  dropped_summary: string | null;
}
export interface MergesResponse {
  count: number;
  merges: MemoryMerge[];
}

export interface Commitment {
  id: number;
  kind: "promesa_ian" | "promesa_usuario" | "esperando" | string;
  text: string;
  quote: string;
  counterparty: string;
  due_at: string | null;
  status: "abierto" | "vencido" | string;
  created_at: string;
  reminder_id: number | null;
}
export interface CommitmentsResponse {
  commitments: Commitment[];
}

export interface ExecutorStats {
  queued: number;
  running: number;
  max_workers: number;
}
export interface LiveJobsResponse {
  running: LiveAgentJob[];
  queued?: LiveAgentJob[];
  recent: LiveAgentJob[];
}

/** Notificación con los campos de la capa de atención (`GET /api/notifications`). */
export interface AttentionNotification {
  id: number;
  urgency?: number;
  topic?: string;
  snoozed_until?: string;
  feedback?: string;
  is_read: number;
  created_at: string;
}
