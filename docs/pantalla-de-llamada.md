# Pantalla de la llamada

Durante la llamada, Ian tiene una pantalla con paneles flotantes numerados: fotos, gráficas y mapas de la flota,
la web que está usando Elias y la cámara. Se arrastran, se pellizcan y se amplían con un toque; Ian hace lo mismo por voz.

| Pieza | Dónde |
| --- | --- |
| Herramientas de voz, permiso de cámara, imágenes y capturas | `src/interfaces/live_stage.py` |
| Visión: preguntas sobre una imagen y recuadros | `src/core/vision_look.py` |
| Vista en directo del navegador (SSE `/api/browser/live`) | `src/tools/browser.py`, `src/interfaces/api_browser.py` |
| Paneles, gestos y cámara | `web/src/components/stage/` |

## Cómo entiende las imágenes

1. **Reconocimiento local** (MediaPipe, 80 objetos comunes): en el navegador, dentro de un worker. Sin red ni tokens. Se equivoca a menudo.
2. **`agy` con Hydrogen Low**: responde preguntas, lee texto y localiza cualquier cosa. Usa la cuota Pro. Tarda unos 5-10 s.
3. **API de Gemini** (flash-lite): solo si el puente no está, no admite imágenes o falla.

Las gráficas no se miran: Ian lee sus datos.

El puente anuncia `"images": true` en `/health`. Uno antiguo ignoraría la imagen y contestaría a ciegas, así que sin ese
aviso no se usa. `deploy_vps.sh` **no** actualiza el puente: hay que copiar `scripts/agy_host_bridge.py` a
`/opt/agy-bridge/` y reiniciar `agy-bridge.service`.

## Imágenes propias y búsqueda en internet

- `buscar_imagenes_notas` (`src/tools/personal_images.py`) busca en Obsidian por nombre de archivo, texto alternativo, título
  y texto cercano, no por lo que se ve en la foto. No muestra HEIC ni SVG.
- `buscar_por_imagen` (`src/tools/reverse_image.py`): el modelo de visión dice qué se ve y se buscan webs y fotos con esas
  palabras. No es una búsqueda inversa: Google Lens pide un captcha a cualquier navegador del servidor.
- El botón «Google» de una foto ampliada sí la hace, desde el navegador del usuario: por la dirección pública de la foto,
  compartiéndola (móvil) o copiándola para pegarla (ordenador).

## Cámara

- Solo se abre con el botón o con un «sí» dicho **después** de que Ian pregunte. Lo decide el servidor con la
  transcripción, no el modelo; ante cualquier «no», no se abre.
- El vídeo no sale del dispositivo. Al servidor solo llegan las fotos pedidas, sin metadatos.
- Necesita HTTPS o localhost.

## Gestos con las manos

Se encienden solos al abrir una cámara que mira al usuario; con la trasera del móvil hay que pedirlos. El botón de la mano y la
herramienta `control_gestos` abren la frontal (con el mismo permiso) o los apagan. Siguen hasta dos manos
con MediaPipe, a unas 30 veces por segundo, sin red ni tokens.

| Gesto | Efecto |
| --- | --- |
| Cerrar la mano (o pellizcar) y mover | Arrastra el panel; en una foto ampliada, la recorre; en un resultado ampliado, lo desplaza |
| Cerrar y abrir enseguida | Amplía el panel o pulsa el botón que hay debajo; en el fondo, reduce |
| Cerrar las dos manos | Cambia el tamaño, o acerca la foto ampliada |

Se cierra un panel con su botón de cerrar. La mano se dibuja semitransparente sobre la pantalla y un aviso dice en cada
momento qué ve y qué hacer; tras cuatro agarres solo aparece si se pierde la mano.

- `handTracking.ts` interpreta los puntos de la mano sin tocar el DOM; `handPointer.ts` los convierte en eventos de puntero,
  así que los paneles no distinguen una mano de un dedo.
- Solo alcanza la pantalla flotante: colgar y silenciar quedan fuera. Tampoco abre enlaces.
- Mientras están activos se pausan los recuadros en directo. Al cerrar la cámara, se apagan.

## Navegadores

Los modelos corren en CPU en todos: arrancan antes que en GPU, van igual de rápido y no dependen del navegador. Hacen falta
workers de tipo módulo y `OffscreenCanvas` con WebGL (Safari 17 o posterior); si faltan, se avisa y lo demás sigue funcionando.

## Registro en Langfuse

Cada llamada comparte `call_id` (metadatos) y `session.id`:

| Traza | Qué lleva |
| --- | --- |
| `voice:turno` | Lo que dice cada uno, los paneles que había (`metadata.screen`) y, dentro, lo ocurrido desde el turno anterior |
| `voice:delegación` | Lo que se pide a la flota y su respuesta |
| `voice:pantalla` | Lo que pasó después del último turno |
| `voice:llamada` | Resumen: turnos, dispositivo, cuántas veces pasó cada cosa y cómo terminó |

Dentro de un turno, `live:*` son las herramientas (argumentos, resultado, duración y fallo) y `pantalla:*` los sucesos: paneles
nuevos, toques del usuario y con qué (ratón, dedo o mano), agarres, cámara, permiso y errores del navegador. Para encontrar lo que
falla, filtra por nivel `ERROR`.

Se guardan las imágenes: las de cada panel en miniatura y las que Ian mira, enteras. No se guardan el audio, el vídeo de la cámara
ni los fotogramas del navegador de Elias. Las claves se tachan del texto, no de las imágenes.

## Navegador en directo

Usa `Page.startScreencast` de Chromium y solo captura mientras alguien mira. Es de solo lectura.
