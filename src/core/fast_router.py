"""Fast-Path Router (<200ms) classifying turns into direct_chat, single_agent, or multi_agent."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from typing import Any

from src.core.interfaces import LLMClient

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RouteDecision:
    """Routing outcome produced by FastPathRouter."""

    route_kind: str  # "direct_chat" | "single_agent" | "multi_agent"
    target_agent: str  # "orchestrator" | specialist id
    confidence: float
    reason: str


_GREETING_RE = re.compile(
    r"^\s*(hola+|buenas(\s+(tardes|noches|d[ií]as))?|buenos\s+d[ií]as|hey+|qu[eé]\s+tal|c[oó]mo\s+est[aá]s|"
    r"gracias+|muchas\s+gracias|vale|ok|perfecto|genial|adi[oó]s|hasta\s+luego|qu[eé]\s+puedes\s+hacer|"
    r"qui[eé]n\s+eres|qu[eé]\s+hora\s+es|qu[eé]\s+d[ií]a\s+es\s+hoy)[\s!?.¡¿]*$",
    re.IGNORECASE,
)

# Requests that MUST always go through Orchestrator (fleet controls, subagents, multi-domain connectors)
_FORCE_ORCHESTRATOR_RE = re.compile(
    r"\b(subagente|modelo|modelos|cuota|cuotas|thinking|razonamiento|cambia\s+el\s+modelo|"
    r"programa|progr[aá]mame|programad[ao]s?|programaci[oó]n|schedules?|cada\s+(?:d[ií]a|ma[ñn]ana|noche|semana|lunes|martes|mi[eé]rcoles|jueves|viernes|s[aá]bado|domingo|\d+\s*(?:h|horas?|min))|"
    r"todos\s+los\s+(?:d[ií]as|lunes|martes|mi[eé]rcoles|jueves|viernes|s[aá]bados|domingos)|d[ií]as\s+laborables|"
    r"y\s+adem[aá]s|y\s+luego|y\s+tambi[eé]n|por\s+un\s+lado|combina|cruza)\b",
    re.IGNORECASE,
)

# Seguimientos cortos que dependen del turno anterior ("pregúntale", "hazlo", "¿y mañana?"): sin
# historial no son charla, son continuar una acción. Van al orquestador completo, que ve el contexto.
_FOLLOWUP_RE = re.compile(
    r"^\s*[¿¡]?\s*(?:y\s+\S|preg[uú]nt[aá]le|preg[uú]nta(?:le)?\s+a|hazlo|haz\s?lo|dale|adelante|venga|sigue|contin[uú]a|"
    r"int[eé]ntalo|otra\s+vez|rep[ií]telo|(?:s[ií]|vale|ok|okay|perfecto)[\s,.!]+(?:hazlo|dale|adelante|"
    r"p[aá]sale|preg[uú]ntale|por\s+favor|venga))",
    re.IGNORECASE,
)

# "apunta 12 € del súper con Revolut": logging an expense, not a note for the librarian.
_MONEY_RE = re.compile(r"(?:\d+(?:[.,]\d{1,2})?\s*(?:€|eur(?:os?)?\b|pavos\b))|(?:€\s*\d)", re.IGNORECASE)
_EXPENSE_ENTRY_RE = re.compile(
    r"\b(ap[uú]nta(?:me|lo)?|anota(?:me|lo)?|a[ñn]ade|registra|mete|he\s+gastado|gast[eé]|pagu[eé])\b", re.IGNORECASE
)
_NOTES_WORDS_RE = re.compile(r"\b(nota|notas|obsidian|vault|recordatorio|recu[eé]rdame)\b", re.IGNORECASE)

_DOMAIN_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "graphics",
        re.compile(
            r"\b(gr[aá]fic[ao]s?|diagrama|chart|plot|visualiza(?:ci[oó]n)?|tabla\s+visual|natalia|sankey|correlaci[oó]n(?:es)?|correlaciona\w*|pca|"
            r"componentes\s+principales|regresi[oó]n|clustering|cl[uú]ster(?:es)?|segmenta\w*|outliers?|dataset|csv|excel|"
            r"estad[ií]stic[ao]s?|analiza(?:r)?\s+(?:los\s+|estos\s+|mis\s+)?datos|an[aá]lisis\s+de\s+datos|patr(?:[oó]n|ones)|tendencias?)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "librarian",
        re.compile(
            r"\b(nota|notas|obsidian|vault|b[oó]veda|recordatorio|recordatorios|recu[eé]rdame|apunte|apunta|inbox|aitor|jardiner[ií]a)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "calendar",
        re.compile(
            r"\b(calendario|evento|eventos|reuni[oó]n|reuniones|agenda|cita|citas|disponibilidad|hueco|huecos|"
            r"gmail|correo|correos|email|emails|claudia|tiempo|clima|lluvia|pron[oó]stico|rutas?|tráfico|trafico|llegar\s+a|"
            r"mapas?|andando|caminando|a\s+pie|en\s+coche|en\s+bici(?:cleta)?|c[oó]mo\s+(?:llego|voy|ir)|"
            r"cu[aá]nto\s+(?:se\s+)?tard[ao]|d[oó]nde\s+(?:est[aá]|estoy|queda)|cerca\s+de|ubicaci[oó]n|localizaci[oó]n)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "finance",
        re.compile(
            r"\b(gasto|gastos|gastad[oa]s?|gast[eé]|gastar|finanza|finanzas|dinero|presupuesto|ahorro|inversi[oó]n|ingreso|ingresos|sheet|sheets|euro|euros|jaime|factura|facturas|"
            r"suscripci[oó]n|suscripciones|cargos?|cobros?|recibos?|transacci[oó]n|transacciones)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "trainer",
        re.compile(
            r"\b(garmin|strava|entreno|entrenos|entrenamiento|entrenar|gimnasio|gym|rutina|pr\b|marcas|"
            r"sue[ñn]o|hrv|body\s+battery|pasos|correr|hyrox|mat[ií]as|sentadillas?|press\s+(?:banca|militar)|"
            r"peso\s+muerto|dominadas|zancadas|repeticiones)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "music",
        re.compile(
            r"\b(spotify|canci[oó]n|canciones|m[uú]sica|playlist|playlists|artista|álbum|album|suena|sonando|sof[ií]a)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "engineer",
        re.compile(
            r"\b(c[oó]digo|repo|repositorio|arquitectura|github|git|branch|rama|commit|pytest|docker|dockerfile|valencia|bug|diff)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "teacher",
        re.compile(
            r"\b(franc[eé]s|french|fran[cç]ais|flashcards?|tarjetas|vocabulario|conjuga(?:r|ci[oó]n|ciones)?|idiomas?|"
            r"en\s+(?:japon[eé]s|chino|mandar[ií]n)|c[oó]mo\s+se\s+dice|profe(?:sora?)?|mr\.?\s*che|repaso|repasar|pronuncia(?:r|ci[oó]n)?|traduce|traducir|gram[aá]tica|aprender)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "browser",
        re.compile(
            r"\b(vuelos?|billetes?\s+de\s+avi[oó]n|aerol[ií]nea|hotel(?:es)?|alojamiento|airbnb|booking|skyscanner|"
            r"amazon|comprar|c[oó]mprame|compra(?:me)?\s+(?:un|una|el|la)|tienda\s+online|carrito|el[ií]as|navega(?:r|dor)?|"
            r"visita\s+(?:la|esta|esa)\s+(?:web|p[aá]gina))\b",
            re.IGNORECASE,
        ),
    ),
    (
        "memory",
        re.compile(
            r"\b(recuerda\s+que|olvida\s+que|preferencia|preferencias|qu[eé]\s+sabes\s+de\s+m[ií]|maia|memoriza)\b",
            re.IGNORECASE,
        ),
    ),
)

_CLASSIFIER_SYSTEM = (
    "Clasifica el turno del usuario en UNA sola línea JSON: "
    '{"route":"direct_chat|single_agent|multi_agent","agent":"orchestrator|librarian|calendar|finance|graphics|engineer|memory|music|trainer|teacher|browser"}.\n'
    "- direct_chat: saludo, charla general, pregunta simple respondible con contexto en vivo sin herramientas.\n"
    "- single_agent: petición clara de UN solo especialista (librarian, calendar, finance, graphics=análisis de datos/estadística/gráficas, engineer, memory, music, trainer, teacher=idiomas/francés/inglés/italiano/alemán/japonés/chino/pronunciación/flashcards, browser=navegar webs/vuelos/hoteles/compras).\n"
    "- multi_agent: combina >=2 dominios (ej. finanzas+gráfica, entreno+música, agenda+notas) o control de flota/modelos."
)


# Leading @mention → force a single specialist. Keys are accent-free, lower-case.
MENTION_ALIASES: dict[str, str] = {
    "claudia": "calendar",
    "calendar": "calendar",
    "aitor": "librarian",
    "librarian": "librarian",
    "jaime": "finance",
    "finance": "finance",
    "valencia": "engineer",
    "engineer": "engineer",
    "natalia": "graphics",
    "graphics": "graphics",
    "maia": "memory",
    "memory": "memory",
    "sofia": "music",
    "music": "music",
    "matias": "trainer",
    "trainer": "trainer",
    "mrche": "teacher",
    "che": "teacher",
    "teacher": "teacher",
    "elias": "browser",
    "browser": "browser",
    "ian": "orchestrator",
    "orchestrator": "orchestrator",
}

_MENTION_RE = re.compile(r"^\s*@((?:mr\.?\s*)?[^\W\d_][\w.]*)[\s,:]*", re.UNICODE | re.IGNORECASE)


def _fold(text: str) -> str:
    import unicodedata

    norm = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in norm if not unicodedata.combining(ch)).lower()


def parse_leading_mention(text: str) -> tuple[str, str] | None:
    """Return (agent_id, remaining_text) when the message starts with a known @mention."""
    m = _MENTION_RE.match(text or "")
    if not m:
        return None
    key = re.sub(r"[^a-z]", "", _fold(m.group(1)))
    agent = MENTION_ALIASES.get(key)
    if agent is None:
        return None
    return agent, (text or "")[m.end():].strip()


class FastPathRouter:
    """Routes user turns into direct_chat, single_agent, or multi_agent with <200ms overhead."""

    def __init__(self, *, available_specialists: set[str] | None = None) -> None:
        self.available_specialists = available_specialists or {
            "librarian",
            "calendar",
            "finance",
            "memory",
            "engineer",
            "graphics",
            "music",
            "trainer",
            "teacher",
            "browser",
        }

    def classify_deterministic(self, text: str) -> RouteDecision | None:
        clean = (text or "").strip()
        if not clean:
            return RouteDecision("direct_chat", "orchestrator", 1.0, "empty")

        mention = parse_leading_mention(clean)
        if mention is not None:
            agent, _rest = mention
            if agent in self.available_specialists:
                return RouteDecision("single_agent", agent, 1.0, f"mention:{agent}")
            if agent == "orchestrator":
                # "@Ian …" = route normally, without the mention.
                clean = _rest
                if not clean:
                    return RouteDecision("direct_chat", "orchestrator", 1.0, "mention:orchestrator")

        if _GREETING_RE.match(clean):
            return RouteDecision("direct_chat", "orchestrator", 0.98, "greeting_or_smalltalk")

        if _FOLLOWUP_RE.match(clean):
            return RouteDecision("multi_agent", "orchestrator", 0.9, "followup_needs_context")

        if _FORCE_ORCHESTRATOR_RE.search(clean):
            return RouteDecision("multi_agent", "orchestrator", 0.95, "orchestrator_control_or_multi_connector")

        if (
            "finance" in self.available_specialists
            and _MONEY_RE.search(clean)
            and _EXPENSE_ENTRY_RE.search(clean)
            and not _NOTES_WORDS_RE.search(clean)
        ):
            return RouteDecision("single_agent", "finance", 0.93, "expense_entry")

        matched: list[str] = []
        for domain, pattern in _DOMAIN_PATTERNS:
            if domain in self.available_specialists and pattern.search(clean):
                matched.append(domain)

        # Charts about finances/calendar/workouts require data fetch + Natalia
        if "graphics" in matched and any(d in matched for d in ("finance", "calendar", "trainer")):
            return RouteDecision("multi_agent", "orchestrator", 0.95, "data_plus_graphics")

        if len(matched) == 1:
            return RouteDecision("single_agent", matched[0], 0.92, f"single_domain:{matched[0]}")

        if len(matched) >= 2:
            return RouteDecision("multi_agent", "orchestrator", 0.92, f"multi_domain:{','.join(matched)}")

        # Very short conversational questions with no domain keywords -> direct_chat
        word_count = len(clean.split())
        if word_count <= 7 and not any(ch in clean for ch in ("http://", "https://", "/")):
            return RouteDecision("direct_chat", "orchestrator", 0.80, "short_conversational")

        return None

    def classify(
        self,
        text: str,
        *,
        llm_client: LLMClient | None = None,
        use_mock_llm: bool = True,
        model_hint: str = "gemini-flash-lite-latest",
    ) -> RouteDecision:
        det = self.classify_deterministic(text)
        if det is not None:
            return det

        if use_mock_llm or llm_client is None:
            return RouteDecision("multi_agent", "orchestrator", 0.70, "mock_fallback")

        chooser = getattr(llm_client, "choose_best_model", None)
        fast_model = chooser("auto") if callable(chooser) else model_hint
        try:
            turn = llm_client.generate(
                model=fast_model,
                system_instruction=_CLASSIFIER_SYSTEM,
                messages=[llm_client.make_user_message(text[:400])],
                tools=None,
                max_output_tokens=64,
                thinking_budget=0,
            )
            raw = (turn.text or "").strip()
            start_i = raw.find("{")
            end_i = raw.rfind("}")
            if start_i != -1 and end_i > start_i:
                parsed = json.loads(raw[start_i : end_i + 1])
                route = str(parsed.get("route") or "multi_agent").strip()
                agent = str(parsed.get("agent") or "orchestrator").strip()
                if route == "direct_chat":
                    return RouteDecision("direct_chat", "orchestrator", 0.85, "llm_fast_classifier")
                if route == "single_agent" and agent in self.available_specialists:
                    return RouteDecision("single_agent", agent, 0.85, f"llm_fast_classifier:{agent}")
        except Exception as exc:
            logger.debug("FastPathRouter LLM classifier fallback a multi_agent: %s", exc)

        return RouteDecision("multi_agent", "orchestrator", 0.60, "ambiguous_fallback")
