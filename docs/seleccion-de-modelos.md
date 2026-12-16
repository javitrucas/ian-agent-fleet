# Selección de modelos en Ian

Inventario comprobado el 16 de diciembre de 2026. La visibilidad de un modelo en un catálogo acredita su existencia, mientras que la disponibilidad de generación depende del proyecto, el tipo de petición y la cuota vigente.

## Acceso, coste y cuota

| Acceso | Catálogo comprobado | Coste y estado |
| --- | --- | --- |
| Google AI Pro vía `agy` | Gemini 4 Hydrogen y Neon Low, Medium, High y XHigh. Carbon Low, Medium y High. Orchestrator Neon, Carbon y Argon. Claude Sonnet 5.5 y Opus 5.5 Low, Medium y High. | La suscripción incluye un cupo Gemini compartido y otro de terceros. La consulta del VPS devolvió 0% en ambos y reinicios a 12:46 y 19:12 UTC respectivamente. El CLI del host responde. El puente escucha en localhost y la conexión desde el contenedor recibe ECONNREFUSED. El selector exige cuota positiva del grupo antes de generar. |
| Google AI Studio | Gemini 2.5 Flash, Flash-Lite y Pro, Flash 3 Preview, 3.1 Flash-Lite y Pro, Flash 3.5–3.8, Gemma 4 26B y 31B, y variantes especializadas para imagen, TTS, Live y embeddings. | Clave de producción presente. Google publica acceso gratuito para los Flash seleccionados sujeto a elegibilidad y cuota del proyecto. En un proyecto de pago, 3.5 Flash-Lite cuesta US$0,30 entrada y US$2,50 salida por millón. 3.8 Flash cuesta US$0,75 y US$3,75 hasta el 31 de diciembre de 2026 y US$1,50 y US$7,50 desde enero de 2027. La facturación real del proyecto requiere comprobar AI Studio. |
| Groq | GPT-OSS 120B y 20B, Qwen 3.8 27B, Allam 2 7B, GPT-OSS Safeguard y Llama Prompt Guard, Whisper Large v3 y Turbo, Orpheus inglés y árabe saudí. | La clave respondió en los tres modelos de chat seleccionados con 100 solicitudes/día y 8.000 tokens/minuto por modelo. La cuota de tokens puede limitar turnos largos antes de alcanzar el límite diario. La clave aún no está activada en el VPS. |
| OpenRouter | Gemma 4 31B y 26B `:free` presentes en el catálogo con soporte de herramientas. También aparecen GLM 5.3, Nemotron y otros modelos gratuitos. | Sin clave de entorno en producción ni una cuenta validada. El plan gratuito publica 50 solicitudes diarias y 20 por minuto. El respaldo facturable queda fuera de las rutas automáticas normales. |

