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
