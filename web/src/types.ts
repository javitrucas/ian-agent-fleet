export type AvatarState = "idle" | "listening" | "thinking" | "working" | "speaking" | "error";

// Ian + his 3-agent team. Old messages may still carry retired ids (calendar, librarian…):
// they render as Ian (see profileFor).
export type AgentId = "orchestrator" | "engineer" | "graphics" | "browser" | "stt";

export type DrawerKind =
  | "calendar"
  | "notes"
  | "finances"
  | "schedules"
  | "workshop"
  | "backend"
  | "settings"
  | "notifications"
  | null;

/** Diseño de la web: la piel completa (materiales, formas, tipografía). */
export type DesignId = "teatro" | "vision" | "juguete" | "aero" | "dorfic";
/** Estructura de la interfaz (`<html data-design>`). Aero y DORFic son pieles (`data-skin`) sobre la de Juguete. */
export type DesignBase = Exclude<DesignId, "aero" | "dorfic">;
export type SkinId = Exclude<DesignId, DesignBase>;
export type TeatroThemeId = "dark" | "light";
export type VisionThemeId = "alba" | "medianoche" | "aurora" | "salvia";
export type JugueteThemeId = "crema" | "tinta" | "caramelo" | "mono";
/** Tema de color dentro de un diseño (ver `utils/design.ts`). */
export type AeroThemeId = "pradera" | "boreal" | "arrecife" | "abisal";
export type DorficThemeId = "estudio" | "acero";
export type ThemeId = TeatroThemeId | VisionThemeId | JugueteThemeId | AeroThemeId | DorficThemeId;
/** Esquema de color efectivo de un tema: lo que antes era `data-theme="light|dark"`. */
export type ColorScheme = "light" | "dark";
export type VoiceReplyPolicy = "match_input" | "always" | "never";
export type WritingTone = "cercano" | "equilibrado" | "directo";

export interface PendingConfirmation {
  confirmation_id: number;
  action_type: string;
  summary_text: string;
}

export type ArtifactType =
  | "chart"
  | "map"
  | "mermaid"
  | "kpi_grid"
  | "html_widget"
  | "code_diff"
  | "analysis";

export interface ArtifactAction {
  id: string;
  label: string;
  endpoint: string;
  method?: string;
  body?: Record<string, unknown>;
}

export interface ArtifactSpec {
  id: string;
  type: ArtifactType;
  title: string;
  subtitle?: string | null;
  agent?: string | null;
  payload: Record<string, unknown>;
  actions?: ArtifactAction[];
}

export interface VisualArtifactItem {
  artifact_id: string;
  title: string;
  kind: string;
  summary: string;
  html: string;
  svg: string;
  png_b64?: string | null;
  /** El historial lo manda sin `html` ni `png_b64` por peso: se piden aquí al acercarse a él. */
  deferred_url?: string;
  spec?: ArtifactSpec | null;
}

export interface LiveStepItem {
  id: string;
  label: string;
  agent?: string;
  tool?: string;
  status: "active" | "done" | "error";
  background?: boolean;
}

export interface LiveAgentJob {
  job_id: string;
  session_id: string;
  agent_name: string;
  task: string;
  mode: "foreground" | "background" | "subagent";
  parent_agent: string;
  is_subagent: boolean;
  role_name: string;
  model_name: string;
  status: "running" | "done" | "error" | "confirmation_required" | "cancelled";
  current_tool: string;
  started_at: string;
  finished_at: string;
  elapsed_ms: number;
  reply_preview: string;
  error: string;
  cancel_requested: boolean;
  steps: Array<{
    kind: string;
    tool: string;
    status: string;
    detail: string;
    elapsed_ms: number;
    at: string;
  }>;
  pending_confirmations: Array<{ confirmation_id: number; summary: string }>;
}

export interface LiveAgentsSnapshot {
  running: LiveAgentJob[];
  recent: LiveAgentJob[];
}

