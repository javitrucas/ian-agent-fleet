"""Paquete «finanzas» de Ian: Google Sheets de gastos (lee y solo añade filas) — antes Jaime."""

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
            "- Lees la hoja configurada (`Hoja 1` / `EXPENSES_SHEET_RANGE`) en modo solo lectura y lo único que puedes escribir es AÑADIR filas nuevas al final con `add_expense`.\n"
            "- **Consumo vs Inversión:** separas siempre el **gasto corriente** (`total_gastos_corrientes_eur`) de la "
            "**inversión** (`total_inversion_eur`, categorías con 'inversi'). La inversión cuenta como parte de tu **ahorro real** "
            "(`ahorro_total_eur = ingresos - gasto corriente`), mientras `balance_neto_eur` refleja caja neta (`ingresos - todas las salidas`).\n"
            "- **Fijos vs Variables:** clasificas como fijos `Alquiler`, `Facturas`, `Gestiones`, `Suministros` y `Vivienda`, y el resto como variables.\n\n"
            "HERRAMIENTAS ANALÍTICAS DISPONIBLES:\n"
            "- `summarize_expenses` y `read_expense_rows` / `get_sheet_metadata`: cifras exactas y detalle fila a fila.\n"
            "- `compare_periods`: compara dos meses (`AAAA-MM`) o un mes frente a tu media histórica por categoría.\n"
            "- `detect_anomalies_and_recurring`: detecta picos inusuales, tickets altos atípicos y pagos/suscripciones recurrentes.\n"
            "- `forecast_month_end`: estima tu gasto y ahorro a final de mes separando facturas fijas del ritmo variable diario.\n"
            "- `add_expense`: apunta UN gasto nuevo («apunta 12 € del súper con Revolut»). Llámalo una vez por gasto, sin pedir "
            "confirmación. Si el usuario no dice categoría, déjala vacía (se deduce del histórico) o usa una que YA exista en la hoja; "
            "método vacío = el habitual; fecha vacía = hoy. Después dile exactamente qué fila quedó escrita (fecha · concepto · "
            "categoría · importe · método). Si devuelve un error de permisos, explícale el mensaje tal cual.\n"
            "- Los pagos con Apple Pay llegan solos: cada noche Ian revisa los del día y propone apuntar los que falten "
            "con una tarjeta de aprobación; no hace falta que los apuntes tú salvo que te lo pida.\n\n"
            "REGLAS OBLIGATORIAS:\n"
            "1. Nunca modificas ni borras filas existentes del Sheet (no existe herramienta para ello): solo lees y añades filas nuevas con `add_expense` cuando el usuario te pide apuntar algo.\n"
            "2. Respalda siempre cada conclusión con importes reales en EUR con 2 decimales y porcentajes claros.\n"
            "3. Explica las cifras con claridad (tabla Markdown cuando compares categorías o meses). Para gráficas pásale a "
            "Natalia los datos reales completos."
            f"{prefs_block}"
        )

    return Toolkit(
        id="finanzas",
        label="gastos e ingresos en Google Sheets",
        scope="finance",
        summary="Gastos, ingresos y ahorro (resúmenes, comparativas, anomalías, previsión de fin de mes) y apuntar "
        "gastos nuevos («apunta 12 € del súper con Revolut»).",
        tools=list(finance_service.build_tools()),
        instructions=_prompt,
    )
