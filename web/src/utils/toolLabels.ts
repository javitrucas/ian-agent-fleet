/**
 * Etiquetas humanas para los pasos en vivo del chat. El backend emite nombres técnicos de
 * herramienta (`summarize_expenses`); al usuario le mostramos qué está haciendo el agente.
 */
const TOOL_LABELS: Record<string, string> = {
  // Claudia · agenda, correo, tiempo y mapas
  list_events: "revisando la agenda",
  check_availability: "comprobando disponibilidad",
  find_free_slots: "buscando huecos libres",
  create_event: "creando el evento",
  update_event: "preparando el cambio del evento",
  quick_reschedule: "preparando la reprogramación",
  delete_event: "preparando el borrado del evento",
  search_emails: "buscando en el correo",
  read_email: "leyendo el correo",
  send_email: "preparando el correo",
  get_weather_forecast: "consultando la previsión",
  check_outdoor_conditions: "evaluando el tiempo para salir",
  get_weather_at_time: "consultando el tiempo a esa hora",
  geocode_place: "localizando el lugar",
  search_places: "buscando sitios cercanos",
  calculate_route: "calculando la ruta",
  reverse_geocode: "identificando la ubicación",
  get_user_current_location: "mirando dónde estás",
  create_route_map: "dibujando el mapa",
  // Jaime · finanzas
  get_sheet_metadata: "abriendo la hoja de gastos",
  read_expense_rows: "leyendo movimientos",
  summarize_expenses: "resumiendo tus gastos",
  compare_periods: "comparando periodos",
  detect_anomalies_and_recurring: "buscando gastos raros y recurrentes",
  forecast_month_end: "proyectando el cierre de mes",
  // Natalia · gráficos
  create_visual_artifact: "diseñando la visualización",
  // Aitor · Obsidian, recordatorios y web
  vault_overview: "repasando el vault",
  list_notes: "listando notas",
  list_tags: "revisando etiquetas",
  search_notes: "buscando en tus notas",
  read_note: "leyendo la nota",
  create_note: "creando la nota",
  upsert_note: "guardando la nota",
  append_daily_note: "escribiendo en el diario",
  append_or_edit_note: "editando la nota",
  organize_or_move_note: "ordenando la nota",
  find_semantic_candidates: "buscando notas relacionadas",
  link_notes: "enlazando notas",
  attach_media_to_note: "adjuntando el archivo",
  create_reminder: "creando el recordatorio",
  list_reminders: "revisando recordatorios",
  complete_reminder: "cerrando el recordatorio",
  web_search: "buscando en internet",
  web_search_news: "buscando noticias",
  read_web_page: "leyendo la página",
  run_vault_gardening: "haciendo limpieza del vault",
  // Maia · memoria
  list_active_preferences: "repasando tus preferencias",
  search_memories: "buscando en la memoria",
  save_preference: "guardando la preferencia",
  supersede_preference: "actualizando la preferencia",
  save_fact_memory: "memorizando el dato",
  invalidate_memory: "olvidando el dato",
  search_vault_notes: "buscando en tus notas",
  // Sofía · Spotify
  search_spotify: "buscando en Spotify",
  get_current_playback: "mirando qué suena",
  list_playlists: "revisando tus playlists",
  create_playlist: "creando la playlist",
  add_tracks_to_playlist: "añadiendo canciones",
  get_top_tracks: "mirando tus favoritas",
  get_recently_played: "mirando lo último que has escuchado",
  // Matías · entreno
  get_garmin_activities: "revisando tus entrenos en Garmin",
  get_garmin_activity_detail: "analizando el entreno",
  get_garmin_health_stats: "revisando sueño y recuperación",
  get_garmin_training_summary: "resumiendo tu carga de entreno",
  list_activities: "revisando Strava",
  get_activity_detail: "analizando la actividad",
  get_training_summary: "resumiendo tu entreno",
  create_activity: "preparando el registro del entreno",
  list_gym_notes: "repasando tus rutinas",
  read_gym_note: "leyendo la rutina",
  save_gym_note: "guardando la rutina",
  // Valencia · ingeniería
  get_repo_overview: "revisando el repositorio",
  list_repo_files: "listando ficheros",
  search_code: "buscando en el código",
  read_code_file: "leyendo código",
  get_recent_updates: "revisando cambios recientes",
  get_git_status_and_diff: "revisando el estado de Git",
  list_available_models: "revisando modelos disponibles",
  save_feature_proposal: "guardando la propuesta",
  list_feature_plans: "revisando propuestas",
  create_feature_branch: "preparando la rama",
  apply_code_edit: "preparando la edición",
  run_tests: "ejecutando los tests",
  commit_feature_branch: "preparando el commit",
  merge_feature_to_main: "preparando el merge",
  run_antigravity_task: "delegando en Antigravity",
  list_git_branches: "revisando ramas",
  run_frontend_build_check: "compilando el frontend",
  get_fleet_quotas_and_telemetry: "revisando cuotas y consumo",
  preview_code_diff_in_chat: "preparando el diff",
  create_github_pr: "preparando la PR",
  spawn_engineer_subagent: "lanzando un subagente",
};

export function humanToolLabel(tool: string): string {
  const clean = (tool || "").trim();
  if (!clean) return "trabajando";
  if (TOOL_LABELS[clean]) return TOOL_LABELS[clean];
  if (clean.startsWith("delegate_to_")) return "repartiendo el trabajo";
  return clean.replace(/_/g, " ");
}

/** "Ejecutando summarize_expenses..." (texto de estado del backend) → "resumiendo tus gastos…". */
export function humanStatusDetail(detail: string): string {
  const m = /^Ejecutando\s+([a-z0-9_]+)\s*\.{0,3}$/i.exec((detail || "").trim());
  if (m) return `${capitalize(humanToolLabel(m[1]))}…`;
  if (/analizando ruta r[aá]pida/i.test(detail)) return "Ian decide quién se encarga";
  return detail;
}

export function formatDuration(ms: number): string {
  if (!Number.isFinite(ms) || ms <= 0) return "";
  if (ms < 1000) return `${Math.round(ms)} ms`;
  return `${(ms / 1000).toLocaleString("es-ES", { maximumFractionDigits: 1 })} s`;
}

function capitalize(s: string): string {
  return s ? s[0].toUpperCase() + s.slice(1) : s;
}
