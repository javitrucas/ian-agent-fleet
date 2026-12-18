# Memoria de Ian: personal, agéntica y «quién sabe qué»

Se activa con `MEMORY_MODE=transactiva` (alias `personal+agentica+directorio`). Con `MEMORY_MODE=legacy`,
que es el valor por defecto, todo funciona como antes, para poder comparar los dos brazos con la misma flota.

## Dos memorias, todo en el vault

| | Memoria personal | Memoria agéntica |
|---|---|---|
| Qué es | Tus notas: lo que escribes tú o pides guardar | Lo que generan los agentes solos |
| Dónde | Tus carpetas (`02_Areas/Yo.md`, `Gimnasio/`, `Recetas/`…) | `_ian/` |
| Quién escribe | Tú, o Ian cuando se lo pides | Los agentes |
| Fiabilidad | Es la verdad | Pistas sin confirmar, reglas, diario, directorio |

- **`Yo.md`** guarda unos pocos datos de identidad (ciudad, trabajo, formación). El resto va a la nota de su tema.
- **Pistas** (`_ian/Pistas/`): lo que los agentes deducen de ti sin que lo pidas. Nunca se copian a tus notas.
  En el prompt aparecen como «no confirmadas».
- **Reglas** (`_ian/Reglas/`): cómo quieres que trabajen los agentes.
- **Diario** (`_ian/Diario/`): resumen de cada noche.
- **Personas** (María y otros): fuera por ahora; quedará como opción explícita.
- **Relaciones sugeridas** (`_ian/Sistema/Relaciones sugeridas.md`): las conexiones que propone el
  jardinero entre notas. Antes se escribían como bloques `%% ian:enlaces %%` dentro de tus notas; ya no.
  Si aceptas una, Ian añade un `[[enlace]]` normal a tu nota; si la descartas, desaparece.
- **Anotaciones** (`_ian/Anotaciones/<nota>.md`): lo que un agente quiere añadir por su cuenta a una nota
  tuya. Tu nota no se toca; solo se cambia cuando tú lo pides.

Ningún agente escribe bloques gestionados dentro de tus notas. Lo que es tuyo queda tal cual lo escribes.

Cada pista y cada regla es una nota. Corrige el título o el texto en Obsidian y Ian lo usa en la siguiente
lectura. Bórrala, o pon `estado: caducada` (pistas) o `estado: sustituida` (reglas), y la olvida. SQLite solo
es un índice que se reconstruye desde estas notas.

## «Quién sabe qué» (memoria transactiva)

Wegner: un grupo recuerda en reparto. Cada miembro sabe de su tema, todos comparten un directorio de quién
sabe qué, y para saber algo se pregunta al que sabe en vez de guardar copias. Los miembros son:

- Almacenes del vault: tus notas, pistas, reglas y diario.
- Paquetes de Ian: agenda, entreno, finanzas y música.
- Especialistas: Natalia, Elias y Valencia.

Cada miembro tiene su nota en `_ian/Miembros/`, con:

- lo que sabe y dónde vive ese conocimiento (por ejemplo Garmin o la hoja de gastos);
- cómo preguntarle;
- enlaces a las notas que guarda (así el grafo de Obsidian conecta tus notas con las agénticas);
- su uso de los últimos 30 días;
- una sección «Notas de Javi» que se conserva al regenerar.

El índice está en `_ian/Sistema/Quién sabe qué.md`.

Herramientas:

- `recordar(consulta)`: busca en tus notas, en las pistas, en las reglas y en el diario, y dice a qué miembro
  preguntar si la respuesta está fuera del vault.
- `guardar(contenido, tipo)`: el destino lo decide una regla fija. `personal` va a tus notas, `pista` a
  `_ian/Pistas/` y `regla` a `_ian/Reglas/`.
- `quien_sabe(tema)`: muestra el directorio.

Al arrancar, los punteros se comprueban contra la flota real; los rotos se marcan y no se usan. Cada noche se
resincroniza el índice, caducan las pistas con una sola evidencia y sin refuerzo en 120 días, y se regeneran
las notas del directorio.

El enrutado está detrás de `RoutingPolicy.rutas(tema)`. Hoy usa una regla fija (palabras y similitud con el
perfil de cada miembro); hay hueco para una política con credibilidad por fuente.