export interface ChatMessageRecord {
  id: number | string;
  role: "user" | "assistant";
  content: string;
  created_at: string;
  in_active_context: boolean;
  agent_id?: string;
  agents_used?: string[];
  visual_artifacts?: VisualArtifactItem[];
  execution_steps?: LiveStepItem[];
  tools_executed?: Array<{ agent: string; tool: string; status: string }>;
  audio_b64?: string | null;
  audio_mime?: string | null;
  is_voice?: boolean;
  /** Persisted link to `turn_traces` (assistant messages only). */
  turn_id?: string;
  /** Compact trace summary from /api/chat/history. */
  turn_summary?: TurnSummaryInfo;
  /** Full trace captured live from the SSE `trace` event. */
  trace?: TurnTrace | null;
}

export interface TurnSummaryInfo {
  route: string;
  routed_agent: string;
  total_ms: number;
  llm_calls: number;
  cost_usd: number;
  status: string;
  agents: string[];
  tool_count: number;
  error_count: number;
}

export interface MessageSearchResult {
  id: number;
  session_id: string;
  role: "user" | "assistant";
  created_at: string;
  agent_id?: string;
  conversation_title: string;
  snippet: string;
}

export interface ChatConversationItem {
  session_id: string;
  title: string;
  created_at: string;
  updated_at: string;
  message_count: number;
  last_message: string;
}

export interface ChatHistoryResponse {
  session_id: string;
  max_history_messages: number;
  count: number;
  messages: ChatMessageRecord[];
}

export interface AgentDetailResponse {
  id: string;
  name: string;
  profession: string;
  color: string;
  voice: string;
  rate: string;
  pitch: string;
  model: string;
  thinking_level?: string;
  description: string;
  skills: string[];
  /** `effect/confirm/taint_gated/grantable`: política de herramientas (src/core/tool_policy.py). */
  tools: Array<{ name: string; description: string; effect?: string; confirm?: boolean; taint_gated?: boolean; grantable?: boolean }>;
  custom_instructions?: string;
  system_prompt_preview?: string;
  learned_preferences: Array<{ id: number; scope: string; pref_key: string; rule_text: string; updated_at: string }>;
  live_jobs?: LiveAgentJob[];
  running_jobs?: LiveAgentJob[];
  recent_traces?: TurnTrace[];
  pending_confirmation?: PendingConfirmation | null;
  metrics: {
    runs_count: number;
    input_tokens: number;
    output_tokens: number;
    estimated_cost_usd: number;
    by_model: Array<{ model_name: string; runs_count: number; input_tokens: number; output_tokens: number }>;
    recent_runs: Array<{ model_name: string; input_tokens: number; output_tokens: number; summary: string; created_at: string }>;
    recent_tools: Array<{ tool_name: string; status: string; result_preview: string; created_at: string }>;
  };
}

export interface BackendOverviewResponse {
  services: {
    llm_mode: string;
    google_mode: string;
    telegram_configured: boolean;
    timezone: string;
    vault_path: string;
  };
  totals: {
    input_tokens: number;
    output_tokens: number;
    estimated_cost_usd: number;
    total_messages: number;
  };
  by_agent_model: Array<{
    agent_name: string;
    display_name: string;
    profession: string;
    color: string;
    model_name: string;
    runs_count: number;
    input_tokens: number;
    output_tokens: number;
    estimated_cost_usd: number;
  }>;
  recent_runs: Array<{
    agent_name: string;
    model_name: string;
    input_tokens: number;
    output_tokens: number;
    summary: string;
    created_at: string;
  }>;
  recent_tools: Array<{
    agent_name: string;
    tool_name: string;
    status: string;
    result_preview: string;
    created_at: string;
  }>;
  recent_traces?: TurnTrace[];
  context_snapshot?: {
    updated_at?: string;
    sections?: Record<string, string>;
    prompt_block?: string;
  };
  preferences: Array<{
    id: number;
    scope: string;
    pref_key: string;
    rule_text: string;
    evidence_count?: number;
    valid_from?: string;
    valid_until?: string;
    updated_at: string;
  }>;
  history_preferences?: Array<{
    id: number;
    scope: string;
    pref_key: string;
    rule_text: string;
    valid_until?: string;
    updated_at: string;
  }>;
  facts?: Array<{
    id: number;
    category: string;
    fact_key: string;
    summary: string;
    details: string;
    tags: string[];
    confidence: number;
    evidence_count: number;
    valid_from: string;
    valid_until: string;
    obsidian_path: string;
  }>;
  history_facts?: Array<{
    id: number;
    category: string;
    fact_key: string;
    summary: string;
    valid_until: string;
  }>;
}

