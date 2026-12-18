"""Transactive memory for Ian's fleet: «quién sabe qué» (Wegner; Lewis 2003).

A group remembers by splitting the work: each member specialises, everybody shares a
*directory* of who knows what, and to know something you ask the one who knows instead of
keeping a copy. In Ian the members are:

* the stores of the vault: Javi's own notes (personal memory, the truth), pistas, rules and
  Ian's diary (agentic memory);
* Ian's packages (agenda, entreno, finanzas, música) and the specialists (Natalia, Elias,
  Valencia), whose knowledge lives in external sources (Calendar, Garmin, the expenses sheet…).

The directory is agentic memory: one note per member in ``_ian/Miembros/`` plus the index
``_ian/Sistema/Quién sabe qué.md``. It only holds *pointers* (where the knowledge lives and how
to ask for it), never copies. Three processes:

1. **Guardar** — ``guardar(contenido, tipo)`` with a fixed policy: what Javi asks to remember goes
   to his notes (``Yo.md`` for identity, the note of its topic otherwise); deductions go to
   pistas; behaviour rules to rules.
2. **Recordar** — ``recordar(consulta)`` routes the question (``rutas``), searches the vault
   stores and says which external member to ask.
3. **Actualizar** — pointers are validated against the real fleet at start-up (broken ones are
   marked and skipped) and the notes are rebuilt nightly with usage stats.

Every query and write is logged with metadata only (no text of Javi's), so arms can be compared.
"""

from __future__ import annotations

import json
import logging
import re
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Protocol

from src.core.database import Database
from src.core.embeddings import local_semantic_vector
from src.core.interfaces import ToolSpec
from src.core.memoria_notas import PISTAS_DIR, REGLAS_DIR
from src.core.vault_provenance import (
    AGENT_ZONE,
    ORIGIN_AGENT,
    autonomous_writer,
    is_agent_zone,
    requested_writer,
    stamp_new_note,
)
from src.tools.obsidian import _parse_frontmatter, _render_markdown

logger = logging.getLogger(__name__)

MEMBERS_DIR = f"{AGENT_ZONE}/Miembros"
DIRECTORY_INDEX_PATH = f"{AGENT_ZONE}/Sistema/Quién sabe qué.md"
DIARY_DIR = f"{AGENT_ZONE}/Diario"
PERSONAL_PROFILE_PATH = "02_Areas/Yo.md"
PROFILE_SECTION = "Sobre mí"
TOPIC_SECTION = "Para recordar"

REGISTRY_DDL = """
CREATE TABLE IF NOT EXISTS memoria_registro (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    modo TEXT NOT NULL,
    accion TEXT NOT NULL,
    consulta_chars INTEGER NOT NULL DEFAULT 0,
    rutas_json TEXT NOT NULL DEFAULT '[]',
    respondieron_json TEXT NOT NULL DEFAULT '[]',
    fuentes_json TEXT NOT NULL DEFAULT '[]',
    resultados INTEGER NOT NULL DEFAULT 0,
    chars_devueltos INTEGER NOT NULL DEFAULT 0,
    latencia_ms INTEGER NOT NULL DEFAULT 0,
    escritura_ok INTEGER,
    destino TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_memoria_registro_fecha ON memoria_registro(created_at);
"""

# Tags too generic to say what a member knows about.
_GENERIC_TAGS = {
    "pista", "regla", "memoria", "yo", "area", "areas", "personal", "nota", "notas", "inbox", "activo",
    "sleep-cycle", "configuracion", "diario", "resumen", "ian", "agente", "sistema",
}

# Pistas that nobody has reinforced in this many days, with a single piece of evidence, expire.
PISTA_EXPIRY_DAYS = 120

_KIND_PERSONAL = "personal"
_KIND_PISTA = "pista"
_KIND_REGLA = "regla"
_KIND_DIARIO = "diario"


@dataclass(frozen=True)
class MemberSpec:
    """Static description of a member of the fleet's memory."""

    id: str
    nombre: str
    quien: str
    sabe_de: str
    palabras: tuple[str, ...]
    carpetas: tuple[str, ...] = ()  # vault folders/notes it owns (path prefixes)
    fuentes: tuple[str, ...] = ()  # knowledge outside the vault
    como_preguntar: str = ""
    # What must exist in the fleet for the pointer to be valid.
    requiere_paquete: str = ""
    requiere_herramienta: str = ""
    kind: str = ""  # store kind for vault members (personal / pista / regla / diario)


