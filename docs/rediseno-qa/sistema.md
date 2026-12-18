# QA · Área B — Página «Sistema» + Avisos

Archivos: `web/src/pages/SystemPage.tsx`, `web/src/components/system/*`, `web/src/types/system.ts`,
`web/src/components/NotificationsDrawer.tsx`, `web/src/styles/area.system.css`; backend: `src/interfaces/api_agentic.py`
(+ `tests/test_attention_overview_config.py`). Capturas en `design-review/fase2/system/` (no versionado).

## Inventario «Sin interfaz todavía» (SIN-xx) — ahora con interfaz
- [x] **SIN-01** Listar acciones recientes (`GET /api/actions?limit&undoable`) — Registro: lista, «Ver más antiguas» (hasta 500).
- [x] **SIN-02** Verificar cadena (`/api/actions/verify`) — sello «Cadena verificada ✓» (carga, botón Verificar, tras cada deshacer); estado «alterada» con el id roto.
- [x] **SIN-03** Deshacer acción — botón con confirmación ligera en línea (foco en «No», se pliega a los 7 s); muestra el mensaje del servidor; fallo → aviso de error.
- [x] **SIN-04** Listar permisos + herramientas concedibles — Permisos permanentes (Activos / con caducados).
- [x] **SIN-05** Crear permiso — formulario: herramienta, días (1/7/30 o libre ≤ 30), máx./día (1–100), restricciones (prefijo / igual / uno de) y nota; error 400 del servidor en el propio formulario.
- [x] **SIN-06** Revocar permiso — confirmación ligera.
- [x] **SIN-07** Estadísticas de confirmaciones — «Cómo apruebas» (7/30/90 días); la nota del backend solo se muestra con ≥ 5 decididas y ≥ 90 % de aprobación.
- [x] **SIN-08** Estadísticas del ejecutor — Cola de trabajos (hilos en uso / máx. y en espera).
- [x] **SIN-09** Estado MCP — Capacidades: servidor (transporte, conectado/sin conexión/desactivado, último error), huella y estado de cada herramienta, descripción anterior si «cambió».
- [x] **SIN-10** Aprobar servidor/herramienta MCP — por herramienta y «aprobar las N pendientes»; confirmación ligera.
- [x] **SIN-11** Deshabilitar servidor/herramienta MCP — idem.
- [x] **SIN-12** Skills — lista nombre + descripción.
- [x] **SIN-13** Panorama de atención — pushes hoy/tope, cola, temas con útiles/ruido y «bajado de nivel», urgencias P1–P4, dial de 24 h.
- [x] **SIN-14** Snooze — en el buzón de avisos (1 h / esta tarde / mañana).
- [x] **SIN-15** Feedback — «¿útil?» (pulgares) en cada aviso.
- [x] **SIN-16** Compromisos abiertos — lista con vencidos, cita, contraparte y fecha.
- [x] **SIN-17** Cerrar compromiso — «Hecho» (directo) y «Descartar» (confirmación ligera).
- [x] **SIN-18** Fusiones de memoria — lista (conservó / retiró, parecido, evidencias, deshecha).
- [x] **SIN-19** Deshacer fusión — confirmación ligera; los estados `conflict`/`not_found` se muestran como error con el mensaje del servidor.
- [ ] **Hechos en conflicto de la memoria** — la API no los expone (no hay endpoint): no se ha inventado ninguno. Falta un `GET /api/memory/conflicts` si se quiere.

## Aprobaciones y cola (endpoints ya existentes)
- [x] `GET /api/confirmations` + `POST /api/confirmations/{id}` — tarjetas con origen del argumento sospechoso (se extrae del `summary_text`: «🔎 Ojo… `valor` (de herramienta)»), Aprobar / Rechazar / «Ignorar solapamiento» como en el chat (usa el `session_id` de cada confirmación).
- [x] `GET /api/agents/live` + `POST /api/agents/live/{id}/cancel` — en curso / en cola / terminados recientes, con cancelar (confirmación ligera).

