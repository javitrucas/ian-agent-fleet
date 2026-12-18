# Plan: Ian como «SO agéntico»

Estado: implementado en la rama (sin push ni despliegue); verificación final en la sección «Estado de la verificación». Origen: investigación del 2026-12-18 (frameworks, memoria, proactividad,
seguridad, ecosistema MCP/skills) + auditoría del código. Este documento es la hoja de ruta y
registra las decisiones y lo que se descarta a propósito.

## Restricciones (innegociables)

| Restricción | Consecuencia de diseño |
| :--- | :--- |
| VPS de 2 vCPU y 3,8 GB de RAM, sin swap; el contenedor ya usa ~1 GB | **Cero dependencias nuevas** y ningún modelo local. Todo es Python + SQLite en el proceso actual. Los procesos extra (servidores MCP stdio) se arrancan bajo demanda, con tope y cierre por inactividad. |
| Nada de pago | Solo SQLite FTS5, la librería `mcp` que ya está en `requirements.txt`, y servicios que ya se usan. Sin APIs de pago, sin SaaS. |
| Un solo usuario, memoria editable a mano | La memoria sigue siendo Markdown en el vault; SQLite es solo índice. Ningún aprendizaje (reglas, skills) se activa sin aprobación humana. |
| Despliegue automático en `main` | Todo va con flags y defaults compatibles. Nada cambia de comportamiento visible sin que el flag lo diga. No se hace push ni merge en este trabajo. |

## Principios de seguridad

1. **Determinista manda sobre el modelo.** Quién puede qué lo decide código, nunca el LLM.
2. **Deny-by-default se impone en CI**: un test recorre todas las herramientas que Ian puede ver y
   falla si alguna no está clasificada. En runtime, una herramienta sin clasificar pide confirmación.
3. **Los permisos permanentes los concede solo el humano** (web o Telegram), son acotados y caducan.
   Nunca cubren acciones destructivas ni hacia fuera, y no se aplican en un turno con contenido
   no fiable.
4. **Todo lo que escribe cosas duraderas tras leer contenido externo pide aprobación**, también
   notas, recordatorios y gastos (hoy solo memoria y calendario).
5. **Lo que el agente hace queda en un registro encadenado por hash** y, cuando se puede, con su inversa.

## Decisiones tomadas (y por qué)

| Propuesta de la investigación | Decisión | Motivo |
| :--- | :--- | :--- |
| DBOS / Temporal para ejecución durable | **No**. Cola acotada propia sobre SQLite | Una dependencia más y reentrar un agente a medias repite efectos secundarios (correo, calendario). El código ya decide **no reanudar** trabajos interrumpidos a propósito. Lo que sí falta es tope de concurrencia, cancelación real y prioridades. |
| Procedencia por argumento para **relajar** aprobaciones (FIDES) | **Solo para informar y escalar**, no para relajar | La inyección puede influir en el control sin copiar cadenas literales. Relajarlo sería abrir un agujero. La fatiga se reduce con permisos permanentes acotados que concede el humano. |
| Neo4j / Graphiti / Mem0 / MemOS | **No** | RAM, opacidad frente a Obsidian y sin ganancia demostrada frente a híbrido plano. |
| BM25 + embeddings + RRF | **Sí**, con FTS5 de SQLite | Gratis, sin RAM y ya está compilado. |
| Cliente MCP | **Sí**, con huella SHA-256 por herramienta, aprobación explícita y arranque perezoso | Es la forma gratuita de añadir Home Assistant, Todoist, Linear, etc. sin código propio. |
| Skills `SKILL.md` | **Sí**, en `_ian/Skills/` del vault | Procedimientos editables en Obsidian, carga progresiva. |
| Open banking (Enable Banking) | **Fuera de esta ronda** | Exige registrar la app, claves y flujo de consentimiento del usuario; no se puede verificar sin credenciales reales y son datos muy sensibles. Queda documentado. |
| Voz (Smart Turn, wake word, Pipecat) | **Fuera de esta ronda** | Requiere ONNX/WASM en el navegador y pruebas con micrófono que no se pueden automatizar aquí. Pipecat añade dependencias y RAM. Queda documentado con la ruta. |
| Pub/Sub de Gmail | **Fuera** | Necesita endpoint público y proyecto de Google Cloud configurado por el usuario. Ya existe `POST /api/webhooks/{source}` para cuando se quiera. |
| Escalado por SMS o llamada | **Fuera** | De pago. |
| Trocear `handle_user_message` (950 líneas) | **Al final y solo si todo lo demás está en verde** | Refactor sin cambio de comportamiento y de riesgo alto. No aporta capacidad. |
| A2A, ACP, AGNTCY | **No** | Son para agentes entre organizaciones. |