MEMBERS: tuple[MemberSpec, ...] = (
    MemberSpec(
        id="notas",
        nombre="Tus notas",
        quien="Tu memoria personal (Ian la cuida con el paquete «notas»)",
        sabe_de="Lo que Javi ha escrito o ha pedido guardar: su perfil (Yo.md), notas, ideas, recetas, lecturas, "
        "proyectos, áreas de su vida y su diario.",
        palabras=("nota", "notas", "apunte", "apuntes", "idea", "ideas", "receta", "recetas", "lectura", "libro",
                  "proyecto", "diario", "escribí", "guardé", "obsidian", "vault", "perfil"),
        carpetas=("00_Inbox", "01_Proyectos", "02_Areas", "03_Diario", "Ideas", "Recetas", "Lecturas"),
        como_preguntar="`recordar` ya busca aquí; para leer una nota entera usa `read_note` (paquete «notas»).",
        requiere_paquete="notas",
        kind=_KIND_PERSONAL,
    ),
    MemberSpec(
        id="pistas",
        nombre="Pistas",
        quien="Memoria agéntica de Ian",
        sabe_de="Lo que los agentes han deducido sobre Javi sin que él lo confirme (dónde vive, trabajo, gustos, "
        "rutinas). Son indicios, no hechos.",
        palabras=("vivo", "vive", "trabajo", "trabaja", "gusta", "gustos", "suelo", "suele", "rutina", "soy"),
        carpetas=(PISTAS_DIR,),
        como_preguntar="`recordar` ya las consulta; para corregir una, `invalidate_memory` o edita su nota.",
        kind=_KIND_PISTA,
    ),
    MemberSpec(
        id="reglas",
        nombre="Reglas de los agentes",
        quien="Memoria agéntica de Ian",
        sabe_de="Cómo quiere Javi que trabajen los agentes: formatos, rangos y calendarios por defecto, criterios.",
        palabras=("prefiero", "siempre", "nunca", "defecto", "regla", "formato", "quiero que"),
        carpetas=(REGLAS_DIR,),
        como_preguntar="`recordar` ya las consulta; para cambiar una, `save_preference` con la misma clave.",
        kind=_KIND_REGLA,
    ),
    MemberSpec(
        id="diario",
        nombre="Diario de Ian",
        quien="Memoria agéntica de Ian (resumen de cada noche)",
        sabe_de="Qué pasó cada día: de qué hablasteis, agenda, salud y gastos de ese día.",
        palabras=("ayer", "anteayer", "semana pasada", "mes pasado", "hicimos", "hablamos", "hablé", "cuándo",
                  "día", "pasó"),
        carpetas=(DIARY_DIR,),
        como_preguntar="`recall_recent_days(days, query)`.",
        kind=_KIND_DIARIO,
    ),
    MemberSpec(
        id="agenda",
        nombre="Agenda",
        quien="Ian · paquete «agenda»",
        sabe_de="Citas y eventos, correo, recordatorios, tiempo y mapas.",
        palabras=("cita", "citas", "evento", "eventos", "calendario", "agenda", "reunión", "correo", "email",
                  "recordatorio", "recordatorios", "tiempo", "lluvia", "llover", "vuelo", "viaje", "dentista"),
        carpetas=("Recordatorios",),
        fuentes=("Google Calendar", "Gmail", "previsión del tiempo", "mapas"),
        como_preguntar="`cargar_herramientas('agenda')` y consulta (`list_events`, `search_emails`…).",
        requiere_paquete="agenda",
    ),
    MemberSpec(
        id="entreno",
        nombre="Entreno",
        quien="Ian · paquete «entreno»",
        sabe_de="Entrenos reales, salud (sueño, HRV, pasos), plan de Hyrox, rutinas y marcas del gimnasio.",
        palabras=("entreno", "entrenos", "entrenar", "correr", "carrera", "running", "kilómetros", "ritmo",
                  "hyrox", "gimnasio", "garmin", "strava", "sueño", "dormí", "pasos", "marca", "rutina"),
        carpetas=("Gimnasio", f"{AGENT_ZONE}/Gimnasio"),
        fuentes=("Garmin", "Strava"),
        como_preguntar="`cargar_herramientas('entreno')` y consulta (Garmin, Strava, `list_gym_notes`).",
        requiere_paquete="entreno",
    ),
    MemberSpec(
        id="finanzas",
        nombre="Finanzas",
        quien="Ian · paquete «finanzas»",
        sabe_de="Gastos, ingresos, ahorro y presupuestos.",
        palabras=("gasto", "gastos", "gasté", "dinero", "ahorro", "ingresos", "presupuesto", "euros", "pagué",
                  "compra", "suscripción"),
        carpetas=("02_Areas/Finanzas",),
        fuentes=("hoja de gastos", "pagos de Apple Pay"),
        como_preguntar="`cargar_herramientas('finanzas')` y consulta la hoja.",
        requiere_paquete="finanzas",
    ),
    MemberSpec(
        id="musica",
        nombre="Música",
        quien="Ian · paquete «musica»",
        sabe_de="Qué escucha Javi, sus listas y lo que suena ahora.",
        palabras=("música", "canción", "canciones", "spotify", "playlist", "lista", "escuchar", "artista", "disco"),
        fuentes=("Spotify",),
        como_preguntar="`cargar_herramientas('musica')`.",
        requiere_paquete="musica",
    ),
    MemberSpec(
        id="natalia",
        nombre="Natalia",
        quien="Natalia (gráficos y análisis de datos)",
        sabe_de="Gráficos y análisis de datos que ha preparado (datasets cargados, estadísticas).",
        palabras=("gráfico", "gráfica", "análisis", "dataset", "estadística", "pca", "correlación", "tendencia"),
        fuentes=("datasets cargados", "gráficos generados"),
        como_preguntar="`delegate_to_graphics`.",
        requiere_herramienta="delegate_to_graphics",
    ),
    MemberSpec(
        id="elias",
        nombre="Elias",
        quien="Elias (navegador web)",
        sabe_de="Lo que está en la web ahora mismo: páginas, artículos, precios, horarios.",
        palabras=("web", "página", "internet", "enlace", "url", "precio", "horario", "busca en"),
        fuentes=("la web en vivo",),
        como_preguntar="`delegate_to_browser`.",
        requiere_herramienta="delegate_to_browser",
    ),
    MemberSpec(
        id="valencia",
        nombre="Valencia",
        quien="Valencia (ingeniera de la flota)",
        sabe_de="El código de Ian (repo ian-agent-fleet), sus despliegues, el CI y las tareas de ingeniería.",
        palabras=("código", "repo", "repositorio", "bug", "despliegue", "deploy", "ci", "test", "tests",
                  "error", "programar", "ingeniería"),
        fuentes=("repo ian-agent-fleet", "CI de GitHub", "tareas de ingeniería"),
        como_preguntar="`delegate_to_engineer`.",
        requiere_herramienta="delegate_to_engineer",
    ),
)

_STOP = {
    "para", "pero", "como", "este", "esta", "esto", "tengo", "tiene", "hace", "hacer", "sobre", "cuando", "donde",
    "desde", "hasta", "todo", "toda", "algo", "dime", "dame", "quiero", "puedes", "porque", "entre", "cual", "javi",
    "ian", "que", "qué", "los", "las", "del", "una", "uno", "con", "por", "mis", "tus",
}


def _fold(text: str) -> str:
    return unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode("ascii").lower()


