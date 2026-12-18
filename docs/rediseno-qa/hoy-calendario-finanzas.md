# QA · Área E — Hoy + Calendario + Finanzas (línea de tiempo del día)

Archivos: `web/src/pages/LifePage.tsx`, `web/src/components/CalendarDrawer.tsx`, `web/src/components/FinancesDrawer.tsx`, `web/src/utils/calendarRange.ts`, `web/src/components/life/*` (`DayTimeline`, `timelineModel`, `TodayNow`, `LifeParts`, `CalendarPanel`, `FinancesPanel`), `web/src/styles/area.life.css`.
Capturas en `design-review/fase2/hoy-calendario-finanzas/` (no versionado). Probado en Playwright a 1440×900 y 390×844 con Visión (alba, medianoche), Juguete (crema, caramelo, tinta) y Teatro (claro, oscuro), datos reales + casos extremos fabricados por interceptación de red. Consola sin errores propios; `npx tsc -b` verde.

Leyenda: `[x]` conservado y comprobado en pantalla; `[x]` con «(sin ejercer)» = el código se movió sin cambios de lógica pero no lo ejecuté contra datos reales (acción con efecto o estado no reproducible aquí).

## Novedades (fuera de inventario)
- Tesela «Hoy» con la línea de tiempo (07:00–24:00): bloques ocupados por calendario, huecos libres, marcador de ahora, recordatorios, chips de todo el día, detalle al pasar/enfocar/pulsar, texto «Libre hasta las…» / «Ocupado hasta las…».
- Tarjeta «Compromisos abiertos» (`/api/commitments`), solo lectura y solo si hay alguno. NO verificada con datos reales (vacío en este entorno); probada solo por tipos.

## Inventario «Vida» → Hoy
- [x] **VID-01** Ruta y carga
- [x] **VID-02** Título y fecha — h1 «Hoy» en Visión/Juguete (decisión de diseño); Teatro conserva «Tu vida».
- [x] **VID-03** Botón «Actualizar»
- [x] **VID-04** Chip de ubicación actual
- [x] **VID-05** Botón «Usar mi ubicación» / «Actualizar ubicación» — (sin ejercer)
- [x] **VID-06** Error de ubicación — (sin ejercer)
- [x] **VID-07** Estados de carga y error del resumen
- [x] **VID-08** Rejilla de tarjetas — Teatro: misma rejilla (+ tesela del día a ancho completo). Visión: rejilla de cristal de 12 columnas. Juguete: bento denso.
- [x] **VID-10** Tarjeta «Agenda» — La lista «Hoy» incluye ahora eventos multidía que cubren hoy y atenúa los ya pasados; puntos de color por calendario en Visión/Juguete.
- [x] **VID-11** Acción «Abrir calendario»
- [x] **VID-12** Tarjeta «Tiempo»
- [x] **VID-13** Tarjeta «Recordatorios» — Sube a la zona «lo que espera» junto a aprobaciones y compromisos en Visión/Juguete.
- [x] **VID-14** Tarjeta «Esperan tu confirmación» — Sin botones nuevos de aprobar/rechazar: se conserva la tarjeta informativa del resumen.
- [x] **VID-15** Tarjeta «Salud» (estadísticas)
- [x] **VID-16** Tarjeta «Salud» (actividades)
- [x] **VID-17** Tarjeta «Dinero este mes»
- [x] **VID-18** Tarjeta «Taller de código»
- [x] **VID-19** Tarjeta «Tareas programadas»
- [x] **VID-20** Tarjeta «Notas recientes»
- [x] **VID-21** Acciones de tarjeta (resumen)
- [x] **VID-30** Carga independiente de gráficas — (sin ejercer)
- [x] **VID-31** Encabezado «Tendencias»
- [x] **VID-32** Gráfica «Gasto por categoría»
- [x] **VID-33** Gráfica «Gasto acumulado del mes»
- [x] **VID-34** Tarjeta de gráfica «Salud · últimos 14 días»
- [x] **VID-35** Gráfica «Entrenos por semana»
- [x] **VID-36** Tarjeta «Previsión · <lugar>» — (sin ejercer)
- [x] **VID-37** Tarjeta «Uso de Ian · 14 días» — (sin ejercer)
- [x] **VID-38** Alternativa en tabla de cada gráfica
- [x] **VID-50** Memoria, hechos, preferencias y «Aprender del chat» — (sin ejercer)
- [x] **VID-51** Ubicación automática silenciosa — (sin ejercer)

## Inventario Calendario
- [x] **CAL-01** Apertura del cajón
- [x] **CAL-02** Cierre y foco
- [x] **CAL-03** Cabecera y origen de datos
- [x] **CAL-04** Botón «Actualizar»
- [x] **CAL-05** Selector de vista Día/Semana/Mes/Año
- [x] **CAL-06** Botón «Hoy»
- [x] **CAL-07** Periodo anterior/siguiente
- [x] **CAL-08** Título del periodo
- [x] **CAL-09** Rango pedido al backend
- [x] **CAL-10** Peticiones cancelables y datos previos
- [x] **CAL-11** Vista Mes: cuadrícula
- [x] **CAL-12** Vista Mes: barras de eventos (escritorio)
- [x] **CAL-13** Vista Mes: barras finas (móvil)
- [x] **CAL-14** Clic en día (mes)
- [x] **CAL-15** Vista Semana
- [x] **CAL-16** Vista Día
- [x] **CAL-17** Vista Año
- [x] **CAL-18** Color por calendario
- [x] **CAL-19** Zona horaria
- [x] **CAL-20** Eventos multidía
- [x] **CAL-21** Panel «Eventos del día»
- [x] **CAL-22** Detalle del evento
- [x] **CAL-23** Botón «Borrar» evento — (sin ejercer)
- [x] **CAL-24** Botón «Nuevo» y formulario rápido
- [x] **CAL-25** Creación de evento — (sin ejercer)
- [x] **CAL-26** Errores de creación — (sin ejercer)
- [x] **CAL-27** Banner de confirmación pendiente — (sin ejercer)
- [x] **CAL-28** Refresco automático tras turnos del chat — (sin ejercer)
- [x] **CAL-29** Estado de carga del calendario
- [x] **CAL-30** Consumo del calendario fuera del cajón — (sin ejercer)