## Avisos (NotificationsDrawer) — nada perdido
- [x] SHELL-73…85 intactos (pestañas, marcar leído/todo, ver nota, silenciar remitente, recordatorios, refresco). La firma de props no cambia (no se toca `App.tsx`).
- [x] Nuevo: posponer 1 h / esta tarde (si faltan ≥ 30 min para las 17:00) / mañana 09:00, calculado en la zona de la API; mensaje de confirmación; el contador descuenta lo pospuesto desde aquí.
- [x] Nuevo: «¿útil?» con estado marcado (parte de `feedback` del servidor), error recuperable.
- [x] Nuevo: chip de urgencia P1–P4 (si la API la devuelve), acento rojo para P1 sin leer, chip «Pospuesto hasta…» si llegara con `snoozed_until` futuro.
- [x] El contador de la campana usa `unread_count` del servidor, que ya **excluye lo pospuesto** (y la lista tampoco trae lo pospuesto). El cajón ya no descuenta además lo pospuesto aquí cuando la recarga ha llegado (se contaba dos veces): solo lo descuenta mientras la lista aún trae ese aviso. Comprobado con la respuesta del servidor simulada (3 → 2, sin doble resta; campana y cajón coinciden).
- [ ] No hay «deshacer posponer»: el backend no tiene endpoint.

## Requisitos transversales
- [x] Datos reales, cero simulación en el código. Estados vacíos diseñados en las 8 secciones; esqueletos de carga; errores recuperables con «Reintentar» (los datos viejos se conservan); actualización periódica (4 s trabajos · 12 s aprobaciones · 30–120 s el resto) solo con la pestaña visible.
- [x] Teatro / Visión / Juguete con carácter propio (ver decisiones). Verificado: Visión alba, medianoche, salvia; Juguete crema, caramelo, tinta, mono; Teatro oscuro y claro; 1440, 1024, 820, 768 y 390 px.
- [x] Móvil: lista → detalle con «Volver» (foco al título y de vuelta a la sección); sin desbordes horizontales; objetivos ≥ 44 px; campos a 16 px.
- [x] `prefers-reduced-motion/transparency/contrast` contemplados; foco visible; ARIA (nav con `aria-current`, regiones, avisos vivos).
- [ ] Contraste AA medido solo a ojo en capturas (tokens `--ink-*` sobre fondos `color-mix`): no hay auditoría automática.
- [ ] No hay entrada en la navegación móvil de la barra inferior para «Sistema» fuera de «Más» (área A).

## Cómo se probó
- Real contra `:8800`: lectura de todos los endpoints; crear y revocar un permiso propio (`delete_note`, 0,01 días, ya revocado; queda como histórico).
- Acciones destructivas (aprobar/rechazar, deshacer, MCP, fusión, compromiso, cancelar trabajo, posponer, feedback): **mock de la respuesta con Playwright route interception**; se comprobó cada petición enviada (método, ruta y cuerpo) y la reacción de la UI.
- Backend: `tests/test_attention_overview_config.py` (2 tests) + `test_agentic_integration.py` verdes. `tests/test_attention.py::test_dedupe_within_24h` falla, ajeno a este cambio (no toca `attention.py`).

## Decisiones de diseño
- Una sola estructura (`nav` + `detalle`) y tres presentaciones por CSS: Teatro = lista en tarjeta + detalle en tarjeta; Visión = hoja de cristal lateral + hoja grande, relleno plano dentro (sin cristal sobre cristal); Juguete = bento: sección activa grande con cabecera del color de su mola y las otras ocho como teselas con su resumen e insignia.
- Cada tesela/ítem de navegación resume su sección (conteo + frase) y se marca en ámbar lo que espera una decisión humana (aprobaciones, herramientas MCP por aprobar, compromisos vencidos).
- Toda acción irreversible o de seguridad usa confirmación en línea («¿Seguro? … Sí / No») en vez de modales; aprobar una aprobación no la pide (ya es la decisión).
- La procedencia del argumento sospechoso se muestra como bloque aparte (valor en monoespaciada + «apareció en un correo que Ian leyó»).
- Cambio de backend: `/api/attention` añade `config` (silencio, resúmenes, tope y hora local) para pintar el dial; el frontend lo trata como opcional.