def _stems(text: str) -> set[str]:
    """Accent-free 5-letter stems of content words (entreno/entrenos/entrenar match)."""
    words = re.findall(r"[a-z0-9]{3,}", _fold(text))
    return {w[:5] for w in words if w not in {_fold(s) for s in _STOP}}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _wikilink(rel_path: str, label: str = "") -> str:
    target = rel_path[:-3] if rel_path.endswith(".md") else rel_path
    return f"[[{target}|{label}]]" if label else f"[[{target}]]"


@dataclass
class Member:
    spec: MemberSpec
    estado: str = "ok"  # "ok" | "roto"
    motivo: str = ""
    comprobado: str = ""
    temas: list[str] = field(default_factory=list)  # learned from its notes / pistas
    notas_de_javi: str = ""  # free text Javi wrote in the member note

    @property
    def id(self) -> str:
        return self.spec.id

    @property
    def nombre(self) -> str:
        return self.spec.nombre

    @property
    def note_path(self) -> str:
        return f"{MEMBERS_DIR}/{self.spec.nombre}.md"

    @property
    def vault_member(self) -> bool:
        return bool(self.spec.kind)

    def profile_text(self) -> str:
        parts = [self.spec.nombre, self.spec.sabe_de, " ".join(self.spec.fuentes), " ".join(self.temas), self.notas_de_javi]
        return ". ".join(p for p in parts if p)

    def keyword_stems(self) -> set[str]:
        return _stems(" ".join([*self.spec.palabras, *self.temas, *self.spec.fuentes, self.spec.nombre]))


class RoutingPolicy(Protocol):
    """`rutas(tema) -> [quién]`. Fixed rule now; a credibility-weighted one can be swapped in later."""

    def rutas(self, tema: str, members: list[Member]) -> list[tuple[Member, float]]: ...


class FixedRoutingPolicy:
    """Keyword stems + embedding similarity against each member's profile. Broken members are skipped."""

    def __init__(self, embed: Callable[[str], list[float]]) -> None:
        self.embed = embed

    def rutas(self, tema: str, members: list[Member]) -> list[tuple[Member, float]]:
        text = (tema or "").strip()
        if not text:
            return []
        q_stems = _stems(text)
        active = [m for m in members if m.estado == "ok"]
        # Con una base nueva (arranque en frío) hay que embeber la consulta y TODOS los perfiles: en serie eran
        # ~12 llamadas de red seguidas (≈16 s en el primer turno). En paralelo tardan lo que la más lenta; con
        # la caché ya caliente cada una vuelve al instante.
        with ThreadPoolExecutor(max_workers=min(8, len(active) + 1)) as pool:
            q_future = pool.submit(self.embed, text)
            p_futures = [pool.submit(self.embed, m.profile_text()) for m in active]
            q_vec = q_future.result()
            p_vecs = [f.result() for f in p_futures]
        local = len(q_vec) == len(local_semantic_vector(""))
        threshold = 0.30 if local else 0.72
        scored: list[tuple[Member, float, int]] = []
        for m, p_vec in zip(active, p_vecs, strict=True):
            hits = len(q_stems & m.keyword_stems())
            sim = 0.0
            if q_vec and len(p_vec) == len(q_vec):
                from src.core.embeddings import cosine_similarity

                sim = cosine_similarity(q_vec, p_vec)
            scored.append((m, sim + 0.15 * hits, hits))
        with_hits = sorted([s for s in scored if s[2] > 0], key=lambda s: s[1], reverse=True)
        if with_hits:
            return [(m, round(score, 4)) for m, score, _ in with_hits]
        best = sorted(scored, key=lambda s: s[1], reverse=True)
        return [(m, round(score, 4)) for m, score, _ in best[:1] if score >= threshold]


