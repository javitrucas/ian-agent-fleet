"""Dynamic user-preference memory synced between SQLite and Obsidian (`02_Areas/Preferencias_Agentes.md`)."""

from __future__ import annotations

import logging
from datetime import date
from typing import Any

from src.core.database import Database
from src.core.interfaces import ToolSpec
from src.tools.obsidian import ObsidianVaultService, _render_markdown

logger = logging.getLogger(__name__)

PREFERENCES_NOTE_PATH = "02_Areas/Preferencias_Agentes.md"
VALID_SCOPES = ("global", "orchestrator", "calendar", "finance", "librarian", "engineer")


class PreferenceMemoryStore:
    """Stores learned agent rules in SQLite and keeps an auditable Obsidian note synchronized."""

    def __init__(self, db: Database, vault_service: ObsidianVaultService) -> None:
        self.db = db
        self.vault_service = vault_service
        self._ensure_preferences_note()

    def _ensure_preferences_note(self) -> None:
        target = self.vault_service.vault_path / PREFERENCES_NOTE_PATH
        if not target.exists():
            self._sync_to_obsidian(commit=False)

    def _sync_to_obsidian(self, *, commit: bool = True) -> str | None:
        """Render active & superseded rules into `02_Areas/Preferencias_Agentes.md`."""
        active = self.db.get_active_preferences()
        history = self.db.list_all_preferences(limit=40)
        today = date.today().isoformat()

        meta = {
            "tags": ["memoria", "preferencias", "aprendizaje"],
            "updated": today,
            "summary": "Reglas y preferencias dinámicas aprendidas de las conversaciones con el usuario.",
        }

        lines = [
            "# Preferencias y Aprendizaje de los Agentes",
            "",
            "Este documento se actualiza automáticamente cuando el **Agente de Memoria** detecta preferencias, "
            "correcciones o formatos deseados en tus conversaciones. Una regla más reciente con la misma clave "
            "sustituye automáticamente a la anterior.",
            "",
            "## Reglas activas actuales",
            "",
        ]
        if not active:
            lines.append("*(Todavía no se han guardado preferencias personalizadas).*")
        else:
            lines.append("| Ámbito | Clave | Regla aprendida | Actualizada |")
            lines.append("| :--- | :--- | :--- | :--- |")
            for p in active:
                rule_clean = p["rule_text"].replace("|", "/").replace("\n", " ")
                lines.append(f"| `{p['scope']}` | `{p['pref_key']}` | {rule_clean} | {p['updated_at'][:10]} |")

        superseded = [h for h in history if h["status"] == "superseded"]
        if superseded:
            lines.extend(["", "## Historial de reglas reemplazadas", ""])
            for item in superseded[:15]:
                lines.append(
                    f"- ~~[{item['scope']} / `{item['pref_key']}`] {item['rule_text']}~~ "
                    f"*(reemplazada el {item['updated_at'][:10]})*"
                )

        if commit:
            self.vault_service._git_backup_before_write("sync preferences memory")

        target = self.vault_service.vault_path / PREFERENCES_NOTE_PATH
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(_render_markdown(meta, "\n".join(lines)), encoding="utf-8")

        if commit:
            return self.vault_service._git_commit_if_dirty(f"memory: sync {PREFERENCES_NOTE_PATH}")
        return None

    def save_preference(
        self,
        scope: str,
        pref_key: str,
        rule_text: str,
        reason: str = "",
    ) -> dict[str, Any]:
        """Save or update a learned preference rule (superseding older rules with the same `pref_key`)."""
        clean_scope = scope.strip().lower()
        if clean_scope not in VALID_SCOPES:
            clean_scope = "global"

        saved = self.db.upsert_preference(
            scope=clean_scope,
            pref_key=pref_key,
            rule_text=rule_text,
            reason=reason,
        )
        commit_sha = self._sync_to_obsidian(commit=True)
        return {
            "status": "saved",
            "preference": saved,
            "obsidian_note": PREFERENCES_NOTE_PATH,
            "git_commit": commit_sha,
        }

    def list_active_preferences(self, scope: str = "") -> dict[str, Any]:
        """List active learned preferences optionally filtered by scope."""
        scopes = [scope.strip().lower()] if scope.strip() else None
        prefs = self.db.get_active_preferences(scopes=scopes)
        return {"count": len(prefs), "preferences": prefs, "obsidian_note": PREFERENCES_NOTE_PATH}

    def supersede_preference(self, pref_key_or_id: str) -> dict[str, Any]:
        """Deactivate an outdated learned preference by key or numeric ID."""
        count = self.db.supersede_preference(pref_key_or_id)
        if count == 0:
            return {"status": "not_found", "key": pref_key_or_id}
        commit_sha = self._sync_to_obsidian(commit=True)
        return {"status": "superseded", "count": count, "obsidian_note": PREFERENCES_NOTE_PATH, "git_commit": commit_sha}

    def get_prompt_block(self, scope: str) -> str:
        """Build a concise prompt block of active learned preferences for `scope` (+ `global`)."""
        scopes = ["global"] if scope == "global" else ["global", scope]
        prefs = self.db.get_active_preferences(scopes=scopes)
        if not prefs:
            return ""
        lines = ["\nPREFERENCIAS APRENDIDAS DEL USUARIO (aplícalas siempre; las más recientes prevalecen):"]
        for p in prefs[-12:]:
            lines.append(f"- [{p['scope']}:{p['pref_key']}] {p['rule_text']}")
        return "\n".join(lines)

    def build_tools(self) -> list[ToolSpec]:
        """Expose Memory Store tools to the Memory Agent."""
        return [
            ToolSpec(
                name="list_active_preferences",
                description="Lista las preferencias activas actuales para evitar duplicados o actualizar claves existentes.",
                parameters={
                    "type": "object",
                    "properties": {
                        "scope": {
                            "type": "string",
                            "enum": ["", "global", "orchestrator", "calendar", "finance", "librarian", "engineer"],
                            "description": "Ámbito opcional a filtrar.",
                        }
                    },
                },
                func=self.list_active_preferences,
            ),
            ToolSpec(
                name="save_preference",
                description=(
                    "Guarda o actualiza una preferencia aprendida del usuario en SQLite y en Obsidian "
                    "(`02_Areas/Preferencias_Agentes.md`). Reutiliza `pref_key` si actualiza una regla previa."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "scope": {
                            "type": "string",
                            "enum": ["global", "orchestrator", "calendar", "finance", "librarian", "engineer"],
                            "description": "Agente al que aplica la regla.",
                        },
                        "pref_key": {
                            "type": "string",
                            "description": "Identificador estable snake_case (ej: calendar_default_range, finance_investment_as_savings).",
                        },
                        "rule_text": {
                            "type": "string",
                            "description": "Instrucción concreta y accionable en español para ese agente.",
                        },
                        "reason": {
                            "type": "string",
                            "description": "Frase o contexto del usuario que originó este aprendizaje.",
                        },
                    },
                    "required": ["scope", "pref_key", "rule_text"],
                },
                func=self.save_preference,
            ),
            ToolSpec(
                name="supersede_preference",
                description="Desactiva una preferencia antigua cuando el usuario la contradice o pide olvidarla.",
                parameters={
                    "type": "object",
                    "properties": {
                        "pref_key_or_id": {"type": "string", "description": "Clave `pref_key` o ID numérico a desactivar."}
                    },
                    "required": ["pref_key_or_id"],
                },
                func=self.supersede_preference,
            ),
        ]
