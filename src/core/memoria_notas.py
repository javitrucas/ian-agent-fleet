"""Agentic memory as vault notes: pistas (`_ian/Pistas/`) and rules (`_ian/Reglas/`).

The vault is the source of truth; SQLite (`semantic_memories`, `learned_preferences`) is an
index rebuilt from these notes. Each pista or rule is one note:

* frontmatter: machine fields (`tipo`, `clave`, `estado`, `confianza`, `evidencias`…);
* body: `# <texto>` (pistas) or `# <título>` + paragraph (rules), so Javi can correct a pista
  or a rule straight from Obsidian. The next read picks the change up.

Deleting the note (or setting `estado: caducada` / `estado: sustituida`) retires the memory.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from src.core.vault_provenance import AGENT_ZONE, ORIGIN_AGENT, stamp_new_note
from src.tools.obsidian import _parse_frontmatter, _render_markdown, _slugify

PISTAS_DIR = f"{AGENT_ZONE}/Pistas"
REGLAS_DIR = f"{AGENT_ZONE}/Reglas"
LEGACY_MEMORY_DIR = f"{AGENT_ZONE}/Memoria"

ESTADO_ACTIVA = "activa"
ESTADOS_RETIRADOS = {"caducada", "sustituida", "retirada", "olvidada"}

# Provenance of a memory (`fuente` in the frontmatter and in SQLite). Only `usuario` is confirmed:
# it is what Javi wrote, edited or approved. The rest are unconfirmed and can be superseded.
FUENTE_USUARIO = "usuario"
FUENTE_INFERIDO = "inferido"
FUENTE_HERRAMIENTA = "herramienta"
FUENTE_WEB = "web"
FUENTE_AGENTE = "agente"
FUENTES = (FUENTE_USUARIO, FUENTE_INFERIDO, FUENTE_HERRAMIENTA, FUENTE_WEB, FUENTE_AGENTE)
FUENTES_NO_FIABLES = (FUENTE_HERRAMIENTA, FUENTE_WEB)


def normalize_fuente(value: Any, default: str = FUENTE_AGENTE) -> str:
    raw = str(value or "").strip().lower()
    return raw if raw in FUENTES else default

# Which notes this process has written (kind, key) → path. A tracked note that disappears
# from the vault was deleted by Javi, so the memory is retired; an untracked active row
# gets its note (re)written instead of being retired.
NOTES_TRACKING_DDL = """
CREATE TABLE IF NOT EXISTS memoria_notas (
    kind TEXT NOT NULL,
    key TEXT NOT NULL,
    path TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (kind, key)
);
"""

_SCOPE_LABELS = {
    "global": "todos",
    "orchestrator": "Ian",
    "calendar": "agenda",
    "finance": "finanzas",
    "librarian": "notas",
    "memory": "memoria",
    "music": "música",
    "trainer": "entreno",
    "engineer": "Valencia",
    "graphics": "Natalia",
    "browser": "Elias",
    "teacher": "Ian",
}


def scope_label(scope: str) -> str:
    return _SCOPE_LABELS.get((scope or "").strip().lower(), scope or "todos")


def pista_path(fact_key: str) -> str:
    return f"{PISTAS_DIR}/{_slugify(fact_key.replace('_', ' ').strip().capitalize())}.md"


def regla_path(pref_key: str) -> str:
    return f"{REGLAS_DIR}/{_slugify(pref_key.replace('_', ' ').strip().capitalize())}.md"


def _day(value: Any) -> str:
    return str(value or "")[:10]


def _wikilink(rel_path: str, label: str = "") -> str:
    target = rel_path[:-3] if rel_path.endswith(".md") else rel_path
    return f"[[{target}|{label}]]" if label else f"[[{target}]]"


def render_pista(
    fact: dict[str, Any],
    *,
    miembro: str = "",
    miembro_path: str = "",
    related: list[dict[str, Any]] | None = None,
    history: list[dict[str, Any]] | None = None,
    evidence: list[str] | None = None,
) -> str:
    """Markdown for one pista (agent deduction about Javi)."""
    active = str(fact.get("status") or "active") == "active"
    meta: dict[str, Any] = {
        "title": str(fact.get("summary") or "")[:90],
        "tipo": "pista",
        "clave": str(fact.get("fact_key") or ""),
        "categoria": str(fact.get("category") or "contexto"),
        "estado": ESTADO_ACTIVA if active else "caducada",
        "evidencias": int(fact.get("evidence_count") or 1),
        "vigente_desde": _day(fact.get("valid_from") or fact.get("created_at")),
    }
    if not active:
        meta["vigente_hasta"] = _day(fact.get("valid_until") or fact.get("updated_at"))
    if miembro:
        meta["miembro"] = miembro
    fuente = normalize_fuente(fact.get("fuente"))
    meta["fuente"] = fuente
    if not active:
        # Why it is no longer valid, and what replaced it (resolved by the store from `superseded_by_id`).
        if str(fact.get("superseded_reason") or "").strip():
            meta["motivo"] = str(fact["superseded_reason"]).strip()
        if str(fact.get("superseded_by_key") or "").strip():
            meta["sustituida_por"] = str(fact["superseded_by_key"]).strip()
    tags = [str(t) for t in (fact.get("tags") or []) if str(t).strip()]
    meta["tags"] = sorted(set(["pista", *tags]))
    meta["summary"] = str(fact.get("summary") or "")
    stamp_new_note(meta, origin=ORIGIN_AGENT, author="memory", confidence=float(fact.get("confidence") or 0.6))

    lines = [f"# {str(fact.get('summary') or '').strip()}", ""]
    details = str(fact.get("details") or "").strip()
    if details:
        lines += [details, ""]
    if fuente == FUENTE_USUARIO:
        lines += [
            "> [!info] Pista confirmada por Javi (la has escrito o corregido tú).",
            "> Los agentes no la sustituyen por su cuenta; borra la nota (o pon `estado: caducada`) para que Ian la olvide.",
            "",
        ]
    else:
        lines += [
            "> [!info] Pista deducida por Ian, no confirmada por Javi.",
            "> Corrige el título o el texto si no es así; borra la nota (o pon `estado: caducada`) para que Ian la olvide.",
            "",
        ]
    if miembro_path:
        lines += [f"Quién lo sabe mejor: {_wikilink(miembro_path, miembro or Path(miembro_path).stem)}", ""]
    if evidence:
        lines += ["## Evidencia", "", *[f"- {e}" for e in evidence], ""]
    if related:
        lines += ["## Relacionado", ""]
        lines += [f"- {_wikilink(r['path'], r.get('title') or '')}" for r in related]
        lines.append("")
    if history:
        lines += ["## Antes", ""]
        lines += [f"- ~~{h.get('summary')}~~ (hasta {_day(h.get('valid_until') or h.get('updated_at'))})" for h in history]
        lines.append("")
    return _render_markdown(meta, "\n".join(lines))


def render_regla(pref: dict[str, Any], *, history: list[dict[str, Any]] | None = None) -> str:
    """Markdown for one behaviour rule of the agents."""
    active = str(pref.get("status") or "active") == "active"
    key = str(pref.get("pref_key") or "")
    meta: dict[str, Any] = {
        "title": key.replace("_", " ").capitalize(),
        "tipo": "regla",
        "clave": key,
        "ambito": str(pref.get("scope") or "global"),
        "estado": ESTADO_ACTIVA if active else "sustituida",
        "evidencias": int(pref.get("evidence_count") or 1),
        "vigente_desde": _day(pref.get("valid_from") or pref.get("created_at")),
    }
    if not active:
        meta["vigente_hasta"] = _day(pref.get("valid_until") or pref.get("updated_at"))
    meta["fuente"] = normalize_fuente(pref.get("fuente"))
    meta["tags"] = ["regla", f"ambito-{meta['ambito']}"]
    meta["summary"] = str(pref.get("rule_text") or "")[:200]
    stamp_new_note(meta, origin=ORIGIN_AGENT, author="memory", confidence=float(pref.get("confidence") or 0.9))

    lines = [
        f"# {meta['title']}",
        "",
        str(pref.get("rule_text") or "").strip(),
        "",
        f"> [!info] Regla de comportamiento para: {scope_label(meta['ambito'])}.",
        "> Edita el párrafo de arriba para cambiarla; borra la nota (o pon `estado: sustituida`) para quitarla.",
        "",
    ]
    reason = str(pref.get("reason") or "").strip()
    if reason:
        lines += ["## Por qué", "", reason, ""]
    if history:
        lines += ["## Antes", ""]
        lines += [f"- ~~{h.get('rule_text')}~~ (hasta {_day(h.get('valid_until') or h.get('updated_at'))})" for h in history]
        lines.append("")
    return _render_markdown(meta, "\n".join(lines))


@dataclass
class ParsedNote:
    kind: str  # "pista" | "regla"
    path: str
    key: str
    active: bool
    text: str  # pista summary / rule text
    details: str = ""
    category: str = "contexto"
    scope: str = "global"
    confidence: float | None = None
    tags: list[str] = field(default_factory=list)
    reason: str = ""
    fuente: str = ""  # "" when the note does not say (older notes)
    origen: str = ""  # `origen` frontmatter: "agente" for notes the agents wrote
    sustituida_por: str = ""  # informational: key of the pista that replaced this one
    motivo: str = ""  # informational: why the pista stopped being valid


def _paragraphs_before_sections(body: str) -> list[str]:
    """Plain paragraphs after the H1 and before the first `## ` heading (callouts excluded)."""
    out: list[str] = []
    current: list[str] = []
    for raw in body.splitlines():
        line = raw.rstrip()
        if line.startswith("## "):
            break
        if line.startswith("# ") or line.startswith(">") or line.startswith("Quién lo sabe mejor:"):
            if current:
                out.append(" ".join(current).strip())
                current = []
            continue
        if not line.strip():
            if current:
                out.append(" ".join(current).strip())
                current = []
            continue
        current.append(line.strip())
    if current:
        out.append(" ".join(current).strip())
    return [p for p in out if p]


def _section(body: str, title: str) -> str:
    m = re.search(rf"^## {re.escape(title)}\s*\n(.*?)(?=^## |\Z)", body, flags=re.MULTILINE | re.DOTALL)
    return m.group(1).strip() if m else ""


def _h1(body: str) -> str:
    for line in body.splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return ""


def _float(value: Any) -> float | None:
    try:
        return max(0.1, min(1.0, float(value)))
    except (TypeError, ValueError):
        return None


def parse_note(raw: str, rel_path: str) -> ParsedNote | None:
    meta, body = _parse_frontmatter(raw)
    kind = str(meta.get("tipo") or "").strip().lower()
    if kind not in {"pista", "regla"}:
        kind = "pista" if rel_path.startswith(PISTAS_DIR + "/") else "regla"
    key = str(meta.get("clave") or "").strip().lower().replace(" ", "_")
    if not key:
        key = re.sub(r"[^a-z0-9_]+", "_", Path(rel_path).stem.lower()).strip("_")
    estado = str(meta.get("estado") or ESTADO_ACTIVA).strip().lower()
    active = estado not in ESTADOS_RETIRADOS
    tags = [str(t).strip().lower() for t in (meta.get("tags") or []) if str(t).strip()]
    paragraphs = _paragraphs_before_sections(body)
    fuente_raw = str(meta.get("fuente") or "").strip().lower()
    fuente = fuente_raw if fuente_raw in FUENTES else ""
    origen = str(meta.get("origen") or "").strip().lower()
    if kind == "pista":
        text = _h1(body) or str(meta.get("summary") or "").strip()
        return ParsedNote(
            kind="pista",
            path=rel_path,
            key=key,
            active=active,
            text=text,
            details="\n\n".join(paragraphs),
            category=str(meta.get("categoria") or "contexto").strip().lower(),
            confidence=_float(meta.get("confianza")),
            tags=[t for t in tags if t != "pista"],
            fuente=fuente,
            origen=origen,
            sustituida_por=str(meta.get("sustituida_por") or "").strip(),
            motivo=str(meta.get("motivo") or "").strip(),
        )
    text = paragraphs[0] if paragraphs else str(meta.get("summary") or "").strip()
    return ParsedNote(
        kind="regla",
        path=rel_path,
        key=key,
        active=active,
        text=text,
        scope=str(meta.get("ambito") or "global").strip().lower(),
        confidence=_float(meta.get("confianza")),
        reason=_section(body, "Por qué"),
        fuente=fuente,
        origen=origen,
    )


def scan_notes(vault_path: Path, folder: str) -> dict[str, ParsedNote]:
    """Parsed notes in `folder` keyed by `clave` (newest file wins on duplicate keys)."""
    base = vault_path / folder
    if not base.is_dir():
        return {}
    out: dict[str, ParsedNote] = {}
    for path in sorted(base.glob("*.md"), key=lambda p: p.stat().st_mtime):
        rel = path.relative_to(vault_path).as_posix()
        try:
            parsed = parse_note(path.read_text(encoding="utf-8", errors="replace"), rel)
        except OSError:
            continue
        if parsed is not None and parsed.text:
            out[parsed.key] = parsed
    return out


def folder_signature(vault_path: Path, folders: list[str]) -> tuple:
    sig: list[tuple[str, int, int]] = []
    for folder in folders:
        base = vault_path / folder
        if not base.is_dir():
            continue
        for path in base.glob("*.md"):
            try:
                st = path.stat()
            except OSError:
                continue
            sig.append((path.name, st.st_mtime_ns, st.st_size))
    return tuple(sorted(sig))
