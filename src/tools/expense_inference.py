"""Turn a raw payment (Apple Pay, chat) into a sheet row that looks like the ones Javi types.

Pure helpers shared by the finance tool `add_expense` and the Apple Pay autofill
(`src/core/expenses_autofill.py`): robust amount parsing, merchant cleaning, and category /
method inference that only reuses values already present in the expenses sheet.
"""

from __future__ import annotations

import json
import logging
import re
import unicodedata
from collections import Counter
from typing import Any

logger = logging.getLogger(__name__)

FALLBACK_CATEGORY = "Otros"

_STOPWORDS = {
    "the", "and", "del", "los", "las", "con", "para", "por", "una", "uno", "store", "stores",
    "ltd", "limited", "inc", "sl", "sa", "sau", "plc", "com", "www", "ie", "es", "pay", "apple",
    "compra", "pago", "tienda",
}

_KEEP_UPPER = {"BBVA", "KFC", "H&M", "M&S", "IMC", "JD", "BP", "EMT", "ALSA", "HBO", "TK"}

# Card processors that prefix the real merchant ("SQ *CAFE", "SumUp *Bar").
_PROCESSOR_PREFIX_RE = re.compile(r"^\s*(?:sq|sumup|zettle|ztl|iz|paypal|pp|sp|tst|dd|crv)\s*\*\s*", re.IGNORECASE)

# keyword group -> (merchant keywords, candidate category names in preference order)
_KEYWORD_GROUPS: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = (
    (
        ("tesco", "lidl", "aldi", "dunnes", "supervalu", "super valu", "mercadona", "carrefour", "eroski", "dia",
         "alcampo", "hipercor", "consum", "spar", "centra", "londis", "costcutter", "iceland", "marks spencer",
         "m&s food", "supermercado", "supermarket", "mercado", "fruteria", "carniceria", "panaderia", "bakery",
         "grocery", "groceries", "super", "covirán", "coviran", "el corte ingles supermercado"),
        ("Supermercado", "Súper", "Super", "Compra", "Alimentación", "Alimentacion", "Comida", "Groceries", "Hogar"),
    ),
    (
        ("restaurant", "restaurante", "cafe", "café", "coffee", "cafeteria", "bar", "pub", "tapas", "pizza",
         "burger", "mcdonald", "kfc", "subway", "starbucks", "costa coffee", "insomnia", "butlers", "nando",
         "telepizza", "domino", "just eat", "deliveroo", "glovo", "uber eats", "kebab", "sushi", "taberna",
         "cerveceria", "bistro", "grill", "diner", "eatery", "brunch"),
        ("Restaurantes", "Restaurante", "Comer fuera", "Comida fuera", "Comida", "Ocio", "Bares"),
    ),
    (
        ("uber", "bolt", "freenow", "free now", "cabify", "taxi", "luas", "dublin bus", "bus eireann", "irish rail",
         "leap", "renfe", "alsa", "metro", "emt", "ryanair", "aer lingus", "vueling", "iberia", "parking",
         "circle k", "applegreen", "repsol", "cepsa", "galp", "shell", "maxol", "texaco", "bp "),
        ("Transporte", "Gasolina", "Coche", "Viajes"),
    ),
    (
        ("farmacia", "pharmacy", "boots", "chemist", "lloyds", "hickeys", "clinica", "dental", "optica", "doctor"),
        ("Salud", "Farmacia"),
    ),
    (
        ("gym", "gimnasio", "decathlon", "flyefit", "ben dunne", "anytime fitness", "basic fit", "hyrox",
         "crossfit", "sports", "fitness"),
        ("Deporte", "Gimnasio", "Gym"),
    ),
    (
        ("spotify", "netflix", "hbo", "disney", "apple.com", "icloud", "google", "youtube", "prime video",
         "chatgpt", "openai", "patreon"),
        ("Suscripciones", "Suscripción"),
    ),
    (
        ("zara", "penneys", "primark", "h&m", "pull&bear", "bershka", "mango", "uniqlo", "jd sports", "nike",
         "adidas", "massimo dutti", "tk maxx"),
        ("Ropa",),
    ),
    (
        ("cine", "cinema", "omniplex", "odeon", "imc", "yelmo", "ticketmaster", "teatro", "museo", "concierto"),
        ("Ocio",),
    ),
)


def fold(text: Any) -> str:
    """Lower-case, accent-free version of `text` for comparisons."""
    norm = unicodedata.normalize("NFKD", str(text or ""))
    return "".join(ch for ch in norm if not unicodedata.combining(ch)).lower().strip()