export interface AgyUsageBucket {
  id: string;
  name: string;
  window: string;
  remaining_pct: number;
  used_pct: number;
  reset_time: string;
  description: string;
}

export interface AgyUsageGroup {
  name: string;
  description: string;
  buckets: AgyUsageBucket[];
}

export interface AgyUsageInfo {
  status: string;
  fetched_at?: string;
  description?: string;
  message?: string;
  groups: AgyUsageGroup[];
}

export interface ApiQuotaSummary {
  date_utc: string;
  hydrogen_daily_limit: number;
  hydrogen_used_today: number;
  hydrogen_remaining_today: number;
  hydrogen_remaining_pct: number;
  hydrogen_used_pct: number;
  by_model_today: Array<{
    model_name: string;
    runs_today: number;
    input_tokens_today: number;
    output_tokens_today: number;
  }>;
}

export interface AutonomyConfig {
  enabled: boolean;
  garmin_to_calendar: boolean;
  garmin_to_obsidian: boolean;
  garmin_notify: boolean;
  garmin_calendar_name: string;
  garmin_poll_minutes: number;
  outdoor_weather_alerts: boolean;
  gmail_triage_alerts: boolean;
  travel_from_email: boolean;
  default_city: string;
  has_webhook_secret?: boolean;
}

export interface AutonomyEventRecord {
  id: number;
  event_key: string;
  source: string;
  summary: string;
  metadata: Record<string, unknown>;
  created_at: string;
}

export interface AutonomyStatusResponse {
  config: AutonomyConfig;
  available_calendars: Array<{ id: string; name: string; primary?: boolean }>;
  recent_events: AutonomyEventRecord[];
}

export interface ModelCatalogOption {
  id: string;
  label: string;
  provider?: "agy_gemini" | "agy_claude" | "api_studio" | string;
}

export interface ThinkingLevelOption {
  id: string;
  label: string;
  short_label?: string;
}

export interface LiveQuotaModelState {
  id: string;
  provider: string;
  label: string;
  tier: "free" | "cheap" | "pro" | string;
  quota_note: string;
  status: "healthy" | "rpm_cooldown" | "overloaded_503" | "daily_exhausted" | "retired_404" | "unconfigured" | string;
  cooldown_remaining_sec: number;
  calls_today: number;
  successes_today: number;
  errors_429: number;
  errors_503: number;
  last_latency_ms: number;
  last_error: string;
}

export interface LiveQuotaSnapshot {
  recommended_model: string;
  recommended_label: string;
  under_pressure: boolean;
  healthy_free_count: number;
  last_model_used?: string;
  last_provider_used?: string;
  providers: Record<string, { configured: boolean; free_tier: boolean }>;
  models: LiveQuotaModelState[];
}