## Ver y editar notas en la web

La pestaña **Notas** (`#/notas`, una nota en `#/notas/<ruta>`) es un editor con vista previa en vivo, como
Obsidian: títulos, listas, tareas, callouts, `[[enlaces]]` y `#etiquetas` se ven formateados y el texto se
guarda tal cual, sin reformatear. Guarda solo, al poco de dejar de escribir. Si la nota cambió en Obsidian
mientras la editabas, avisa y te deja elegir cuál quedarte.

- Izquierda: búsqueda (también `#etiqueta`), filtro **Personales / Agénticas / Todas**, recientes,
  carpetas y etiquetas.
- Derecha: enlaces salientes y entrantes, lo que Ian cree que se relaciona (Enlazar / Descartar),
  menciones sin enlace, grafo local y el índice de la nota.
- **⌘K** abre el buscador rápido; si la nota no existe, la crea en `00_Inbox`. **[[** autocompleta notas.
- «Obsidian» abre la misma nota en la app (vault `OBSIDIAN_VAULT_NAME`, por defecto `ian-fleet-vault`).
- Borrar mueve la nota a `.trash/` y queda en el historial de git.

## Registro

`memoria_registro` guarda solo metadatos de cada `recordar` y `guardar`:

- miembros enrutados y miembros que respondieron;
- tipo de fuente, número de resultados y tamaño de la respuesta;
- latencia;
- si la escritura se hizo y su destino.

No guarda texto tuyo: de la consulta solo queda su longitud.

## Migración (con copia de seguridad y vuelta atrás)

```bash
python -m src.core.memoria_migracion                  # plan, no cambia nada
python -m src.core.memoria_migracion --apply          # copia de seguridad y migración
python -m src.core.memoria_migracion --apply --mover-antiguas   # quita además las notas de memoria antiguas de tus carpetas
python -m src.core.memoria_migracion --rollback <dir>/manifest.json
```

`--apply` hace esto:

1. Copia la base de datos y apunta el commit actual del vault.
2. Convierte reglas y hechos en notas.
3. Retira las reglas que nombran agentes retirados o que contradicen la flota actual.
4. Mueve las notas del sistema que estaban en tus carpetas (`Preferencias_Agentes`, `Ian_System_Evolution`) a `_ian/Sistema/`.
5. Escribe el directorio.
6. Renombra las tareas programadas que aún citan a Maia o Aitor.

`--limpiar-bloques` (una sola vez) quita de tus notas los bloques `%% ian:… %%` que escribían los agentes.
El texto de los antiguos registros pasa a `_ian/Anotaciones/`. Queda en un commit propio.

`--rollback` restaura la base de datos y revierte solo los commits del proceso de memoria; nunca los tuyos.
Para la vuelta atrás, para antes el contenedor.

## Recuperación híbrida (FTS5 + BM25)

Solo con `MEMORY_MODE=transactiva` y `MEMORY_HYBRID_SEARCH=true` (por defecto). Las embeddings locales de 96
dimensiones fallan con palabras raras exactas; un índice FTS5 (`memory_fts`, tokenizador `unicode61` sin
acentos) cubre ese hueco sin RAM extra: vive en disco, dentro de la misma base SQLite.

- `memory_fts` indexa pistas (también las caducadas, para el historial) y reglas: texto, detalle, clave y
  etiquetas. Lo mantienen disparadores SQL en la misma transacción que la escritura; al arrancar y en la
  resincronización nocturna se reconstruye entero desde SQLite.
- `search_memories` y las pistas del prompt construyen dos listas (coseno y BM25) y las fusionan con RRF
  (k = 60). Solo cuentan las palabras distintivas de la pregunta: 4 letras o más, que no sean de relleno y
  que aparezcan en pocas memorias.
- **El suelo de relevancia no cambia**: una memoria entra si pasa el umbral de coseno de siempre (0,36
  local, 0,70 proveedor) **o** tiene un acierto BM25 en una palabra distintiva. `score` conserva su
  significado (coseno + bonus por palabra); un acierto BM25 lo sube hasta el suelo, así `recordar` no cambia.
  Una pregunta sin palabras en común sigue sin devolver nada.
- El Diario (`_ian/Diario/*.md`) se indexa en `diary_fts` (solo los archivos que cambian). `recall_recent_days`
  se comporta igual que antes; si ningún día de la ventana menciona el tema, busca por BM25 en todo el diario
  («¿cuándo hablé de X?»).
- Si SQLite no trae FTS5 se desactiva solo y queda la búsqueda anterior.

## Validez temporal y sustitución

Con `MEMORY_CONTRADICTIONS=true` (por defecto), al guardar una pista se buscan las pistas vigentes de su
categoría con coseno ≥ 0,82 y texto distinto (o con la misma clave):

- Si la antigua **no está confirmada** y su confianza es ≤ a la nueva, queda sustituida: `estado: caducada`,
  `vigente_hasta`, `sustituida_por` y `motivo` en su nota (`contradiccion` si solo se parecen; `actualizacion`
  si es casi el mismo texto; `fusion`, `caducidad`, `usuario` o `invalidada` en los otros casos).
- Si la antigua **la confirmó Javi** (la escribió, la corrigió en Obsidian o puso `fuente: usuario`), no se
  toca ni se guarda la nueva: la herramienta devuelve `status: "conflict"` con las dos para que Ian se lo
  cuente. Si la antigua es más fiable que la nueva, conviven y el resultado lo dice (`similares_mas_fiables`).
- El historial sigue consultable: `search_memories(include_superseded=True)` y `as_of="AAAA-MM-DD"`
  (`recordar(incluir_historico=True, a_fecha=...)`) devuelven también lo caducado, marcado `vigente: false`.
  Por defecto solo sale lo vigente.
- Las pistas caducadas por el paso del tiempo no afectan a las confirmadas.

## Procedencia (`fuente`)

Cada pista y cada regla lleva `fuente` (en la nota y en SQLite): `usuario`, `inferido` (trabajo nocturno),
`herramienta`, `web` o `agente`. Solo `usuario` está confirmada. Se pasa a `usuario` cuando Javi corrige el
texto de la nota, cuando pone `fuente: usuario` a mano o cuando crea la nota él. Una línea `fuente` antigua en
una nota nunca degrada algo que ya confirmó. La nota muestra «Pista confirmada por Javi».

Nada que venga de la web, del correo o de una herramienta pasa a **Reglas** sin Javi: en un turno que ha leído
contenido externo, `save_preference` devuelve `status: "needs_user_confirmation"` y no escribe nada (las
pistas sí se guardan, con `fuente: web`/`herramienta`).

## Consolidación reversible

`dedupe_facts` (cada noche) fusiona pistas casi idénticas (coseno ≥ 0,93) conservando la confirmada o la de
más evidencia. Ahora cada fusión:

- deja `superseded_by_id` y `motivo: fusion` en la pista retirada y suma su evidencia a la que se queda;
- se apunta en `memory_merge_log` (`id`, `kept_id`, `dropped_id`, `similarity`, `merged_at`, `undone_at`);
- reescribe las notas en **un solo commit**;
- aparece en el resumen del Diario con su número y sus ids (`#12, #13`).

`list_merges(limit)` las lista y `undo_merge(merge_id)` reactiva la pista retirada, le devuelve su nota y resta
la evidencia que se le sumó a la otra. No se puede deshacer si la pista cambió después de la fusión.

## Perfil derivado y fechas relativas

Cada noche (`directorio.nightly()`) se escribe `_ian/Perfil.md`: las pistas vigentes por categoría, con
confianza, si están confirmadas, desde cuándo y un enlace a su nota; más las reglas. Sin LLM, y solo se
reescribe si cambia (una noche tranquila no genera commit). Es un resumen: se corrige en la pista o la regla.

`recall_recent_days` entiende «ayer», «anteayer», «hoy», «esta semana», «la semana pasada», «este mes», «el
mes pasado», «hace N días/semanas/meses», «en octubre» y «octubre de 2025»: esos días sustituyen a la
ventana de `days`. Lo que quede de la pregunta filtra por tema; si nada coincide se devuelven los días igualmente
(`tema_sin_coincidencias`), porque palabras como «hicimos» no son un tema.