## Arquitectura de las piezas nuevas

```text
                       ┌───────────────────────── plano de políticas ──────────────────────────┐
 modelo propone ──►    │ ToolPolicy.decide(tool, args, ctx) → allow | grant | confirm | deny    │
 (no es de confianza)  │   · registro de herramientas (efectos, reversibilidad, ámbito)         │
                       │   · taint del turno (contenido no fiable) + procedencia de argumentos  │
                       │   · permisos permanentes acotados (solo los concede el humano)         │
                       └───────┬─────────────────────────────────────────────┬──────────────────┘
                               │ ejecuta                                     │ registra
                       ┌───────▼────────┐                          ┌─────────▼──────────────┐
                       │ herramienta    │ ── resultado + inversa ─►│ action_log (hash chain)│─► /deshacer
                       └────────────────┘                          └────────────────────────┘
 plano de ejecución:  JobExecutor (cola acotada, prioridad, cancelación cooperativa por job)
 plano de atención:   AttentionPolicy.notify(topic, urgency, dedupe, …) → inbox / push / digest
 plano de memoria:    FTS5+RRF, validez temporal, fusiones reversibles, procedencia
 plano de capacidad:  cliente MCP (herramientas externas) + skills (procedimientos del usuario)
```

## Fases y entregables

Cada fase deja la suite verde y es revisable por separado.

### Fase 0 — Cimientos de política, registro y ejecución

**0.1 Registro de herramientas y política central** — `src/core/tool_policy.py`
- `ToolPolicy` por herramienta: `effect` (`read` | `write_reversible` | `write_irreversible` | `outward`),
  `untrusted_source`, `taint_gated`, `confirm_always`, `grantable`.
- Las listas de `confirmations.py` (`CONFIRMATION_GATED_TOOLS`, `READ_ONLY_TOOLS`, `TAINT_GATED_TOOLS`,
  `UNTRUSTED_SOURCE_TOOLS`) pasan a derivarse del registro (mismos nombres exportados, mismo contenido
  salvo lo nuevo de 0.3), para no romper tests ni imports.
- `decide()` se invoca desde `guard_tools()`, el único punto por el que pasan todas las rutas.
  También se aplica al ejecutar una confirmación aprobada (rutas que llaman a la función cruda).
- Test de CI: todas las herramientas que ve Ian (con el contenedor en modo mock) están clasificadas.

**0.2 Permisos permanentes acotados** — `src/core/standing_grants.py`
- Tabla `standing_grants` (herramienta, restricciones JSON, `max_per_day`, caducidad, revocación, usos).
- Se crean y revocan solo desde la web (`/api/grants`) y Telegram (`/permisos`). El modelo no tiene herramienta para ello.
- Solo para `write_reversible` marcadas `grantable`. Nunca `outward`/`write_irreversible`, y se ignoran
  si el turno está contaminado.

**0.3 Taint más estricto y persistente**
- Pasan a `TAINT_GATED_TOOLS`: `create_note`, `upsert_note`, `append_or_edit_note`, `append_daily_note`,
  `create_reminder`, `continue_engineering_task`, `publish_engineering_task`.
- `TurnTrust` guarda la procedencia (qué fuente aportó cada valor sospechoso: correos, URLs, números largos)
  y la confirmación lo **muestra** («el destinatario viene de un correo leído»).
- El triage de correo por LLM (`autonomy._llm_is_important`) envuelve el texto como datos no fiables.