def parse_amount_text(raw: Any) -> float | None:
    """Parse "12,50 €", "€12.50", "12.5", "1.234,56", "EUR 3", "1,234.50" → positive float (None if invalid)."""
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        value = abs(float(raw))
        return round(value, 2) if value > 0 else None
    text = str(raw).replace("\xa0", " ").replace(" ", " ").strip()
    if not text:
        return None
    cleaned = re.sub(r"[^\d,.\-]", "", text).strip(".,-") or ""
    cleaned = cleaned.lstrip("-")
    if not cleaned or not re.search(r"\d", cleaned):
        return None
    if "," in cleaned and "." in cleaned:
        # The separator that appears last is the decimal one.
        if cleaned.rfind(",") > cleaned.rfind("."):
            cleaned = cleaned.replace(".", "").replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    elif "," in cleaned:
        cleaned = cleaned.replace(",", "") if re.fullmatch(r"\d{1,3}(,\d{3})+", cleaned) else cleaned.replace(",", ".")
    elif "." in cleaned and re.fullmatch(r"\d{1,3}(\.\d{3})+", cleaned):
        cleaned = cleaned.replace(".", "")  # "1.234" = thousands (currency decimals never have 3 digits)
    if cleaned.count(".") > 1:
        return None
    try:
        value = abs(float(cleaned))
    except ValueError:
        return None
    return round(value, 2) if value > 0 else None


def format_eur(amount: float) -> str:
    """Spanish money format: 1234.5 → "1.234,50 €"."""
    text = f"{float(amount):,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")
    return f"{text} €"


def clean_merchant(raw: Any) -> str:
    """"SQ *CAFE NERO 1234 CORK" → "Cafe Nero Cork": drop processor prefixes, store numbers and noise."""
    text = re.sub(r"\s+", " ", str(raw or "")).strip()
    if not text:
        return ""
    text = _PROCESSOR_PREFIX_RE.sub("", text)
    tokens = [t for t in text.split(" ") if t and not re.search(r"\d{3,}", t) and t not in {"*", "-", "#"}]
    text = " ".join(tokens).strip(" *-#,.") or text.strip()
    letters = [c for c in text if c.isalpha()]
    if letters and all(c.isupper() for c in letters) and len(text) > 3:
        text = " ".join(w if w in _KEEP_UPPER else w.capitalize() for w in text.split(" "))
    return text[:60]


def merchant_tokens(text: Any) -> set[str]:
    words = re.findall(r"[a-z0-9&]+", fold(text))
    return {w for w in words if len(w) >= 3 and w not in _STOPWORDS and not w.isdigit()}


def _keyword_hit(folded: str, keyword: str) -> bool:
    kw = fold(keyword).strip()
    if not kw:
        return False
    if " " in kw or not kw.isalnum():
        return kw in folded
    return re.search(rf"(?<![a-z0-9]){re.escape(kw)}(?![a-z0-9])", folded) is not None