Fuentes de precios y cuota. [Google Antigravity](https://antigravity.google/docs/plans/) · [Gemini API](https://ai.google.dev/gemini-api/docs/pricing) · [Groq](https://console.groq.com/docs/rate-limits) · [OpenRouter](https://openrouter.ai/collections/free-models/).

## Política por tarea

El VPS tiene guardado `auto` para Ian y la mayoría de especialistas, `auto-smart` para Valencia y Flash-Lite 3.1 para Elias y el perfil docente. Los modelos explícitos siguen teniendo prioridad dentro de los candidatos elegibles. La configuración de ingeniería conserva un override del SDK heredado.

| Caso | Principal y respaldo | Evidencia y decisión |
| --- | --- | --- |
| Chat sin herramientas | Hydrogen Low dentro de `agy` → Flash-Lite 3.1 y 3.5 / variantes disponibles → GPT-OSS 20B → 120B, Gemini Flash y Gemma. | Hydrogen está orientado a ejecución rápida en la documentación de Antigravity. Flash-Lite 3.1 llevó la mayor parte del tráfico observado. GPT-OSS 20B completó el ciclo de una herramienta sintética en 0,62 s. |
| Chat con prioridad de calidad | Neon Medium dentro de `agy` → Flash 3.8 / Flash Latest → modelos nativos de mayor capacidad del pool. | Google publica para Neon XHigh un 56,3% en AutomationBench. Ese resultado orienta la elección de familia y queda pendiente medir Neon Medium en Ian. Carbon y Orchestrator quedan disponibles para selección explícita. |
| Notas, memoria, vida, calendario, finanzas, navegación y tareas con herramientas | Cadena nativa de calidad con Flash 3.8 / Flash Latest y respaldos GPT-OSS 120B, Qwen y Gemma según el estado de cada candidato. | La ruta nativa conserva los contratos de herramientas y confirmaciones. OpenAI reporta en su evaluación de Retail un 67,8% para 120B y un 54,8% para 20B a esfuerzo alto. DeepMind reporta 86,4% y 85,5% en τ2 Retail para Gemma 4 31B y 26B. Son configuraciones y versiones distintas de la evaluación, así que las cifras se interpretan dentro de cada familia. |
| Taller y código | Motor nativo de calidad en automático. Si existe una elección explícita por `agy`, se comprueba su cupo antes de abrir el turno y se usa el motor integrado si está agotado. | Neon y Carbon son candidatos para evaluación del Taller con diffs y tests. Un turno que ya ejecutó herramientas conserva ese resultado parcial si el puente cae, para evitar repetir las acciones desde el comienzo. |
| Clasificación, extracción y trabajo ligero de fondo | Pool nativo ligero en sus rutas existentes. | Una clasificación sencilla no necesita consumir cupo semanal de `agy`. |
| Imagen, voz y embeddings | Rutas específicas por modalidad de la aplicación. | Un respaldo de texto no puede sustituir STT, visión o embeddings sin un adaptador y una validación de esa modalidad. Whisper y Orpheus se inventariaron. |

Fuentes de calidad. [Hydrogen](https://antigravity.google/blog/gemini-4-hydrogen-in-google-antigravity/) · [Neon](https://antigravity.google/blog/gemini-4-neon-in-google-antigravity/) · [GPT-OSS](https://deploymentsafety.openai.com/gpt-oss/a2) · [Gemma 4](https://deepmind.google/models/gemma/gemma-4/) · [Herramientas de Groq](https://console.groq.com/docs/tool-use/overview).

## Selección y observabilidad

- La selección del transporte ocurre antes del turno. Si el estado está reciente, Ian lo lee en memoria. Si falta o caducó, usa el respaldo en ese turno y arranca una actualización compartida en segundo plano. La respuesta del respaldo puede llegar mientras `/usage` sigue pendiente.
- Un grupo `agy` agotado queda excluido hasta el reinicio indicado, incluidos los cambios entre Hydrogen, Neon y Carbon. Un fallo imprevisto invalida el estado anterior. Las lecturas positivas se comparten durante veinte segundos. Una lectura de cuota fallida también lleva al camino nativo.
- En la ruta nativa se filtran los modelos pausados antes de enviar peticiones. Groq aporta cabeceras para evitar una llamada adicional al consumir el último crédito de la ventana.
- Las reservas de pago de OpenRouter requieren selección expresa o `auto-cheap` y respetan el presupuesto de la aplicación. La cuota de una suscripción y la facturación de un proveedor siguen gestionándose en sus respectivas cuentas.
- La traza nativa registra el modelo efectivo que devolvió el resultado. La suma diaria de ejecuciones por modelo de SQLite sirve como referencia operativa, con una fila por ejecución de agente y no por petición del proveedor.

En siete días naturales UTC de producción se registraron 503 ejecuciones, 373 con Flash-Lite 3.1 y 100 con Gemma 4. Las 373 ejecuciones de Flash-Lite 3.1 sumaron 3.911.575 tokens de entrada y 101.140 de salida. A tarifa estándar de texto de pago, US$0,25 y US$1,50 por millón respectivamente, equivalen a unos US$1,13 en siete días para ese modelo. Es una estimación con los tokens registrados, sin cargos adicionales y sin confirmar la factura. Dentro del cupo gratuito el coste marginal de esos tokens sería US$0. El ahorro con el refactor y la calidad en datos reales quedan sin medir. En una prueba sintética con Groq, los tres candidatos completaron llamada y respuesta de herramienta: 20B en 0,62 s, 120B en 0,85 s y Qwen en 0,43 s. Es una muestra por modelo y no permite inferir latencia media.

Antes del despliegue hay que verificar el puente desde Docker, probar el selector con los casos existentes de evals en español y comprobar especialmente consultas combinadas, llamadas con confirmación, contexto largo y agotamiento concurrente. La comprobación de calidad debe comparar acciones correctas, latencia, llamadas por turno y gasto o cuota por proveedor. [Guía de evaluación y coste](https://langfuse.com/academy/experiments/cost-optimization).
