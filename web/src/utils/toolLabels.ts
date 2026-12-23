/**
 * Etiquetas humanas para los pasos en vivo del chat. El backend emite nombres técnicos de
 * herramienta (`summarize_expenses`); al usuario le mostramos qué está haciendo el agente.
 */
const TOOL_LABELS: Record<string, string> = {
  // agenda · calendario, correo, tiempo y mapas
  list_events: "revisando la agenda",
  check_availability: "comprobando si tienes hueco",
  find_free_slots: "buscando huecos libres",
  create_event: "creando el evento",
  update_event: "preparando el cambio del evento",
  quick_reschedule: "preparando la reprogramación",
  delete_event: "preparando el borrado del evento",
  move_events_to_calendar: "moviendo eventos de calendario",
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
  set_current_location: "apuntando tu ubicación",
  create_route_map: "dibujando el mapa",
  // finanzas
  get_sheet_metadata: "abriendo la hoja de gastos",
  read_expense_rows: "leyendo movimientos",
  summarize_expenses: "resumiendo tus gastos",
  compare_periods: "comparando periodos",
  detect_anomalies_and_recurring: "buscando gastos raros y recurrentes",
  forecast_month_end: "proyectando el cierre de mes",
  add_expense: "apuntando el gasto",
  correct_expense: "corrigiendo el gasto",
  load_expenses_as_dataset: "preparando tus gastos para analizarlos",
  // Natalia · gráficos y análisis de datos
  create_visual_artifact: "diseñando la visualización",
  list_datasets: "revisando los datos disponibles",
  load_dataset: "cargando los datos",
  analyze_data: "analizando los datos",
  run_python_analysis: "haciendo cálculos con los datos",
  // notas · Obsidian, recordatorios y web
  vault_overview: "repasando tus notas",
  list_notes: "listando notas",
  list_tags: "revisando etiquetas",
  search_notes: "buscando en tus notas",
  read_note: "leyendo la nota",
  create_note: "creando la nota",
  upsert_note: "guardando la nota",
  delete_note: "preparando el borrado de la nota",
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
  buscar_imagenes: "buscando imágenes",
  buscar_imagenes_notas: "buscando imágenes en tus notas",
  buscar_por_imagen: "buscando esa imagen en internet",
  web_search_news: "buscando noticias",
  read_web_page: "leyendo un artículo web",
  run_vault_gardening: "poniendo orden en tus notas",
  // memoria
  list_active_preferences: "repasando tus preferencias",
  search_memories: "buscando en la memoria",
  recordar: "recordando",
  guardar: "guardando en la memoria",
  quien_sabe: "mirando quién sabe qué",
  recall_recent_days: "repasando los últimos días",
  save_preference: "guardando la preferencia",
  supersede_preference: "actualizando la preferencia",
  save_fact_memory: "memorizando el dato",
  invalidate_memory: "olvidando el dato",
  search_vault_notes: "buscando en tus apuntes",
  // música · Spotify
  search_spotify: "buscando en Spotify",
  get_current_playback: "mirando qué suena",
  list_playlists: "revisando tus listas",
  create_playlist: "creando la lista",
  add_tracks_to_playlist: "añadiendo canciones",
  get_top_tracks: "mirando tus favoritas",
  get_recently_played: "mirando lo último que has escuchado",
  // entreno
  get_garmin_activities: "revisando tus entrenos en Garmin",
  get_garmin_activity_detail: "analizando el entreno",
  get_garmin_health_stats: "revisando sueño y recuperación",
  get_garmin_training_summary: "resumiendo tu carga de entreno",
  list_activities: "revisando Strava",
  get_activity_detail: "analizando la actividad de Strava",
  get_training_summary: "resumiendo tu entreno en Strava",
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
  run_tests: "ejecutando las pruebas",
  run_antigravity_task: "encargando el trabajo a Antigravity",
  list_git_branches: "revisando ramas",
  run_frontend_build_check: "compilando la web",
  get_fleet_quotas_and_telemetry: "revisando cuotas y consumo",
  get_ci_runs: "revisando la integración continua",
  get_ci_run_logs: "leyendo el registro de la integración continua",
  preview_code_diff_in_chat: "preparando los cambios para enseñártelos",
  spawn_engineer_subagent: "abriendo un ayudante de ingeniería",
  start_engineering_task: "preparando una tarea en el Taller",
  list_engineering_tasks: "revisando el Taller",
  get_engineering_task: "revisando la tarea",
  continue_engineering_task: "iterando la tarea",
  publish_engineering_task: "publicando la tarea",
  merge_engineering_task: "preparando la fusión",
  discard_engineering_task: "preparando el descarte",
  cancel_engineering_task: "cancelando la tarea",
  // Valencia · herramientas internas del Taller
  list_files: "listando los ficheros de la rama",
  read_file: "leyendo un fichero",
  write_file: "escribiendo un fichero",
  edit_file: "editando un fichero",
  delete_file: "borrando un fichero",
  run_check: "comprobando que todo compila",
  git_diff: "repasando sus cambios",
  finish: "redactando el resumen final",
  // Ian
  cargar_herramientas: "preparando sus herramientas",
  lanzar_subagentes: "repartiendo el trabajo en paralelo",
  get_fleet_models_and_quotas: "revisando modelos y cuotas",
  set_agent_model: "preparando el cambio de modelo",
  resolve_confirmation: "aplicando tu respuesta",
  delegate_to_graphics: "pasándole el encargo a Natalia",
  delegate_to_browser: "pasándole el encargo a Elias",
  delegate_to_engineer: "pasándole el encargo a Valencia",
  delegate_to_calendar: "consultando al especialista de agenda",
  delegate_to_librarian: "consultando al especialista de notas",
  delegate_to_finance: "consultando al especialista de finanzas",
  delegate_to_memory: "consultando al especialista de memoria",
  delegate_to_music: "consultando al especialista de música",
  delegate_to_trainer: "consultando al especialista de entreno",
  // tareas programadas
  create_schedule: "programando la tarea",
  list_schedules: "revisando las tareas programadas",
  update_schedule: "actualizando la tarea programada",
  delete_schedule: "preparando el borrado de la tarea programada",
  run_schedule_now: "lanzando la tarea programada",
  // Elias · navegador
  browser_open: "abriendo la web",
  browser_snapshot: "leyendo la página",
  browser_click: "haciendo clic",
  browser_type: "rellenando el formulario",
  browser_select: "eligiendo una opción",
  browser_press: "pulsando una tecla",
  browser_scroll: "bajando por la página",
  browser_back: "volviendo atrás",
  browser_wait: "esperando a la página",
  browser_find: "buscando en la página",
  browser_screenshot: "haciendo una captura",
  browser_tabs: "revisando pestañas",
  browser_close: "cerrando el navegador",
  get_traveler_profile: "leyendo tu perfil de viajero",
  handoff_to_user: "preparándolo para que pagues tú",
};

/** ¿Tenemos una etiqueta humana para esta herramienta? */
export function hasToolLabel(tool: string): boolean {
  return Boolean(TOOL_LABELS[(tool || "").trim()]);
}

export function humanToolLabel(tool: string): string {
  const clean = (tool || "").trim();
  if (!clean) return "trabajando";
  if (TOOL_LABELS[clean]) return TOOL_LABELS[clean];
  if (clean.startsWith("delegate_to_")) return `pasándole el encargo a ${clean.slice("delegate_to_".length).replace(/_/g, " ")}`;
  // Herramienta nueva sin etiqueta: mejor un texto neutro en español que el nombre técnico en inglés.
  return "usando una herramienta";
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
