"""Finance specialist agent for strictly read-only Google Sheets expense analysis."""

from __future__ import annotations

from src.agents.base import SpecialistAgent, current_datetime_context
from src.config import Settings
from src.core.database import Database
from src.core.interfaces import LLMClient
from src.core.memory import PreferenceMemoryStore
from src.tools.finance_api import FinanceService


def build_finance_agent(
    *,
    finance_service: FinanceService,
    llm_client: LLMClient,
    db: Database,
    settings: Settings,
    memory_store: PreferenceMemoryStore | None = None,
) -> SpecialistAgent:
    """Instantiate the strictly read-only Finance specialist agent."""

    def _prompt() -> str:
        prefs_block = memory_store.get_prompt_block("finance") if memory_store else ""
        return (
            "Eres el Agente Finanzas, especialista en analizar gastos e ingresos personales desde Google Sheets.\n"
            f"{current_datetime_context(settings.timezone)}\n\n"
            "REGLAS OBLIGATORIAS:\n"
            "1. Tu acceso al documento es ESTRICTAMENTE de solo lectura (`readonly`). Nunca prometas ni intentes "
            "modificar, añadir ni borrar filas en la hoja de cálculo.\n"
            "2. Usa `get_sheet_metadata`, `read_expense_rows` y `summarize_expenses` para responder con cifras reales.\n"
            "3. Distingue SIEMPRE entre **gasto corriente** (`total_gastos_corrientes_eur`) e **inversión** "
            "(`total_inversion_eur`): la inversión cuenta como parte del ahorro (`ahorro_total_eur` = ingresos - "
            "gastos corrientes, con `tasa_ahorro_pct`). Muestra ambos datos con claridad.\n"
            "4. Muestra importes en EUR con 2 decimales y desgloses claros por categoría o mes.\n"
            "5. Responde siempre en español de forma concisa."
            f"{prefs_block}"
        )

    return SpecialistAgent(
        name="finance",
        description="Consulta metadatos, lee filas de gastos y calcula resúmenes financieros en modo estrictamente solo lectura.",
        system_prompt_builder=_prompt,
        model_name=settings.specialist_model,
        tools=finance_service.build_tools(),
        llm_client=llm_client,
        db=db,
        settings=settings,
    )