## Inventario Finanzas
- [x] **FIN-01** Apertura del cajón
- [x] **FIN-02** Cabecera
- [x] **FIN-03** Selector de mes
- [x] **FIN-04** Título del mes y progreso
- [x] **FIN-05** Esqueleto de carga — (sin ejercer)
- [x] **FIN-06** Estado sin datos — (sin ejercer)
- [x] **FIN-07** Actualizar
- [x] **FIN-08** KPI «Ingresos»
- [x] **FIN-09** KPI «Gasto»
- [x] **FIN-10** KPI «Ahorro»
- [x] **FIN-11** KPI «Por día»
- [x] **FIN-12** Formato de importes
- [x] **FIN-13** Diagrama de flujo (Sankey)
- [x] **FIN-14** Interacción del Sankey
- [x] **FIN-15** Sankey vacío — (sin ejercer)
- [x] **FIN-16** Ancho adaptable de gráficas
- [x] **FIN-17** Gasto acumulado del mes
- [x] **FIN-18** Interacción del gráfico acumulado
- [x] **FIN-19** Acumulado vacío — (sin ejercer)
- [x] **FIN-20** «Por categoría»
- [x] **FIN-21** «Cuándo gastas»
- [x] **FIN-22** Tabla de movimientos
- [x] **FIN-23** Buscador de movimientos
- [x] **FIN-24** Filtro por categoría
- [x] **FIN-25** Sin coincidencias y paginación — (sin ejercer)
- [x] **FIN-26** Solo lectura

## Fallos / carencias (honesto)
- Ningún ítem del inventario marcado `[ ]`; los «(sin ejercer)» están por verificar con datos reales (crear/borrar eventos en Google, compromisos con datos, aprobaciones pendientes).
- Zona horaria: `/api/life/overview` devuelve la de ajustes (Europe/Dublin) y `/api/calendar` la del calendario (Europe/Madrid). Hoy usa la del calendario cuando está; es una incoherencia previa del backend.
- Bloques multidía con hora que se solapan se ven más oscuros donde se superponen en las franjas compactas (Semana).
- En las pruebas el encabezado del shell y la barra flotante (Buscar / temas) de otra área estaban a medio hacer; oculté el encabezado con CSS solo en el test. La barra flotante se superpone a los cajones en Visión (no es de esta área).
- Ruta `#/hoy` no resuelve en el enrutador (cae en chat); `#/life` y `#/vida` sí. Es de `utils/route.ts`/`App.tsx` (no mío).

## Decisiones de diseño
- **Línea de tiempo como protagonista**: un único componente `DayTimeline` (tamaños hero/día/compacto) reutilizado en Hoy, Calendario→Día y Calendario→Semana. Ocupado = bloque del color del calendario (terracota para «Nuestro…», ámbar el resto); libre = verde con borde discontinuo (no solo color); ahora = marcador ámbar; recordatorios = pines con campana.
- Eventos solapados se reparten en hasta 3 carriles; más de 3 se agrupan en el detalle. Todo-el-día y multidía pasan a chips encima de la franja. Lo anterior a 07:00 o posterior a 24:00 se indica en una nota.
- Interacción: hover/foco muestran el detalle en una línea `aria-live`; clic/Enter lo fija (`aria-pressed`), Esc lo suelta; flechas/Inicio/Fin mueven entre elementos. La variante compacta es solo lectura (`role="img"`).
- **Hoy**: jerarquía real — tesela del día, luego «lo que espera» (aprobaciones, compromisos, recordatorios, tiempo), luego agenda, dinero, salud, taller, tareas y notas. Visión: cristal con aire; Juguete: bento con teselas de color (`--mola-*`) y cifras enormes; Teatro: igual que antes + la tesela del día arriba.
- **Calendario**: contenido en `CalendarPanel` (sin dependencia del marco del cajón); el cajón es una cáscara fina. «Nuevo» y la vista pasan a la barra del panel. Semana = 7 filas (día + franja + chips) en lugar de columnas de tarjetas.
- **Finanzas**: contenido en `FinancesPanel`; el selector de mes pasa de la cabecera del cajón a una barra del panel. Visión: planos sin borde y cifras ligeras; Juguete: KPIs en teselas de color y rejilla de 12 columnas. Las etiquetas de KPI no se truncan (la insignia baja de línea en móvil).
- `calendarColor` se movió de `CalendarDrawer` a `calendarRange.ts`; se añadieron `minutesOfDayInZone` y `eventSpanOnDay` (todo en la zona del calendario, no la del navegador).
- Hoy pide además `/api/calendar` del día (el resumen solo trae lo que queda por delante) y `/api/commitments`; si el calendario falla, cae a los eventos del resumen.

## Casos extremos probados (red interceptada)
8 eventos solapados en 2 calendarios + 3 de todo el día/multidía + evento previo a 07:00 + evento que pasa de medianoche + evento de duración 0 + 3 recordatorios (2 pegados); ahora dentro de un bloque («Ocupado hasta las 20:00, y después libre»); día de solo-todo-el-día («Hoy, libre»); ahora antes de 07:00; evento de día completo con hora («Ocupado hasta las 23:59»).
