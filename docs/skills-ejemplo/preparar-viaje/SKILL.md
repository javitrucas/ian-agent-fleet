---
name: preparar-viaje
description: "Prepara un viaje o escapada: tiempo en destino, trayectos, huecos y conflictos de agenda, lista de equipaje y recordatorios previos. Úsala cuando el usuario diga que va a viajar, pida preparar un viaje o pregunte qué llevar a un sitio y unas fechas."
---

# Preparar un viaje

Objetivo: que el usuario salga con el equipaje, el trayecto y la agenda resueltos. Pide solo lo que falte:
**destino, fecha de ida, fecha de vuelta y medio de transporte**. Si ya lo dijo, no lo repitas.

## Antes de empezar
- Carga `agenda` y `notas` con `cargar_herramientas`. Si el viaje incluye un entreno o carrera, carga también `entreno`.
- Convierte fechas relativas («el finde que viene») a fechas absolutas AAAA-MM-DD y confírmalas en una línea.

## Pasos
1. **Conflictos de agenda**
   - `list_events` desde el día antes de la ida hasta el día después del regreso.
   - Si algo choca, dilo primero y pregunta qué hacer. No muevas ni borres eventos por tu cuenta: `update_event` y `delete_event` piden confirmación del usuario.
2. **Tiempo en destino**
   - `get_weather_forecast` con `location` el destino, `days` igual a la duración (máximo 14) y, para el día de llegada, `target_date`.
   - Si hay actividad al aire libre concreta, `check_outdoor_conditions` con fecha y hora.
   - Resume: rango de temperaturas, lluvia (qué días) y viento. Una línea por día como mucho.
3. **Trayecto**
   - `calculate_route` desde la dirección habitual del usuario (o la que diga) hasta el destino o la estación/aeropuerto, con el `mode` que corresponda. Da duración y hora límite de salida para llegar con margen (30 min a una estación, 2 h a un aeropuerto, salvo que el usuario diga otra cosa).
   - Si necesita alojamiento o sitios, `search_places` con `near_location` el destino (restaurantes, farmacia, parking). Presenta 3 opciones, no más.
4. **Memoria del usuario**
   - `recordar` (o `search_notes` si prefiere su vault) con «viaje», «equipaje» o el destino, por si ya hay una lista, preferencias (tipo de alojamiento, comida) o un viaje anterior.
5. **Lista de equipaje**
   - Construye una lista breve por categorías (documentación, ropa según el tiempo previsto, aseo, tecnología, extras para la actividad). Ajusta la ropa al pronóstico real, no a lo genérico.
   - Marca con «(revisar)» lo que dependa de algo que no sabes (visado, cargador de enchufe distinto).
6. **Recordatorios previos** — solo propuestos
   - Propón, sin crear todavía: comprobar documentación (3 días antes), check-in online (24 h antes), hacer la maleta (noche anterior), cargar dispositivos.
   - Cuando el usuario acepte, `create_reminder` uno por uno con `due_at` ISO y un título claro. Si el turno ha leído contenido externo (web o correo), el sistema pedirá confirmación; explícalo.

## Formato de la respuesta
1. Línea de resumen (destino, fechas, medio).
2. **Agenda**: conflictos o «sin conflictos».
3. **Tiempo**: lo imprescindible.
4. **Trayecto**: hora de salida recomendada.
5. **Equipaje**: lista con casillas `- [ ]`.
6. **Recordatorios propuestos**: pregunta cuáles crear.

## Cierre
Ofrece guardar la lista como nota (`create_note`, carpeta de proyectos o viajes del usuario, título «Viaje <destino> <mes año>») y
confirma el contenido antes de escribirla. Si ya existe una nota del viaje, usa `search_notes` primero para no duplicar.