**0.4 Registro de acciones, linaje y deshacer** — `src/core/action_log.py`
- Tabla `action_log` con cadena de hashes (`prev_hash`, `hash` sobre los campos inmutables),
  `verdict` (allow/grant/confirm/deny), `taint_sources`, `approval_id`, `inverse_json`, `undone_at`.
- Inversas: `create_event`, `create_reminder`, `add_expense` (reenviando `updated_range`),
  `create_note`, `upsert_note` y `append_or_edit_note` (vía git del vault).
- Superficie: `/deshacer` (Telegram), `GET /api/actions`, `POST /api/actions/{id}/undo`,
  `GET /api/actions/verify` (verifica la cadena). **No** se expone por MCP.
- Aprobaciones: estadísticas (tasa, tiempo de decisión) en `GET /api/confirmations/stats`.

**0.5 Capa de ejecución** — `src/core/job_executor.py`
- Pool acotado (`MAX_BACKGROUND_JOBS`, por defecto 3) con cola de prioridad en lugar de un hilo
  por trabajo; estado `queued` visible en el tracker.
- Cancelación real: contexto con el `job_id`, comprobación en cada paso de `SpecialistAgent._run_impl`
  y del bucle del orquestador, y propagación a los subagentes hijos.
- Tope global de subagentes simultáneos y de ejecuciones de agenda en paralelo.
- Los trabajos interrumpidos siguen **sin reanudarse solos**.

### Fase 1 — Atención y compromisos

**1.1 Política de atención** — `src/core/attention.py`
- Urgencia P1 (inmediato siempre) a P4 (solo bandeja), horas de silencio, `dedupe_key` / `coalesce_key`,
  tope diario de pushes, digest a horas fijas, snooze, y retención mientras hay una conversación activa.
- Feedback «útil / ruido» por tema; un tema con mayoría de ruido baja de nivel solo.
- Los ~15 puntos que hoy llaman a `create_notification` pasan por `notify()`.

**1.2 Libro de compromisos** — `src/core/commitments.py`
- Tabla con tipo (promesa de Ian, promesa tuya, esperando respuesta), cita literal, fecha, estado.
- Captura automática desde `_PROMISE_RE`; herramientas `registrar_compromiso`, `listar_compromisos`,
  `cerrar_compromiso`. El ciclo de vida (vencer, avisar) vive en código; el LLM solo extrae y redacta.
- Un bloque corto de compromisos abiertos entra en el prompt de Ian.

**1.3 Filtro previo al LLM en tareas programadas** — `src/core/schedule_gate.py`
- Puertas deterministas opcionales por tarea (`calendario_hoy`, `correo_nuevo`, `compromisos_abiertos`) y
  centinela `[SIN NOVEDAD]` que evita notificar. Sin configurar, no cambia nada.

### Fase 2 — Memoria (todo gratis, sin RAM extra)

- **2.1** Recuperación híbrida: tabla virtual FTS5 + BM25 fusionada con RRF y con suelo de relevancia
  para no cambiar el comportamiento de `recordar`. Se indexa también el Diario.
- **2.2** Validez temporal: `valid_from` / `valid_until` / `superseded_by_id` / `superseded_reason`.
  Una pista nueva casi idéntica a otra vieja la sustituye con motivo; si la vieja está confirmada por
  el usuario, se marca conflicto y no se toca. Preguntas históricas siguen encontrando lo antiguo.
- **2.3** Consolidación reversible: registro de fusiones, `superseded_by_id` siempre, deshacer.
- **2.4** Procedencia: campo `fuente` (usuario / inferido / herramienta / web) en notas y filas; nada
  derivado de web o herramientas pasa a `Reglas` sin confirmación.
- **2.5** Perfil derivado determinista en `_ian/Perfil.md` (sin LLM) y expansión temporal de consultas.
- Riesgo ya identificado: las notas son la verdad. Cada campo nuevo se añade a `render_*`, `parse_note`
  y al chequeo de cambios, o una edición a mano lo borraría.

### Fase 3 — Capacidad

- **3.1 Cliente MCP** — `src/core/mcp_client.py`: servidores declarados en `data/mcp_servers.json`
  (stdio o HTTP), cada uno es un `Toolkit` `mcp_<nombre>`. Conexión perezosa, cierre por inactividad,
  tope de servidores activos. Huella SHA-256 por herramienta; si cambia, queda en revisión hasta que
  la apruebes. Sus resultados son **fuente no fiable** y sus herramientas de escritura piden confirmación.