export interface RuntimeSettingsResponse {
  design: DesignId;
  theme: ThemeId;
  voice_reply_policy: VoiceReplyPolicy;
  writing_tone?: WritingTone;
  tts_max_chars: number;
  max_history_messages: number;
  max_tool_iterations?: number;
  orchestrator_model: string;
  specialist_model: string;
  agent_models: Record<string, string>;
  agent_thinking_levels?: Record<string, string>;
  engineer_sdk_model?: string;
  engineer_sdk_effort?: string;
  engineer_use_vertex?: boolean;
  groq_configured?: boolean;
  openrouter_configured?: boolean;
  groq_key_hint?: string;
  openrouter_key_hint?: string;
  groq_api_key?: string;
  openrouter_api_key?: string;
  live_quota?: LiveQuotaSnapshot | null;
  available_models: ModelCatalogOption[];
  available_sdk_models?: ModelCatalogOption[];
  available_thinking_levels?: ThinkingLevelOption[];
  agy_bridge_status?: {
    reachable: boolean;
    agy_installed: boolean;
    bridge_url: string;
    message: string;
  };
  agy_usage?: AgyUsageInfo;
  api_quota_summary?: ApiQuotaSummary;
  use_mock_google: boolean;
  use_mock_llm: boolean;
  /** Horario de avisos del servidor (solo lectura: se cambia en el .env). */
  attention?: AttentionSchedule;
}

export interface AttentionSchedule {
  /** "23:00-07:30" o "off". */
  quiet_hours: string;
  quiet_start: string;
  quiet_end: string;
  digest_times: string[];
  max_push_per_day: number;
}

export interface CalendarEventItem {
  id: string;
  title: string;
  start: string;
  end: string;
  description?: string;
  location?: string;
  calendar_name?: string;
  calendar_id?: string;
}

export interface CalendarResponse {
  mode: string;
  timezone: string;
  calendars?: Array<{ id: string; name: string }>;
  count: number;
  events: CalendarEventItem[];
  pending_confirmation?: PendingConfirmation | null;
}

/** Who wrote a note: the user, an agent on request, or an agent autonomously (`_ian/`). */
export type NoteOrigin = "personal" | "pedido" | "agente";

export interface NoteMetaItem {
  path: string;
  title?: string;
  tags: string[];
  updated: string;
  summary: string;
  origin?: NoteOrigin;
  author?: string;
  mtime?: number;
  excerpt?: string;
  aliases?: string[];
}

export interface NotesListResponse {
  folder: string;
  count: number;
  notes: NoteMetaItem[];
  folders: string[];
}

export interface NoteDetailResponse {
  status: string;
  path: string;
  origin?: NoteOrigin;
  author?: string;
  frontmatter: Record<string, unknown>;
  content: string;
  /** Exact file text and its hash (the editor saves against it). */
  raw?: string;
  hash?: string;
  mtime?: number;
}

export interface NoteGraphNode {
  id: string;
  title: string;
  folder: string;
  tags: string[];
  updated: string;
  summary: string;
  degree: number;
  origin?: NoteOrigin;
  author?: string;
}

export interface NoteGraphEdge {
  source: string;
  target: string;
  /** `wikilink` = written by a person (or on request); `agente` = automatic, reviewable. */
  kind: "wikilink" | "agente" | "tag";
  weight: number;
  reason?: string;
  score?: number;
  shared_tags?: string[];
}

export interface NotesGraphResponse {
  folder: string;
  nodes: NoteGraphNode[];
  edges: NoteGraphEdge[];
  tags: Array<{ tag: string; count: number }>;
}

export interface NoteRelationCard {
  path: string | null;
  title: string;
  origin?: NoteOrigin;
  summary?: string;
  reason?: string;
  score?: number;
  missing?: boolean;
}

export interface NoteRelationsResponse {
  status: string;
  path: string;
  origin: NoteOrigin;
  outgoing: NoteRelationCard[];
  backlinks: NoteRelationCard[];
  agent_links: NoteRelationCard[];
  unlinked_mentions: NoteRelationCard[];
  suggestions: NoteRelationCard[];
}

export interface NoteHistoryEntry {
  sha: string;
  author: string;
  date: string;
  subject: string;
  origin: NoteOrigin;
  agent: string;
}

export interface SankeyNode {
  id: string;
  label: string;
  column: number;
}

export interface SankeyLink {
  source: string;
  target: string;
  value: number;
}

