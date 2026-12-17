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
    r"^\s*[¿¡]?\s*(?:y\s+\S|uy\b|eran\b|me\s+equivoqu\w*|corrige\w*|no,\s|preg[uú]nt[aá]le|preg[uú]nta(?:le)?\s+a|hazlo|haz\s?lo|dale|adelante|venga|sigue|contin[uú]a|"
    r"int[eé]ntalo|otra\s+vez|rep[ií]telo|(?:s[ií]|vale|ok|okay|perfecto)[\s,.!]+(?:hazlo|dale|adelante|"
    r"p[aá]sale|preg[uú]ntale|por\s+favor|venga))",
    re.IGNORECASE,
)

# "apunta 12 € del súper con Revolut": logging an expense, not a note for the librarian.
_MONEY_RE = re.compile(r"(?:\d+(?:[.,]\d{1,2})?\s*(?:€|eur(?:os?)?\b|pavos\b))|(?:€\s*\d)", re.IGNORECASE)
_EXPENSE_ENTRY_RE = re.compile(
    r"\b(ap[uú]nta(?:me|lo)?|anota(?:me|lo)?|a[ñn]ade|registra|mete|he\s+gastado|gast[eé]|pagu[eé])\b", re.IGNORECASE
)
# Frases cortas que piden actuar o datos personales: nunca van a la respuesta directa (sin herramientas),
# que contestaría con el extracto del contexto en vivo o afirmaría haber hecho algo sin hacerlo.
_SHORT_NEEDS_TOOLS_RE = re.compile(  # se aplica al texto sin tildes (_fold)
    r"\b(anad\w*|apunta\w*|anota\w*|pon(?:me|lo|la|le|los|las)?|quita\w*|borra\w*|elimina\w*|"
    r"cancela\w*|mueve\w*|cambia\w*|crea(?:me|r|lo|la)?|guarda\w*|bloquea\w*|reserva\w*|recuerda\w*|envia\w*|"
    r"manda\w*|lee(?:me|lo|la)?|busca\w*|mira(?:me)?|dime|que\s+tengo|tengo\s+(?:algo|hueco|plan|planes)|"
    r"hoy|manana|pasado|esta\s+(?:semana|tarde|noche)|este\s+(?:finde|fin\s+de\s+semana|mes)|lista|"
    r"cuant[oa]s?|el\s+(?:primero|ultimo|segundo)|la\s+(?:primera|ultima|segunda)|"
    # Peticiones de datos o de abrir/leer algo personal («Abre el acta», «Muéstrame el contenido actual»,
    # «Dame los dos importes comparables»): contestarlas sin herramientas es inventar.
    r"abre|abrir|revisa\w*|muestra\w*|ensena\w*|resume\w*|resumen|compara\w*|calcula\w*|verifica\w*|"
    r"comprueba\w*|separa\w*|ordena\w*|encuentra\w*|localiza\w*|enlaza\w*|organiza\w*|haz(?:me)?|dame|"
    r"deme|que\s+(?:decision|dia|hora)|cuales?)\b",
    re.IGNORECASE,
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
            r"mapas?|andando|caminando|a\s+pie|en\s+coche|en\s+bici(?:cleta)?|c[oó]mo\s+(?:llego|voy|ir)|destino|"
            r"cu[aá]nto\s+(?:se\s+)?tard[ao]|d[oó]nde\s+(?:est[aá]|estoy|queda)|cerca\s+de|ubicaci[oó]n|localizaci[oó]n|"
            # Segundo dominio que se escapaba: «¿llueve el sábado?», «bloquéame el jueves a las 7».
            r"llov\w*|llueve|bloqu[eé]a\w*|a\s+las\s+\d+|lunes|martes|mi[eé]rcoles|jueves|viernes|s[aá]bados?|domingos?)\b",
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
            r"peso\s+muerto|dominadas|zancadas|repeticiones|carreras?|kil[oó]metros|km|ritmo|running|"
            r"actividades|tiradas?|dorm\w*|entrenad\w*|corrid\w*)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "music",
        re.compile(
            r"\b(spotify|canci[oó]n|canciones|m[uú]sica|playlist|playlists|artista|álbum|album|suena|sonando|sof[ií]a|"
            r"escuchar|temas|(?:busca|pon)\w*\s+algo\s+de)\b",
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
            r"\b(recuerda\s+que|olvida\s+que|preferencia|preferencias|qu[eé]\s+sabes\s+de\s+m[ií]|maia|memoriza|"
            r"acu[eé]rdate|gu[aá]rdalo|mi\s+talla|qu[eé]\s+hice)\b",
            re.IGNORECASE,
        ),
    ),
)

# Palabras que por sí solas no prueban que se hable de datos deportivos (pueden ser el título de un evento).
_TRAINER_WEAK_RE = re.compile(r"\b(entrenos?|entrenamientos?|entrenar|gimnasio|gym|rutina|correr)\b", re.IGNORECASE)
_TRAINER_STRONG_RE = _DOMAIN_PATTERNS[4][1]  # mismo patrón: se aplica al texto SIN las palabras débiles
# Verbos que cambian la agenda sin ambigüedad, y pistas de que se habla de eventos («el compartido», «hay dos»).
_CAL_STRICT_EDIT_RE = re.compile(
    r"\b(borra\w*|cancela\w*|elimina\w*|quita\w*|mueve\w*|mover|pospon\w*|reprograma\w*|aplaza\w*|"
    r"bloqu[eé]a\w*|pide\s+aprobaci[oó]n|prepara\s+(?:el\s+)?borr\w*)\b",
    re.IGNORECASE,
)
_CAL_EDIT_RE = re.compile(r"\b(crea\w*|pon(?:me|lo)?|reserva\w*|agenda(?:me)?|a[ñn]ade|programa\w*)\b", re.IGNORECASE)
_CAL_EVENT_HINT_RE = re.compile(
    r"\b(compartid[oa]s?|calendario|hay\s+dos|los\s+dos|ambos|(?:hay|tengo|toca)\s+(?:\w+\s+){0,3}ma[ñn]ana)\b",
    re.IGNORECASE,
)