class TransactiveDirectory:
    """«Quién sabe qué»: routing, recall, policy-driven saving and the member notes."""

    def __init__(
        self,
        *,
        db: Database,
        vault_service: Any,
        memory_store: Any,
        available_toolkits: set[str] | None = None,
        available_tools: set[str] | None = None,
        policy: RoutingPolicy | None = None,
        mode: str = "transactiva",
    ) -> None:
        self.db = db
        self.vault_service = vault_service
        self.memory_store = memory_store
        self.mode = mode
        self.db.ensure_schema(REGISTRY_DDL)
        self.policy: RoutingPolicy = policy or FixedRoutingPolicy(memory_store._compute_embedding)
        self.members: list[Member] = [Member(spec=s) for s in MEMBERS]
        self._notes_sig: tuple | None = None
        self.validate(available_toolkits=available_toolkits, available_tools=available_tools)

    # ------------------------------------------------------------------ pointers

    def validate(self, *, available_toolkits: set[str] | None, available_tools: set[str] | None) -> list[dict[str, str]]:
        """Check every pointer against the real fleet; broken members are marked and never routed to."""
        today = date.today().isoformat()
        broken = []
        for m in self.members:
            reason = ""
            if m.spec.requiere_paquete and available_toolkits is not None and m.spec.requiere_paquete not in available_toolkits:
                reason = f"el paquete «{m.spec.requiere_paquete}» no está cargado en la flota"
            elif m.spec.requiere_herramienta and available_tools is not None and m.spec.requiere_herramienta not in available_tools:
                reason = f"la herramienta `{m.spec.requiere_herramienta}` no existe en la flota"
            m.estado = "roto" if reason else "ok"
            m.motivo = reason
            m.comprobado = today
            if reason:
                broken.append({"miembro": m.id, "motivo": reason})
                logger.warning("Directorio transactivo: %s roto (%s)", m.id, reason)
        return broken

    def _load_learned(self) -> None:
        """Pick up learned topics and Javi's own notes from the member notes (he can edit them)."""
        base = self.vault_service.vault_path / MEMBERS_DIR
        sig = tuple(sorted((p.name, p.stat().st_mtime_ns) for p in base.glob("*.md"))) if base.is_dir() else ()
        if sig == self._notes_sig:
            return
        for m in self.members:
            path = self.vault_service.vault_path / m.note_path
            if not path.is_file():
                continue
            meta, body = _parse_frontmatter(path.read_text(encoding="utf-8", errors="replace"))
            m.temas = [str(t) for t in (meta.get("temas") or []) if str(t).strip()][:20]
            m.notas_de_javi = _section(body, "Notas de Javi")
        self._notes_sig = sig

    def member(self, member_id: str) -> Member | None:
        return next((m for m in self.members if m.id == member_id), None)

    def rutas(self, tema: str) -> list[tuple[Member, float]]:
        self._load_learned()
        return self.policy.rutas(tema, self.members)

    def owner_for_path(self, rel_path: str) -> Member | None:
        """Member that owns a vault note: longest folder prefix; any other personal note → «Tus notas»."""
        rel = (rel_path or "").replace("\\", "/")
        best: tuple[int, Member] | None = None
        for m in self.members:
            for prefix in m.spec.carpetas:
                if rel == prefix or rel.startswith(prefix.rstrip("/") + "/") or rel.startswith(prefix + ".md"):
                    if best is None or len(prefix) > best[0]:
                        best = (len(prefix), m)
        if best is not None:
            return best[1]
        if rel.endswith(".md") and not is_agent_zone(rel) and not rel.startswith("_templates/"):
            return self.member("notas")
        return None

    def owner_for_text(self, text: str) -> tuple[str, str]:
        """(name, note path) of the member that knows most about `text` (used to file pistas)."""
        for m, _score in self.rutas(text):
            if m.id not in {"pistas", "reglas", "diario"}:
                return m.nombre, m.note_path
        return "", ""

    # ------------------------------------------------------------------ registro (metadata only)

    def _log(
        self,
        accion: str,
        *,
        consulta: str = "",
        rutas: list[str] | None = None,
        respondieron: list[str] | None = None,
        fuentes: list[str] | None = None,
        resultados: int = 0,
        chars: int = 0,
        started: float | None = None,
        escritura_ok: bool | None = None,
        destino: str = "",
    ) -> None:
        latency = int((time.perf_counter() - started) * 1000) if started is not None else 0
        try:
            with self.db.transaction() as conn:
                conn.execute(
                    """
                    INSERT INTO memoria_registro
                        (created_at, modo, accion, consulta_chars, rutas_json, respondieron_json, fuentes_json,
                         resultados, chars_devueltos, latencia_ms, escritura_ok, destino)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        _now_iso(), self.mode, accion, len(consulta or ""),
                        json.dumps(rutas or []), json.dumps(respondieron or []), json.dumps(fuentes or []),
                        int(resultados), int(chars), latency,
                        None if escritura_ok is None else int(bool(escritura_ok)), destino,
                    ),
                )
        except Exception:  # noqa: BLE001 - logging must never break a turn
            logger.debug("No se pudo registrar la consulta de memoria", exc_info=True)

    def usage_stats(self, days: int = 30) -> dict[str, dict[str, int]]:
        since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
        with self.db.transaction() as conn:
            rows = conn.execute(
                "SELECT accion, rutas_json, respondieron_json, escritura_ok, destino FROM memoria_registro WHERE created_at >= ?",
                (since,),
            ).fetchall()
        stats: dict[str, dict[str, int]] = {}
        for r in rows:
            for mid in json.loads(r["rutas_json"] or "[]"):
                stats.setdefault(mid, {"consultado": 0, "respondio": 0, "guardados": 0})["consultado"] += 1
            for mid in json.loads(r["respondieron_json"] or "[]"):
                stats.setdefault(mid, {"consultado": 0, "respondio": 0, "guardados": 0})["respondio"] += 1
            if r["accion"] == "guardar" and r["escritura_ok"] and r["destino"]:
                stats.setdefault(r["destino"], {"consultado": 0, "respondio": 0, "guardados": 0})["guardados"] += 1
        return stats

    # ------------------------------------------------------------------ recordar

    def recordar(
        self, consulta: str, max_resultados: int = 6, incluir_historico: bool = False, a_fecha: str = ""
    ) -> dict[str, Any]:
        """Ask the members that know: search the vault stores, point to the external ones.

        ``incluir_historico`` also returns pistas and rules that are no longer valid (marked ``vigente: false``);
        ``a_fecha`` (AAAA-MM-DD) returns what was valid that day.
        """
        started = time.perf_counter()
        q = (consulta or "").strip()
        if not q:
            return {"status": "error", "message": "Dime qué quieres recordar."}
        ranked = self.rutas(q)
        routed_ids = [m.id for m, _ in ranked]
        respuestas: list[dict[str, Any]] = []

        # 1) Javi's notes (personal memory, the truth): keyword search + semantic candidates.
        seen: set[str] = set()
        try:
            for hit in (self.vault_service.search_notes(q).get("matches") or [])[:8]:
                path = str(hit.get("path") or "")
                if not path or is_agent_zone(path) or path in seen:
                    continue
                seen.add(path)
                owner = self.owner_for_path(path)
                respuestas.append({
                    "tipo": _KIND_PERSONAL, "miembro": owner.id if owner else "notas", "fuente": path,
                    "texto": str(hit.get("summary") or hit.get("snippet") or "")[:300], "confirmado": True,
                    "score": float(hit.get("score") or 0),
                })
        except Exception:  # noqa: BLE001
            logger.debug("Búsqueda en notas personales fallida", exc_info=True)
        try:
            sem = self.vault_service.find_semantic_candidates(query=q, top_k=4)
            threshold = float(sem.get("threshold") or 1.0)
            for cand in sem.get("candidates") or []:
                path = str(cand.get("path") or "")
                if not path or path in seen or is_agent_zone(path) or float(cand.get("similarity") or 0) < threshold:
                    continue
                seen.add(path)
                owner = self.owner_for_path(path)
                respuestas.append({
                    "tipo": _KIND_PERSONAL, "miembro": owner.id if owner else "notas", "fuente": path,
                    "texto": str(cand.get("summary") or cand.get("excerpt") or "")[:300], "confirmado": True,
                    "score": float(cand.get("similarity") or 0),
                })
        except Exception:  # noqa: BLE001
            logger.debug("Candidatas semánticas fallidas", exc_info=True)

        # 2) Agentic memory: rules and pistas above the relevance threshold.
        try:
            found = (
                self.memory_store.search_memories(
                    q, top_k=6, include_superseded=bool(incluir_historico), as_of=str(a_fecha or "")
                ).get("matches")
                or []
            )
            q_vec = self.memory_store._compute_embedding(q)
            min_score = 0.36 if len(q_vec) == len(local_semantic_vector("")) else 0.70
            for item in found:
                if float(item.get("score") or 0) < min_score:
                    continue
                if item.get("memory_type") == "preference":
                    answer = {
                        "tipo": _KIND_REGLA, "miembro": "reglas", "fuente": f"{REGLAS_DIR}/{item.get('key')}",
                        "texto": str(item.get("text") or ""), "confirmado": True, "score": float(item["score"]),
                    }
                else:
                    answer = {
                        "tipo": _KIND_PISTA, "miembro": "pistas", "fuente": str(item.get("obsidian_path") or PISTAS_DIR),
                        "texto": str(item.get("text") or ""), "confirmado": False, "score": float(item["score"]),
                    }
                if item.get("vigente") is False:
                    answer["vigente"] = False
                    answer["hasta"] = str(item.get("valid_until") or "")[:10]
                    if item.get("superseded_reason"):
                        answer["motivo"] = str(item["superseded_reason"])
                respuestas.append(answer)
        except Exception:  # noqa: BLE001
            logger.debug("Búsqueda en memoria agéntica fallida", exc_info=True)

        # 3) Ian's diary, only when the question is about the past.
        if "diario" in routed_ids:
            try:
                days = self.memory_store.recall_recent_days(days=14, query=q)
                for d in (days.get("days") or [])[:3]:
                    respuestas.append({
                        "tipo": _KIND_DIARIO, "miembro": "diario", "fuente": d.get("path"),
                        "texto": f"{d.get('date')}: {d.get('summary') or ''}"[:300], "confirmado": True, "score": 0.5,
                    })
            except Exception:  # noqa: BLE001
                logger.debug("Diario no disponible", exc_info=True)

        respuestas.sort(key=lambda r: (r["tipo"] == _KIND_PERSONAL, r["score"]), reverse=True)
        respuestas = respuestas[: max(1, min(int(max_resultados or 6), 12))]

        # 4) External members: where to look (fall through to the next one if a pointer is broken).
        preguntar = []
        for m, score in ranked:
            if m.vault_member or not m.spec.fuentes or m.estado != "ok":
                continue
            preguntar.append({
                "miembro": m.id, "quien": m.spec.quien, "sabe_de": m.spec.sabe_de,
                "fuentes": list(m.spec.fuentes), "como": m.spec.como_preguntar, "score": score,
            })
            if len(preguntar) >= 2:
                break

        payload = {
            "status": "ok",
            "consulta": q,
            "respuestas": [{k: v for k, v in r.items() if k != "score"} for r in respuestas],
            "preguntar_a": preguntar,
            "nota": (
                "Las respuestas `personal` son notas de Javi (fiables). Las `pista` son deducciones de los agentes: "
                "no las afirmes como hechos. Si la respuesta está en `preguntar_a`, consulta a ese miembro antes "
                "de responder; si nadie lo sabe, dilo."
            ),
        }
        self._log(
            "recordar",
            consulta=q,
            rutas=routed_ids,
            respondieron=sorted({r["miembro"] for r in respuestas}),
            fuentes=sorted({r["tipo"] for r in respuestas} | ({"externo"} if preguntar else set())),
            resultados=len(respuestas),
            chars=len(json.dumps(payload, ensure_ascii=False)),
            started=started,
        )
        return payload

    def quien_sabe(self, tema: str = "") -> dict[str, Any]:
        """Directory entries: everyone, or the members that know about `tema`."""
        self._load_learned()
        chosen = [m for m, _ in self.rutas(tema)] if tema.strip() else list(self.members)
        stats = self.usage_stats()
        return {
            "status": "ok",
            "tema": tema,
            "miembros": [self._entry(m, stats.get(m.id)) for m in chosen],
        }

    def _entry(self, m: Member, stats: dict[str, int] | None = None) -> dict[str, Any]:
        return {
            "miembro": m.id,
            "nombre": m.nombre,
            "quien": m.spec.quien,
            "sabe_de": m.spec.sabe_de,
            "carpetas": list(m.spec.carpetas),
            "fuentes": list(m.spec.fuentes),
            "como_preguntar": m.spec.como_preguntar,
            "estado": m.estado,
            "motivo": m.motivo,
            "comprobado": m.comprobado,
            "temas": m.temas,
            "uso_30_dias": stats or {"consultado": 0, "respondio": 0, "guardados": 0},
            "nota": m.note_path,
        }

    def profile_facts(self, limit: int = 15) -> list[str]:
        """Items of the «Sobre mí» list in Javi's ``Yo.md``: few identity facts he confirmed himself."""
        path = self.vault_service.vault_path / PERSONAL_PROFILE_PATH
        try:
            _meta, body = _parse_frontmatter(path.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            return []
        items = []
        for line in _section(body, PROFILE_SECTION).splitlines():
            m = re.match(r"^\s*[-*]\s+(?:\[[ xX]\]\s+)?(.+?)\s*$", line)
            if m:
                items.append(re.sub(r"\s*\(\d{2}/\d{2}/\d{4}\)$", "", m.group(1)))
        return items[-limit:]

    def prompt_hint(self, query_text: str, limit: int = 2) -> str:
        """One line per member that knows about the question («dónde mirar»), for Ian's prompt."""
        lines = []
        for m, _score in self.rutas(query_text):
            if m.vault_member or m.estado != "ok":
                continue
            lines.append(f"- {m.nombre}: {', '.join(m.spec.fuentes)} → {m.spec.como_preguntar}")
            if len(lines) >= limit:
                break
        if not lines:
            return ""
        return "\nQUIÉN SABE QUÉ (mira ahí antes de responder; no lo inventes):\n" + "\n".join(lines)

    # ------------------------------------------------------------------ guardar

    def guardar(
        self,
        contenido: str,
        tipo: str,
        tema: str = "",
        nota: str = "",
        categoria: str = "",
        clave: str = "",
        ambito: str = "",
        evidencia: str = "",
    ) -> dict[str, Any]:
        """Save with a fixed destination policy.

        * ``personal`` (Javi asked to remember it): identity facts → ``02_Areas/Yo.md``; anything else →
          the note of its topic (``nota`` if given, else an existing note of that topic, else a new one
          in the folder of the member that owns the topic).
        * ``pista`` (an agent deduced it) → ``_ian/Pistas/``.
        * ``regla`` (how the agents must work) → ``_ian/Reglas/``.
        """
        started = time.perf_counter()
        text = (contenido or "").strip()
        kind = (tipo or "").strip().lower()
        if not text:
            return {"status": "error", "message": "No hay nada que guardar."}
        if kind == _KIND_PISTA:
            key = clave.strip() or _auto_key(text)
            res = self.memory_store.save_fact_memory(
                category=categoria or "contexto", fact_key=key, summary=text, evidence=evidencia or tema
            )
            ok = res.get("status") in {"saved", "reinforced"}
            self._log("guardar", consulta=text, escritura_ok=ok, destino="pistas", started=started)
            return res
        if kind == _KIND_REGLA:
            key = clave.strip() or _auto_key(text)
            res = self.memory_store.save_preference(scope=ambito or "global", pref_key=key, rule_text=text, reason=evidencia)
            ok = res.get("status") in {"saved", "reinforced"}
            self._log("guardar", consulta=text, escritura_ok=ok, destino="reglas", started=started)
            return res
        if kind != _KIND_PERSONAL:
            return {"status": "error", "message": "tipo debe ser 'personal', 'pista' o 'regla'."}

        folder, title, section, owner = self._personal_destination(text, tema=tema, nota=nota, categoria=categoria)
        item = f"{text} ({date.today().strftime('%d/%m/%Y')})"
        with requested_writer("ian"):
            res = self.vault_service.upsert_note(
                folder=folder,
                title=title,
                content=item,
                tags=["yo"] if title == Path(PERSONAL_PROFILE_PATH).stem else [],
                mode="append_to_list",
                list_section=section,
            )
        ok = str(res.get("status") or "error") not in {"error", "not_found", "rejected", "confirmation_required"}
        self._log("guardar", consulta=text, escritura_ok=ok, destino=owner, started=started)
        return {
            **res,
            "memoria": "personal",
            "nota": f"Guardado en tus notas ({folder}/{title}.md), no como pista.",
        }

    def _personal_destination(self, text: str, *, tema: str, nota: str, categoria: str) -> tuple[str, str, str, str]:
        profile_folder, profile_title = PERSONAL_PROFILE_PATH.rsplit("/", 1)
        profile_title = profile_title[:-3]
        nota = (nota or "").strip().removesuffix(".md").rsplit("/", 1)[-1].strip("[] ")
        if _fold(nota) in {_fold(profile_title), "perfil", "sobre mi", "javi"}:
            nota = ""
            categoria = "perfil"
        if (categoria or "").strip().lower() in {"perfil", "identidad"} and not nota:
            return profile_folder, profile_title, PROFILE_SECTION, "notas"
        if nota:
            found = self._existing_note_named(nota)
            if found:
                parent, stem = found.rsplit("/", 1) if "/" in found else ("", found)
                return parent, stem[:-3], TOPIC_SECTION, (self.owner_for_path(found) or self.member("notas")).id
        topic = (tema or "").strip() or text
        ranked = [m for m, _ in self.rutas(topic) if m.spec.carpetas and m.id not in {"pistas", "reglas", "diario"}]
        owner = ranked[0] if ranked else self.member("notas")
        folder = next(
            (c for c in owner.spec.carpetas if not is_agent_zone(c) and "/" not in c),
            "02_Areas",
        )
        if nota:
            return folder, nota, TOPIC_SECTION, owner.id
        if tema.strip():
            existing = self._existing_topic_note(tema, folder)
            if existing:
                parent, stem = existing.rsplit("/", 1) if "/" in existing else ("", existing)
                return parent, stem[:-3], TOPIC_SECTION, owner.id
            return folder, tema.strip().capitalize(), TOPIC_SECTION, owner.id
        return profile_folder, profile_title, PROFILE_SECTION, "notas"

    def _existing_note_named(self, title: str) -> str:
        """Personal note whose file name is ``title`` (case/accent-insensitive), anywhere outside ``_ian/``."""
        wanted = _fold(title)
        for path in self.vault_service._iter_markdown_files():
            rel = path.relative_to(self.vault_service.vault_path).as_posix()
            if is_agent_zone(rel) or rel.startswith("_templates/"):
                continue
            if _fold(path.stem) == wanted:
                return rel
        return ""

    def _existing_topic_note(self, tema: str, folder: str) -> str:
        stems = _stems(tema)
        if not stems:
            return ""
        base = self.vault_service.vault_path / folder
        if not base.is_dir():
            return ""
        for path in sorted(base.rglob("*.md")):
            if stems & _stems(path.stem):
                return path.relative_to(self.vault_service.vault_path).as_posix()
        return ""

    # ------------------------------------------------------------------ notes of the directory

    def _owned_notes(self) -> dict[str, list[tuple[str, float, list[str]]]]:
        owned: dict[str, list[tuple[str, float, list[str]]]] = {}
        for path in self.vault_service._iter_markdown_files():
            rel = path.relative_to(self.vault_service.vault_path).as_posix()
            if rel.startswith(f"{MEMBERS_DIR}/") or rel.startswith("_templates/"):
                continue
            owner = self.owner_for_path(rel)
            if owner is None:
                continue
            try:
                meta, _ = _parse_frontmatter(path.read_text(encoding="utf-8", errors="replace"))
                mtime = path.stat().st_mtime
            except OSError:
                continue
            tags = [str(t).lower() for t in (meta.get("tags") or []) if str(t).strip()]
            owned.setdefault(owner.id, []).append((rel, mtime, tags))
        return owned

    def rebuild_notes(self) -> dict[str, Any]:
        """Write one note per member and the «Quién sabe qué» index (agent zone only)."""
        self._load_learned()
        owned = self._owned_notes()
        stats = self.usage_stats()
        pistas_by_member: dict[str, list[str]] = {}
        base = self.vault_service.vault_path / PISTAS_DIR
        if base.is_dir():
            for path in base.glob("*.md"):
                meta, _ = _parse_frontmatter(path.read_text(encoding="utf-8", errors="replace"))
                if str(meta.get("estado") or "activa") != "activa":
                    continue
                member_name = str(meta.get("miembro") or "")
                pistas_by_member.setdefault(member_name, []).append(path.relative_to(self.vault_service.vault_path).as_posix())

        written = []
        today = date.today().isoformat()
        with autonomous_writer("memory"):
            self.vault_service._git_backup_before_write("memoria: directorio quién sabe qué")
            for m in self.members:
                notes = sorted(owned.get(m.id, []), key=lambda n: n[1], reverse=True)
                tag_counts: dict[str, int] = {}
                for _rel, _mt, tags in notes:
                    for t in tags:
                        if t not in _GENERIC_TAGS:
                            tag_counts[t] = tag_counts.get(t, 0) + 1
                learned = [t for t, _ in sorted(tag_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:12]]
                m.temas = learned
                written.append(self._write_member_note(m, notes, pistas_by_member.get(m.nombre, []), stats.get(m.id), today))
            self._write_index(today, stats)
            self.vault_service._git_commit_if_dirty("memoria: directorio quién sabe qué", origin=ORIGIN_AGENT, author="memory")
        self._notes_sig = None
        return {"status": "ok", "miembros": len(written), "notas": written}

    def _write_member_note(
        self,
        m: Member,
        notes: list[tuple[str, float, list[str]]],
        pistas: list[str],
        stats: dict[str, int] | None,
        today: str,
    ) -> str:
        target = self.vault_service._resolve_safe_path(m.note_path)
        javi_text = ""
        created = today
        if target.exists():
            old_meta, old_body = _parse_frontmatter(target.read_text(encoding="utf-8", errors="replace"))
            javi_text = _section(old_body, "Notas de Javi")
            created = str(old_meta.get("created") or today)
        st = stats or {"consultado": 0, "respondio": 0, "guardados": 0}
        meta: dict[str, Any] = {
            "title": m.nombre,
            "tipo": "miembro",
            "miembro": m.id,
            "quien": m.spec.quien,
            "estado": m.estado,
            "comprobado": m.comprobado or today,
            "fuentes": list(m.spec.fuentes),
            "carpetas": list(m.spec.carpetas),
            "temas": m.temas,
            "consultas_30d": st["consultado"],
            "respondio_30d": st["respondio"],
            "guardados_30d": st["guardados"],
            "created": created,
            "updated": today,
            "tags": ["quien-sabe-que", "miembro"],
            "summary": m.spec.sabe_de,
        }
        stamp_new_note(meta, origin=ORIGIN_AGENT, author="memory")
        lines = [f"# {m.nombre}", "", m.spec.sabe_de, "", f"**Quién:** {m.spec.quien}  "]
        if m.spec.fuentes:
            lines.append(f"**Dónde lo sabe:** {', '.join(m.spec.fuentes)}  ")
        lines.append(f"**Cómo preguntarle:** {m.spec.como_preguntar}")
        if m.estado != "ok":
            lines += ["", f"> [!warning] Puntero roto: {m.motivo}. Ian no le pregunta hasta que se arregle."]
        lines += ["", "## Notas que guarda", ""]
        if notes:
            lines += [f"- {_wikilink(rel)}" for rel, _mt, _tags in notes[:30]]
            if len(notes) > 30:
                lines.append(f"- … y {len(notes) - 30} más")
        else:
            lines.append("*(Ninguna en el vault: lo que sabe vive fuera.)*" if m.spec.fuentes else "*(Ninguna todavía.)*")
        if pistas:
            lines += ["", "## Pistas de su tema", ""]
            lines += [f"- {_wikilink(p)}" for p in sorted(pistas)[:30]]
        lines += [
            "",
            "## Uso (últimos 30 días)",
            "",
            f"- Ian le preguntó {st['consultado']} veces y respondió {st['respondio']}.",
            f"- Guardados en su sitio: {st['guardados']}.",
            "",
            "## Notas de Javi",
            "",
            javi_text or "*(Escribe aquí si quieres que Ian sepa algo más de este miembro; se conserva al regenerar.)*",
        ]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(_render_markdown(meta, "\n".join(lines)), encoding="utf-8")
        return m.note_path

    def _write_index(self, today: str, stats: dict[str, dict[str, int]]) -> None:
        meta = {
            "title": "Quién sabe qué",
            "tipo": "directorio",
            "updated": today,
            "tags": ["quien-sabe-que", "memoria"],
            "summary": "Directorio de la memoria transactiva de la flota: qué sabe cada miembro y dónde.",
        }
        stamp_new_note(meta, origin=ORIGIN_AGENT, author="memory")
        lines = [
            "# Quién sabe qué",
            "",
            "Directorio de la memoria transactiva. Cada miembro sabe de su tema; Ian le pregunta a él en vez de "
            "guardar copias. Tu memoria personal son tus notas; lo demás es memoria agéntica.",
            "",
            "| Miembro | Sabe de | Dónde | Estado | Consultas 30 d |",
            "| :--- | :--- | :--- | :---: | :---: |",
        ]
        for m in self.members:
            where = ", ".join([*m.spec.fuentes, *m.spec.carpetas][:4]).replace("|", "/")
            st = stats.get(m.id) or {}
            lines.append(
                f"| {_wikilink(m.note_path, m.nombre)} | {m.spec.sabe_de.replace('|', '/')} | {where} | "
                f"{'✅' if m.estado == 'ok' else '⚠️ ' + m.motivo} | {st.get('consultado', 0)} |"
            )
        target = self.vault_service._resolve_safe_path(DIRECTORY_INDEX_PATH)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(_render_markdown(meta, "\n".join(lines)), encoding="utf-8")

    # ------------------------------------------------------------------ nightly upkeep

    def expire_stale_pistas(self, days: int = PISTA_EXPIRY_DAYS) -> dict[str, Any]:
        """Pistas with a single piece of evidence that nobody reinforced in `days` expire."""
        cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
        expired = []
        for f in self.db.list_semantic_memories(status="active", limit=5000):
            if (
                int(f.get("evidence_count") or 1) <= 1
                and str(f.get("updated_at") or "") < cutoff
                and str(f.get("fuente") or "") != "usuario"  # what Javi confirmed does not expire by itself
            ):
                res = self.memory_store.invalidate_memory(str(f["fact_key"]), "caducidad")
                if res.get("status") == "invalidated":
                    expired.append(str(f["fact_key"]))
        return {"expired": expired}

    def nightly(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        try:
            out["sync"] = self.memory_store.sync_from_vault(force=True)
        except Exception:  # noqa: BLE001
            logger.exception("Resincronización nocturna de la memoria fallida")
        try:
            out["caducadas"] = self.expire_stale_pistas()
        except Exception:  # noqa: BLE001
            logger.exception("Caducidad de pistas fallida")
        try:
            out["directorio"] = self.rebuild_notes()
        except Exception:  # noqa: BLE001
            logger.exception("Regenerar el directorio fallido")
        try:
            out["perfil"] = self.memory_store.write_profile()
        except Exception:  # noqa: BLE001
            logger.exception("Perfil derivado fallido")
        return out

    # ------------------------------------------------------------------ tools

    def build_tools(self) -> list[ToolSpec]:
        return [
            ToolSpec(
                name="recordar",
                description=(
                    "Recuerda algo preguntando a quien lo sabe: busca en las notas de Javi (memoria personal, fiable), "
                    "en las reglas y pistas de los agentes (las pistas NO están confirmadas) y en el diario, y dice a qué "
                    "miembro preguntar si está fuera del vault (Calendar, Garmin, gastos…). Úsala para «¿qué sabes de…?», "
                    "«¿te acuerdas de…?» o antes de responder algo personal que no tengas delante."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "consulta": {"type": "string", "description": "Qué quieres recordar, en una frase."},
                        "max_resultados": {"type": "integer", "description": "Máximo de respuestas (por defecto 6)."},
                        "incluir_historico": {
                            "type": "boolean",
                            "description": "También lo que ya no es vigente (para «¿antes dónde vivía?»). Sale marcado `vigente: false`.",
                        },
                        "a_fecha": {
                            "type": "string",
                            "description": "AAAA-MM-DD: lo que era vigente ese día (preguntas históricas).",
                        },
                    },
                    "required": ["consulta"],
                },
                func=self.recordar,
            ),
            ToolSpec(
                name="guardar",
                description=(
                    "Guarda algo en su sitio con una política fija. tipo='personal' cuando Javi te pide recordarlo "
                    "(«recuerda que…», «apunta que…»): va a SUS notas (Yo.md si es identidad: ciudad, trabajo, "
                    "formación; si no, la nota de su tema). tipo='pista' cuando lo deduces tú sin que te lo pida: va a "
                    "la memoria agéntica, sin confirmar. tipo='regla' para cómo deben trabajar los agentes."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "contenido": {"type": "string", "description": "Qué guardar, en una frase clara en español."},
                        "tipo": {"type": "string", "enum": ["personal", "pista", "regla"]},
                        "tema": {"type": "string", "description": "Tema corto (ej: 'zapatillas de correr', 'hyrox')."},
                        "nota": {"type": "string", "description": "Título de la nota de Javi donde guardarlo, si lo sabes."},
                        "categoria": {
                            "type": "string",
                            "description": "Para personal: 'perfil' si es identidad (va a Yo.md). Para pista: perfil, rutina, "
                            "objetivo, salud, gusto o contexto.",
                        },
                        "clave": {"type": "string", "description": "Clave snake_case estable (pistas y reglas)."},
                        "ambito": {"type": "string", "description": "Para reglas: a quién aplica (global, calendar, finance…)."},
                        "evidencia": {"type": "string", "description": "De dónde sale (para pistas y reglas)."},
                    },
                    "required": ["contenido", "tipo"],
                },
                func=self.guardar,
            ),
            ToolSpec(
                name="quien_sabe",
                description="Directorio «quién sabe qué»: qué sabe cada miembro de la flota, dónde y cómo preguntarle.",
                parameters={
                    "type": "object",
                    "properties": {"tema": {"type": "string", "description": "Tema opcional (si no, todos)."}},
                },
                func=self.quien_sabe,
            ),
        ]


def _section(body: str, title: str) -> str:
    m = re.search(rf"^## {re.escape(title)}\s*\n(.*?)(?=^## |\Z)", body or "", flags=re.MULTILINE | re.DOTALL)
    text = m.group(1).strip() if m else ""
    return "" if text.startswith("*(Escribe aquí") else text


def _auto_key(text: str) -> str:
    words = re.findall(r"[a-z0-9]+", _fold(text))
    return "_".join(w for w in words if w not in {_fold(s) for s in _STOP})[:48] or "dato"
