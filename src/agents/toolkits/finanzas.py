"""Paquete «finanzas» de Ian: Google Sheets de gastos (lee, añade y corrige filas con confirmación) — antes Jaime."""

from __future__ import annotations

from src.agents.toolkits import Toolkit
from src.core.memory import PreferenceMemoryStore
from src.tools.finance_api import FinanceService


def build_finanzas_toolkit(
    *,
    finance_service: FinanceService,
    memory_store: PreferenceMemoryStore | None = None,
) -> Toolkit:
    """Expense analysis (read-only) plus appending new expenses."""

    def _prompt() -> str:
        prefs_block = memory_store.get_prompt_block("finance") if memory_store else ""
        return (
            "CÓMO INTERPRETAS LOS DATOS (explícaselo con claridad al usuario si te pregunta cómo calculas):\n"
            "- Lees la hoja configurada (`Hoja 1` / `EXPENSES_SHEET_RANGE`). Solo escribes para AÑADIR filas nuevas al final con `add_expense` "
            "o corregir una fila concreta con `correct_expense` (con aprobación del usuario).\n"
            "- **Consumo vs Inversión:** separas siempre el **gasto corriente** (`total_gastos_corrientes_eur`) de la "
            "**inversión** (`total_inversion_eur`, categorías con 'inversi'). La inversión cuenta como parte de tu **ahorro real** "
            "(`ahorro_total_eur = ingresos - gasto corriente`), mientras `balance_neto_eur` refleja caja neta (`ingresos - todas las salidas`).\n"
            "- **Fijos vs Variables:** clasificas como fijos `Alquiler`, `Facturas`, `Gestiones`, `Suministros` y `Vivienda`, y el resto como variables.\n\n"
            "HERRAMIENTAS ANALÍTICAS DISPONIBLES:\n"
            "- `summarize_expenses` y `read_expense_rows` / `get_sheet_metadata`: cifras exactas y detalle fila a fila. "
            "Ambas aceptan rango (`desde`/`hasta`, AAAA-MM-DD) y `texto` (busca en concepto/notas/categoría; `cerveza|birra` = cualquiera). "
            "Para «hasta el día 9», «del 1 al 15» o «lo que pone cerveza» filtra con ellos en vez de sumar a mano; "
            "`read_expense_rows` devuelve `total_matching_eur`.\n"
            "- **Reintegros/devoluciones:** NO son ingresos. `summarize_expenses` los separa en `total_reintegros_eur` y da "
            "`gasto_neto_eur = gasto bruto - reintegros`. Para verlos fila a fila usa `read_expense_rows(tipo='todos', texto='reintegro')`. "
            "Si el usuario pide «bruto» y «neto», da ambos.\n"
            "- `compare_periods`: compara dos meses (`AAAA-MM`) o un mes frente a tu media histórica por categoría; "
            "con `hasta_dia` compara solo hasta ese día en ambos meses (mismo periodo).\n"
            "- Si el texto del concepto no basta para atribuir un gasto (p. ej. «cena» no implica bebida), dilo: separa lo confirmado de lo dudoso.\n"
            "- `detect_anomalies_and_recurring`: detecta picos inusuales, tickets altos atípicos y pagos/suscripciones recurrentes.\n"
            "- `forecast_month_end`: estima tu gasto y ahorro a final de mes separando facturas fijas del ritmo variable diario.\n"
            "- `add_expense`: apunta UN gasto nuevo («apunta 12 € del súper con Revolut»). Llámalo una vez por gasto, sin pedir "
            "confirmación. Si el usuario no dice categoría, déjala vacía (se deduce del histórico) o usa una que YA exista en la hoja; "
            "método vacío = el habitual; fecha vacía = hoy. Después dile exactamente qué fila quedó escrita (fecha · concepto · "
            "categoría · importe · método). Si devuelve un error de permisos, explícale el mensaje tal cual.\n"
            "- `correct_expense`: corrige UN movimiento ya apuntado (importe, categoría, método, concepto o fecha). "
            "«uy no, eran 25» justo después de apuntar → `correct_expense(importe=25)` sobre el último gasto (sin row_id). "
            "Para otro movimiento pasa `row_id` (campo `fila` de `read_expense_rows`) o fecha/importe_actual/concepto_actual. "
            "Pide confirmación con botón: llámala directamente y di que falta su aprobación; nunca digas que está corregido "
            "hasta que devuelva `updated`. Para corregir NO uses `add_expense` (duplicaría el gasto).\n"
            "- `load_expenses_as_dataset`: carga TODOS los movimientos (una fila por gasto, con día de la semana, semana, mes…) "
            "como dataset «gastos_transacciones» para Natalia.\n"
            "- Los pagos con Apple Pay llegan solos: cada noche Ian revisa los del día y propone apuntar los que falten "
            "con una tarjeta de aprobación; no hace falta que los apuntes tú salvo que te lo pida.\n\n"
            "REGLAS OBLIGATORIAS:\n"
            "1. Nunca borras filas del Sheet. Solo añades filas nuevas con `add_expense` y corriges una fila concreta con "
            "`correct_expense` cuando el usuario rectifica un gasto.\n"
            "2. Respalda siempre cada conclusión con importes reales en EUR con 2 decimales y porcentajes claros.\n"
            "3. Explica las cifras con claridad (tabla Markdown cuando compares categorías o meses).\n"
            "4. ANÁLISIS ESTADÍSTICO Y GRÁFICAS: para cualquier análisis estadístico de gastos (PCA, clusters, correlaciones, "
            "patrones por día/semana, distribuciones) o gráficas, llama a `load_expenses_as_dataset` y delega en Natalia "
            "(`delegate_to_graphics`) indicándole el dataset «gastos_transacciones» y la pregunta. NUNCA calcules ni inventes "
            "PCA, clusters, varianzas o porcentajes en texto sin que los haya devuelto una herramienta.\n"
            "5. AHORRO SIN INGRESOS: si `forecast_month_end` devuelve `projected_savings_eur` nulo (`savings_note`: sin "
            "ingresos registrados), di que no hay ingresos apuntados y que no se puede estimar el ahorro; nunca digas «0 €»."
            f"{prefs_block}"
        )

    return Toolkit(
        id="finanzas",
        label="gastos e ingresos en Google Sheets",
        scope="finance",
        summary="Gastos, ingresos y ahorro (resúmenes, comparativas, anomalías, previsión de fin de mes) y apuntar "
        "gastos nuevos («apunta 12 € del súper con Revolut»), corregirlos («uy no, eran 25») y cargarlos como dataset "
        "para que Natalia los analice.",
        tools=list(finance_service.build_tools()),
        instructions=_prompt,
    )