_BUDGET_WORD_RE = re.compile(r"\bpresupuestos?\b", re.IGNORECASE)
_NOTE_ITEM_VERB_RE = re.compile(r"\b(borra\w*|elimina\w*|mueve\w*|mover|renombra\w*|archiva\w*|duplica\w*)\b", re.IGNORECASE)
_FINANCE_PATTERN = _DOMAIN_PATTERNS[3][1]

_CLASSIFIER_SYSTEM = (
    "Clasifica el turno del usuario en UNA sola línea JSON: "
    '{"route":"direct_chat|single_agent|multi_agent","agent":"orchestrator|librarian|calendar|finance|graphics|engineer|memory|music|trainer|browser"}.\n'
    "- direct_chat: saludo, charla general, pregunta simple respondible con contexto en vivo sin herramientas.\n"
    "- single_agent: petición clara de UN solo dominio: librarian=notas/Obsidian/recordatorios, calendar=agenda/correo/tiempo/mapas, "
    "finance=gastos, memory=preferencias/recuerdos, music=Spotify, trainer=Garmin/entrenos/gimnasio, "
    "graphics=análisis de datos/estadística/gráficas, engineer=código del repositorio, browser=navegar webs/vuelos/hoteles/compras.\n"
    "- multi_agent: combina >=2 dominios (ej. finanzas+gráfica, entreno+música, agenda+notas) o control de flota/modelos."
)


# Leading @mention → force a single specialist. Keys are accent-free, lower-case.
MENTION_ALIASES: dict[str, str] = {
    "valencia": "engineer",
    "engineer": "engineer",
    "natalia": "graphics",
    "graphics": "graphics",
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
            "browser",
        }

    @staticmethod
    def _trainer_is_calendar_event(text: str, matched: list[str]) -> bool:
        """True when only generic sport words made the message look like trainer but it is about the agenda."""
        if _TRAINER_STRONG_RE.search(_TRAINER_WEAK_RE.sub(" ", text)) or not _TRAINER_WEAK_RE.search(text):
            return False  # hay datos deportivos reales (Garmin, Strava, km, sentadillas…)
        if _CAL_STRICT_EDIT_RE.search(text) or _CAL_EVENT_HINT_RE.search(text):
            return True
        return "calendar" in matched and bool(_CAL_EDIT_RE.search(text))

    @staticmethod
    def _finance_word_is_note_title(text: str) -> bool:
        if not _BUDGET_WORD_RE.search(text) or not _NOTE_ITEM_VERB_RE.search(text):
            return False
        # Si queda otra palabra financiera real (gasto, euros, ingresos…), sí es de finanzas.
        return not _FINANCE_PATTERN.search(_BUDGET_WORD_RE.sub(" ", text))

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

        # «Borra Entreno A» / «cancela el entreno de mañana» hablan de un EVENTO del calendario, no de datos
        # de Garmin/Strava: si «entreno» (o gym, rutina, correr) es lo único que apunta a trainer y el mensaje
        # edita o consulta la agenda, el dominio es calendar.
        if "trainer" in matched and self._trainer_is_calendar_event(clean, matched):
            matched = [d for d in matched if d != "trainer"]
            if "calendar" not in matched and "calendar" in self.available_specialists:
                matched.append("calendar")

        # «Borra Presupuesto» / «mueve la nota Presupuesto»: las herramientas de finanzas no borran ni mueven
        # nada, así que si «presupuesto» es lo único financiero y el verbo borra/mueve algo, es una NOTA.
        if "finance" in matched and "librarian" in self.available_specialists and self._finance_word_is_note_title(clean):
            matched = [d for d in matched if d != "finance"]
            if "librarian" not in matched:
                matched.append("librarian")

        # Charts about finances/calendar/workouts require data fetch + Natalia
        if "graphics" in matched and any(d in matched for d in ("finance", "calendar", "trainer")):
            return RouteDecision("multi_agent", "orchestrator", 0.95, f"data_plus_graphics:{','.join(matched)}")

        if len(matched) == 1:
            return RouteDecision("single_agent", matched[0], 0.92, f"single_domain:{matched[0]}")

        if len(matched) >= 2:
            return RouteDecision("multi_agent", "orchestrator", 0.92, f"multi_domain:{','.join(matched)}")

        # Very short conversational questions with no domain keywords -> direct_chat
        word_count = len(clean.split())
        if word_count <= 7 and not any(ch in clean for ch in ("http://", "https://", "/")):
            if _SHORT_NEEDS_TOOLS_RE.search(_fold(clean)):
                return RouteDecision("multi_agent", "orchestrator", 0.85, "short_needs_tools")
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
                if route == "direct_chat" and not _SHORT_NEEDS_TOOLS_RE.search(_fold(text)):
                    return RouteDecision("direct_chat", "orchestrator", 0.85, "llm_fast_classifier")
                if route == "single_agent" and agent in self.available_specialists:
                    return RouteDecision("single_agent", agent, 0.85, f"llm_fast_classifier:{agent}")
        except Exception as exc:
            logger.debug("FastPathRouter LLM classifier fallback a multi_agent: %s", exc)

        return RouteDecision("multi_agent", "orchestrator", 0.60, "ambiguous_fallback")
