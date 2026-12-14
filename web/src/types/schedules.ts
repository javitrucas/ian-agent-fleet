// Tipos de la API /api/schedules (src/interfaces/api_schedules.py).

export type ScheduleKind = "once" | "daily" | "weekly" | "interval" | "cron";
export type ScheduleAction = "prompt" | "flashcards_review" | "system";
export type ScheduleRunStatus = "running" | "ok" | "error" | "confirmation_required" | "skipped";

export interface ScheduleSpec {
  at?: string;
  time?: string;
  weekdays?: number[]; // 0 = lunes … 6 = domingo
  every_minutes?: number;
  start?: string;
  end?: string;
  anchor?: string;
  cron?: string;
}

export interface AgentSchedule {
  id: string;
  name: string;
  agent: string;
  agent_name: string;
  prompt: string;
  action: ScheduleAction;
  params: Record<string, unknown>;
  kind: ScheduleKind;
  spec: ScheduleSpec;
  enabled: boolean;
  deliver_telegram: boolean;
  deliver_web: boolean;
  next_run_at: string | null;
  next_run_local: string;
  next_run_local_iso: string | null;
  last_run_at: string | null;
  last_run_local: string;
  last_status: ScheduleRunStatus | null;
  last_summary: string | null;
  run_count: number;
  created_at: string;
  updated_at: string;
  created_by: string;
  description: string;
  running: boolean;
  timezone: string;
}

export interface ScheduleRun {
  id: number;
  schedule_id: string;
  started_at: string;
  finished_at: string | null;
  status: ScheduleRunStatus;
  summary: string;
  reply: string;
  error: string;
  trigger: "schedule" | "manual";
}

export interface SchedulesListResponse {
  schedules: AgentSchedule[];
  timezone: string;
}

export interface SchedulePreviewRun {
  at: string;
  local: string;
  label: string;
}

export interface SchedulePreviewResponse {
  kind: ScheduleKind;
  spec: ScheduleSpec;
  description: string;
  next_runs: SchedulePreviewRun[];
  timezone: string;
}

export interface ScheduleInput {
  name: string;
  prompt: string;
  kind: ScheduleKind;
  time?: string;
  weekdays?: number[];
  at?: string;
  every_minutes?: number;
  start?: string;
  end?: string;
  cron?: string;
  agent: string;
  action?: ScheduleAction;
  params?: Record<string, unknown>;
  enabled?: boolean;
  deliver_telegram: boolean;
  deliver_web?: boolean;
}