class ExpenseInference:
    """Infers `categoria` and `metodo` from the sheet's own history."""

    def __init__(self, history: list[dict[str, Any]] | None = None, *, llm_client: Any = None, llm_model: str = "") -> None:
        self.history = [r for r in (history or []) if isinstance(r, dict)]
        self.llm_client = llm_client
        self.llm_model = llm_model
        expenses = [r for r in self.history if fold(r.get("tipo") or "gasto") != "ingreso"]
        self._expenses = expenses
        self.categories = self._canonical_values(r.get("categoria") for r in expenses)
        self.methods = self._canonical_values(r.get("metodo") for r in self.history)

    @staticmethod
    def _canonical_values(values: Any) -> list[str]:
        """Distinct non-empty values, most frequent spelling per folded key, ordered by frequency."""
        spellings: dict[str, Counter[str]] = {}
        totals: Counter[str] = Counter()
        for raw in values:
            val = str(raw or "").strip()
            if not val:
                continue
            key = fold(val)
            spellings.setdefault(key, Counter())[val] += 1
            totals[key] += 1
        return [spellings[k].most_common(1)[0][0] for k, _ in totals.most_common()]

    def _existing(self, name: str, pool: list[str]) -> str:
        key = fold(name)
        for val in pool:
            if fold(val) == key:
                return val
        return ""

    def match_category(self, name: str) -> str:
        """Existing category matching `name` (case/accents-insensitive), or ""."""
        return self._existing(name, self.categories)

    # -- category -----------------------------------------------------------
    def category_from_history(self, concepto: str) -> str:
        tokens = merchant_tokens(concepto)
        if not tokens:
            return ""
        counts: Counter[str] = Counter()
        for row in self._expenses:
            cat = str(row.get("categoria") or "").strip()
            if not cat:
                continue
            if tokens & merchant_tokens(row.get("concepto")):
                counts[cat] += 1
        return counts.most_common(1)[0][0] if counts else ""

    def category_from_keywords(self, concepto: str) -> str:
        folded = fold(concepto)
        if not folded:
            return ""
        for keywords, candidates in _KEYWORD_GROUPS:
            if not any(_keyword_hit(folded, kw) for kw in keywords):
                continue
            if not self.categories:
                return candidates[0]
            for cand in candidates:
                hit = self.match_category(cand)
                if hit:
                    return hit
            # Looser match: an existing category containing the candidate ("Supermercado y hogar").
            for cand in candidates:
                for existing in self.categories:
                    if fold(cand) in fold(existing):
                        return existing
        return ""

    def category_from_llm(self, concepto: str) -> str:
        if self.llm_client is None or not self.categories:
            return ""
        try:
            chooser = getattr(self.llm_client, "choose_best_model", None)
            model = chooser("auto") if callable(chooser) else (self.llm_model or "gemini-flash-lite-latest")
            turn = self.llm_client.generate(
                model=model,
                system_instruction=(
                    "Clasificas un gasto personal en UNA de las categorías dadas. "
                    'Responde solo JSON: {"categoria": "<una de la lista>"}.'
                ),
                messages=[
                    self.llm_client.make_user_message(
                        json.dumps({"comercio": concepto, "categorias": self.categories}, ensure_ascii=False)
                    )
                ],
                tools=None,
                max_output_tokens=40,
                thinking_budget=0,
            )
            raw = str(getattr(turn, "text", "") or "")
            start, end = raw.find("{"), raw.rfind("}")
            if start != -1 and end > start:
                return self.match_category(str(json.loads(raw[start : end + 1]).get("categoria") or ""))
            return self.match_category(raw.strip().strip('"'))
        except Exception as exc:  # noqa: BLE001 - inference must never break logging an expense
            logger.debug("Categoría por LLM no disponible: %s", exc)
            return ""

    def infer_category(self, concepto: str) -> str:
        for step in (self.category_from_history, self.category_from_keywords, self.category_from_llm):
            cat = step(concepto)
            if cat:
                return cat
        return self.match_category(FALLBACK_CATEGORY) or FALLBACK_CATEGORY

    # -- method ---------------------------------------------------------------
    def infer_method(self, card: str) -> str:
        """Map a Wallet card / bank name to an existing method ("Revolut Visa" → "Revolut")."""
        raw = re.sub(r"\s+", " ", str(card or "")).strip()
        if not raw:
            return self.most_common_method()
        folded = fold(raw)
        for bank, label in (("revolut", "Revolut"), ("bbva", "BBVA")):
            if bank in folded:
                return self._existing(label, self.methods) or label
        exact = self._existing(raw, self.methods)
        if exact:
            return exact
        for existing in self.methods:
            key = fold(existing)
            if len(key) >= 3 and (key in folded or folded in key):
                return existing
        return raw[:40]

    def most_common_method(self) -> str:
        recent = [str(r.get("metodo") or "").strip() for r in self.history[-60:]]
        counts = Counter(m for m in recent if m)
        return counts.most_common(1)[0][0] if counts else ""

    def propose_row(
        self,
        *,
        concepto: str,
        importe: float,
        fecha: str,
        card: str = "",
        categoria: str = "",
        metodo: str = "",
        tipo: str = "Gasto",
    ) -> dict[str, Any]:
        concepto = clean_merchant(concepto) or "Gasto"
        cat = (self.match_category(categoria) or categoria.strip()) if categoria.strip() else self.infer_category(concepto)
        method = self.infer_method(metodo or card)
        tipo_clean = "Ingreso" if fold(tipo) == "ingreso" else "Gasto"
        return {
            "fecha": fecha,
            "concepto": concepto,
            "categoria": cat,
            "importe": round(float(importe), 2),
            "tipo": tipo_clean,
            "metodo": method,
        }


def describe_row(row: dict[str, Any]) -> str:
    """"14/12/2026 · Tesco · Supermercado · 12,50 € · Revolut" for confirmation cards and replies."""
    fecha = str(row.get("fecha") or "")
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", fecha)
    if m:
        fecha = f"{m.group(3)}/{m.group(2)}/{m.group(1)}"
    parts = [fecha, str(row.get("concepto") or ""), str(row.get("categoria") or ""), format_eur(float(row.get("importe") or 0))]
    metodo = str(row.get("metodo") or "").strip()
    parts.append(metodo or "sin método")
    return " · ".join(parts)
