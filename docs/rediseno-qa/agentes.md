# QA · Área D — Agentes y detalle de agente

Estado: probado contra el backend local con datos reales (Ian, Valencia, Natalia y Elias tienen actividad) en
1440×900 y 390×844, Visión (Alba, Medianoche, Aurora, Salvia), Juguete (Crema, Tinta, Caramelo, Mono) y Teatro.
Capturas en `design-review/fase2/agentes/` (no versionado). `npx tsc -b` verde; consola sin errores.

Leyenda: `[x]` conservado y comprobado (visual o por código sin cambios) · `[ ]` no comprobado en vivo o con matiz.

## Página «La flota»
- [x] AG-01 Ruta `#/agentes`, alias y `#/agentes/<id>` (en Visión escritorio la ficha se muestra bajo la lista; sin id se enseña Ian sin tocar el hash)
- [x] AG-02 Carga perezosa con spinner
- [x] AG-03 Título y subtítulo dinámico (en Visión escritorio el subtítulo pasa a «N agentes · … · coste hoy · fallos»; en móvil h1 solo lector)
- [x] AG-04 Casilla «Mostrar subagentes temporales en el chat» (mismo hook; objetivo de 44 px en móvil)
- [x] AG-05 Spinner mientras `agents === null`; lista vacía si falla
- [x] AG-06 Constelación en Teatro (sin cambios). Visión: fila de molas + panel de cristal. Juguete: bento
- [x] AG-07 Rayos de trabajo (solo Teatro; en Visión/Juguete el estado se ve en la píldora con punto vivo)
- [x] AG-08 Móvil: Teatro igual; Visión rejilla 2×2 → ficha; Juguete bento apilado
- [x] AG-09 Tarjeta/tesela con `aria-label` completo (nombre, profesión, estado, llamadas ✓/✗, coste) y abre la ficha
- [x] AG-10 Halo: Teatro igual; en Visión/Juguete lo sustituye el pulso de la mola cuando trabaja (respeta reduced-motion)
- [x] AG-11 Estado «trabajando» (jobs `running` o agente activo del chat), misma lógica
- [ ] AG-12 Píldora con «qué hace ahora»: implementada igual (herramienta humanizada); no hay agentes trabajando en los datos locales, solo probado el estado «En calma · hace X»
- [ ] AG-13 Insignia «+N» de subagentes: implementada en ambos diseños; no probada con subagentes reales
- [x] AG-14 Agrupación de jobs por agente (sin cambios)
- [x] AG-15 Orbe compartido con el chat (`AgentOrb`); en Visión/Juguete el cuerpo sale de `--mola-*` y la cara usa `--mola-*-eyes`
- [x] AG-16 / AG-17 Plantel y vocabulario de estados
- [x] AG-18 `onInspect` se sigue reenviando (la ficha lo ignora)

## Ficha
- [x] AG-20 «La flota» (volver); oculto en Visión escritorio (la lista ya está arriba)
- [x] AG-21 / AG-22 Actualizar y refresco cada 30 s
- [x] AG-23 / AG-24 Cabecera con degradación; en Visión/Juguete añade modelo, ✓/✗ de hoy, coste y % de error de hoy
- [x] AG-25 / AG-26 Estados de error y carga
- [x] AG-27 Pestañas: Teatro `Segmented`; Visión/Juguete `AgentTabs` (desplazables, flechas/Inicio/Fin, insignia de errores en Registro)
- [x] AG-28 Enlaces a Langfuse (Actividad, Registro, Métricas)
- [x] AG-29 `StatusBadge`; en Visión/Juguete un estado no-error (p. ej. `closed`) cuenta como «Correcta»
- [x] AG-30 «Ahora mismo» · [ ] AG-31 «Parar» (código sin cambios; no probado: no había jobs en marcha)
- [x] AG-32 – AG-41 Resumen completo (KPIs, qué hace, recuerda, modelo/razonamiento, programaciones, top herramientas)
- [x] AG-50 / AG-51 Actividad
- [x] AG-52 – AG-55 Registro: filtro Todas · Correctas · Errores (con contadores), filas desplegables con argumentos/resultado, tareas en segundo plano. Nuevo (Visión/Juguete): causa del fallo en la fila, errores abiertos por defecto con el filtro «Errores» y filtro por herramienta
- [x] AG-56 – AG-59 Métricas (6 gráficas con tabla, cascada de tiempos). Nuevo: KPIs de hoy, «Herramientas usadas y fallidas» (usos, fallos, %) y «Últimos fallos»
- [x] AG-60 – AG-64 Instrucciones, voz, herramientas. Nuevo: usos y fallos por herramienta; **etiquetas de política** con `effect/confirm/taint_gated/grantable` de `GET /api/agents/{id}`: Lectura · Escritura reversible · Irreversible · Hacia fuera · Interactiva · Orquestación · Pide aprobación · Tras contenido externo · Permiso permanente posible (icono + texto, nunca solo color), leyenda plegable «¿Qué significan las etiquetas?» y **filtro por efecto** con contadores (`ToolEffectFilter`). Estilo por diseño: Visión = píldoras tintadas; Juguete = píldoras con borde de tinta; Teatro = las mismas etiquetas sencillas (antes solo Visión/Juguete). Las herramientas sin etiqueta propia se muestran con su nombre técnico en vez de «Usando una herramienta». Comprobado en Visión alba, Juguete crema/tinta, Teatro y Vision medianoche (390).
- [x] AG-70 – AG-79 Código (RepoGitPanel sin cambios; no restilado)
- [x] AG-80 Datos no mostrados: sin cambios

## Inspector rápido
- [x] AG-90 – AG-99 Puntos de entrada, foco, confirmación, «Ahora», resultados, «Pídele algo», «Ver ficha completa». Restilado: Visión cristal redondeado; Juguete cabecera con la tesela del agente. Nuevo: «Herramientas recientes» con correctas/errores y causa de los fallos
- [ ] AG-94 Tarjeta de confirmación pendiente: sin cambios de código, no provocada en esta pasada

## Utilidades
- [x] AG-100 (sin cambios) · AG-101 `AgentAvatar` ya usa tokens (no tocado) · AG-102 formateadores · AG-103/104 sondeos · AG-105/106 tipos

## Decisiones de diseño
- **Visión**: molas con volumen mate (`--mola-*-body` con luz arriba-izquierda) que flotan con retardo escalonado; tarjeta seleccionada = relleno plano, sin cristal sobre cristal; el detalle es un panel `glass-dropdown`. Debajo de cada mola: estado, última tarea, coste y fallos de hoy (o «sin actividad hoy»).
- **Juguete**: bento 12 columnas con container queries (hero Ian 6×2, Valencia 6, Natalia/Elias 3, teselas de flota 5/4/3). Cada tesela usa `--mola-*-tile`/`-ink`; chips ✓/✗ son botones que abren el Registro ya filtrado (intención en `requestDetailView`). La tesela de Ian lista sus herramientas con barras ok/error y sus últimos fallos.
- Errores siempre con icono y texto además de color; pares de color verificados (texto ≥ 4,5:1 en los 8 temas; la mola decorativa de Visión baja a 1,7–3,8:1 entre ojos y cuerpo, solo ornamental).
- «Hoy» = último día de `series` del endpoint `activity` (zona horaria del servidor); la lista de la flota hace una petición `activity?days=14` por agente cada 30 s.
- Registro: el contador de errores cubre las últimas 80 llamadas que devuelve el backend; «Herramientas usadas y fallidas» cubre 14 días. Se rotula cada ventana.
