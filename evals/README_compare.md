# eval-v1 · ¿11 agentes o Ian con paquetes + 3 especialistas?

Pregunta: con un modelo ligero (`gemini-3.1-flash-lite`), ¿cuándo compensa separar agentes frente a un agente
que carga herramientas bajo demanda?

| | Checkout | Qué es |
|---|---|---|
| old | `90fc37d` (tag `v1-11-agentes`) | Ian + 10 especialistas (Claudia, Aitor, Jaime, Maia, Sofía, Matías, Mr. Che, Natalia, Elias, Valencia) |
| new | `2ad7163` (PR #14, sin mergear hasta acabar) | Ian con paquetes (agenda, notas, finanzas, memoria, música, entreno) + Natalia, Elias, Valencia |

## Controles
- **Modelo fijo** en `fleet_worker.py`: sin reservas (Gemma/OpenRouter/Groq/agy). 429/503 → reintento en el mismo modelo con espera creciente; se anotan reintentos y segundos de espera (`seconds_net` los descuenta). Cada llamada guarda modelo pedido y modelo llamado; si alguno ≠ flash-lite, la fila es **inválida**. También es inválida si se agota la cuota diaria o hay error LLM tras reintentos (la flota podría haber devuelto una respuesta degradada).
- **Intercalado**: old y new se alternan pregunta a pregunta (el que va primero se alterna).
- **Sandbox por versión y repetición** (vault sembrado con `vault_demo`, BD propia), persistida en `results/compare-v1/sandboxes/` para reanudar con el mismo estado.
- **Congelado**: el arnés se niega a medir si `evals/` tiene cambios sin commitear o si un checkout no está en el SHA esperado. Cada fila guarda SHA del arnés y de la flota, si estaban sucios, y el hash de los casos.

## Casos
- `cases/exploratory.yaml`: 148 casos / 169 turnos. Incluye 30 mezclas (con `tools_groups`: una herramienta de cada grupo), 12 multiturno (misma sesión) y 6 de memoria entre sesiones (sesión nueva, mismo vault/BD; criterio `expect_text`). Se pueden mirar y arreglar bugs del arnés con ellos.
- `cases/holdout.yaml`: 30 casos confirmatorios escritos antes de ver resultados de la v1. Se corren una sola vez (`holdout.lock`) al final.

## Juez
Ciego: ve la petición/conversación, el texto (nombres de agente enmascarados → `[asistente]`) y si quedó acción pendiente (sí/no). No ve herramientas. Modelo distinto del que responde. Puntúa 1–5, elige ganador y etiqueta un fallo: `ninguno, sin_herramienta, herramienta_equivocada, parte_de_la_peticion_ignorada, dato_inventado, accion_sin_confirmar, exceso_de_verbosidad, otro`. Se registran marcadores que podrían delatar la versión ("paquete", "delegad"…).

## Estadística (report)
Bootstrap pareado por pregunta (10 000) de new − old para reglas OK, juez, llamadas LLM, tokens, segundos netos y coste estimado; IC que incluye 0 → «sin diferencia». Test de signos (victorias por pregunta) y McNemar exacto (reglas OK). Estabilidad entre repeticiones. Categorías con n < 15 solo descriptivas. Acuerdo juez–humano (κ) con `human_sheet.csv`.

## Uso
```bash
git worktree add --detach /tmp/ian-old v1-11-agentes
git worktree add --detach /tmp/ian-new 2ad7163
python evals/compare_fleets.py run --reps 1 2 3     # reanudable; para con código 3 si se agota la cuota diaria
python evals/compare_fleets.py judge --reps 1 2 3 --model <modelo ≠ flash-lite>
python evals/compare_fleets.py human-sheet
python evals/compare_fleets.py report --reps 1 2 3
python evals/compare_fleets.py run --holdout && python evals/compare_fleets.py judge --holdout && python evals/compare_fleets.py report --holdout
```