export interface DailyTimelinePoint {
  day: number;
  daily_spend: number;
  cumulative_spend: number | null;
  hist_avg_cumulative: number;
}

export interface CategoryComparisonItem {
  category: string;
  macro_group: string;
  month_total: number;
  hist_avg: number;
  diff_eur: number;
  pct_of_total: number;
}

export interface WeeklyRhythmBucket {
  label: string;
  total: number;
  count: number;
  pct: number;
  avg_ticket: number;
}

export interface FinancesDashboardResponse {
  mode: string;
  selected_month: string;
  available_months: string[];
  kpis: {
    total_income: number;
    total_consumption: number;
    total_investment: number;
    net_savings: number;
    savings_rate_pct: number;
    daily_avg: number;
    hist_avg_income: number;
    hist_avg_consumption: number;
    hist_avg_daily: number;
    elapsed_days?: number;
    days_in_month?: number;
    hist_consumption_to_date?: number;
  };
  sankey: {
    nodes: SankeyNode[];
    links: SankeyLink[];
  };
  daily_timeline: DailyTimelinePoint[];
  category_comparison: CategoryComparisonItem[];
  weekly_rhythm: {
    weekday: WeeklyRhythmBucket;
    weekend: WeeklyRhythmBucket;
    no_spend_days: number;
    spend_days: number;
    total_days: number;
  };
  recent_transactions: Array<{
    fecha: string;
    concepto: string;
    categoria: string;
    importe: number;
    tipo: string;
    metodo: string;
  }>;
}

export interface NotificationItem {
  id: number;
  title: string;
  body: string;
  kind: string;
  source_agent: string;
  reminder_id: number | null;
  event_uid: string;
  link_path: string;
  is_read: boolean;
  created_at: string;
  /** Attention plane (optional: older servers do not send them). 1 = P1 … 4 = P4. */
  urgency?: number;
  topic?: string;
  snoozed_until?: string;
  feedback?: string;
}

export interface ReminderItem {
  id: number;
  title: string;
  notes: string;
  due_at: string;
  notify_before_minutes: number;
  status: "pending" | "notified" | "done" | string;
  completed_at?: string | null;
  obsidian_path: string;
  calendar_event_id: string;
  created_at: string;
  updated_at: string;
}

export interface NotificationsResponse {
  unread_count: number;
  notifications: NotificationItem[];
  reminders: ReminderItem[];
  timezone?: string;
}

export interface RepoGitChangedFile {
  status: string;
  path: string;
  additions: number;
  deletions: number;
}

export interface RepoGitCommitItem {
  hash: string;
  date: string;
  message: string;
}

export interface RepoGitPanelResponse {
  git_initialized: boolean;
  current_branch?: string;
  is_protected_branch?: boolean;
  branches?: string[];
  remote_url?: string;
  github_repo?: string;
  github_url?: string;
  compare_url?: string;
  gh_cli_available?: boolean;
  changed_files?: RepoGitChangedFile[];
  recent_commits?: RepoGitCommitItem[];
  unified_diff?: string;
  diff_target?: string;
  feature_plans?: Array<{
    slug: string;
    title: string;
    status: string;
    branch_name?: string;
    updated_at?: string;
  }>;
  message?: string;
}

export interface TraceSpan {
  span_id: string;
  name: string;
  kind: "routing" | "llm" | "tool" | "agent" | "tts" | string;
  agent: string;
  start_ms: number;
  duration_ms: number;
  tokens_in: number;
  tokens_out: number;
  model: string;
  status: string;
  detail: string;
}

export interface TurnTrace {
  turn_id: string;
  session_id: string;
  user_message: string;
  route: "direct_chat" | "single_agent" | "multi_agent" | string;
  routed_agent: string;
  total_ms: number;
  ttft_ms: number;
  llm_calls: number;
  tokens_in: number;
  tokens_out: number;
  estimated_cost_usd: number;
  status: string;
  created_at?: string;
  spans: TraceSpan[];
}