- **3.2 Skills** — `src/core/skills.py`: `_ian/Skills/<nombre>/SKILL.md`. El prompt lleva solo nombre y
  descripción; `cargar_skill` trae el cuerpo bajo demanda. Incluye ejemplos listos.

### Fase 4 — Evals, documentación y cierre

- Casos de inyección encadenada, de política, de atención (ruido), de memoria (contradicción, histórico)
  y de reinicio, ejecutados en pytest con LLM simulado.
- `README`, `docs/` y `.env.example` actualizados; guía de «cómo añadir Home Assistant / Todoist por MCP».
- Opcional y último: trocear `handle_user_message`.

## Presupuesto de recursos

| Pieza | Coste en RAM | Notas |
| :--- | :--- | :--- |
| Política, registro, hash chain | < 1 MB | Sin estado grande. |
| FTS5 | Despreciable | Índice en disco. |
| Pool de trabajos | Reduce el pico | Hoy los hilos son ilimitados. |
| MCP stdio | 30–100 MB **por servidor activo** | Tope `MCP_MAX_ACTIVE` (2) y cierre a los 5 min sin uso. Cero servidores por defecto. |
| Skills | Despreciable | Solo texto. |

## Variables de entorno nuevas (todas con default seguro)

`MAX_BACKGROUND_JOBS=3`, `MAX_PARALLEL_SUBAGENTS=4`, `QUIET_HOURS=23:00-07:30` (`off` lo desactiva),
`DIGEST_TIMES=09:00,18:00`, `MAX_PUSH_PER_DAY=10`, `SKILLS_ENABLED=true`, `MCP_SERVERS_FILE=data/mcp_servers.json`,
`MCP_MAX_ACTIVE=2`, `MCP_IDLE_SECONDS=300`, `MEMORY_HYBRID_SEARCH=true`, `MEMORY_CONTRADICTIONS=true`.

## Criterios de aceptación

1. `pytest` completo en verde (línea base: 609 tests, 4 min 30 s).
2. Un test falla si una herramienta nueva no está clasificada.
3. Un turno contaminado no puede crear notas, recordatorios, gastos ni programaciones sin aprobación.
4. `/deshacer` revierte evento, recordatorio, gasto y nota creados por Ian, y la cadena de hashes verifica.
5. Cancelar un trabajo detiene de verdad su bucle de pasos.
6. Con `QUIET_HOURS` activo, un correo importante a las 03:00 no hace push y sale en el digest; un recordatorio P1 sí suena.
7. `recordar` encuentra por palabra exacta (BM25) lo que los embeddings locales de 96 dimensiones fallaban.
8. Un servidor MCP de prueba aparece como paquete, sus herramientas de escritura piden confirmación y un cambio
   de descripción lo bloquea.
9. La web compila (`npm run build`).

## Despliegue

Nada de esto se despliega solo: queda en una rama sin push. Al mergear a `main` el CI/CD reconstruye el
contenedor; ningún cambio de esquema es destructivo (tablas nuevas y columnas añadidas con `ALTER`).

## Estado de la verificación

- `pytest` completo: **829 tests en verde** (línea base 609; 4 min 33 s). `npm run build` de `web/`: compila.
- Cambios de comportamiento intencionados que obligaron a tocar tests existentes:
  - Un entreno de Garmin ya no empuja a Telegram al instante (es P3: bandeja + resumen).
  - Los turnos «lazy» solo declaran las herramientas de compromisos/skills si hay algo abierto o instalado,
    o si el mensaje las menciona (para no inflar las declaraciones de Ian con modelos pequeños).
- Fuera de esta ronda (decidido): banca abierta, voz, Gmail Pub/Sub, SMS, trocear `handle_user_message`.
- Sin probar contra el mundo real: servidores MCP remotos (Home Assistant, Todoist, Linear: URLs sin verificar),
  envío de cabeceras HTTP a MCP y el cableado de Telegram con un bot real.
