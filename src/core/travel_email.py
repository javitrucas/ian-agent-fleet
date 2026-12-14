"""Travel bookings from email: candidate detection, LLM JSON extraction, normalization and calendar dedup.

Pure helpers used by `FleetAutonomyEngine.sync_travel_from_email`. Nothing here touches Gmail,
Calendar or SQLite directly, so it is easy to test with fake LLM output.
"""

from __future__ import annotations

import difflib
import json
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, tzinfo
from email.utils import parseaddr
from typing import Any
from zoneinfo import ZoneInfo

# Gmail query for the travel workflow: 14 days, read or unread, booking-ish senders or subjects.
TRAVEL_GMAIL_QUERY = (
    "newer_than:14d -category:promotions -category:social {"
    "from:ryanair from:aerlingus from:iberia from:vueling from:aireuropa from:easyjet from:volotea "
    "from:binter from:transavia from:britishairways from:flytap from:lufthansa from:klm from:airfrance "
    "from:renfe from:iryo from:ouigo from:irishrail from:alsa from:flixbus from:buseireann from:aircoach "
    "from:booking.com from:airbnb from:hotels.com from:expedia from:edreams from:trainline from:omio "
    'subject:reserva subject:booking subject:itinerario subject:itinerary subject:"check-in" '
    'subject:"tarjeta de embarque" subject:"boarding pass" subject:billete subject:e-ticket subject:localizador'
    "}"
)

_TRAVEL_DOMAIN_RE = re.compile(
    r"(ryanair|aerlingus|iberia|vueling|aireuropa|easyjet|volotea|binter|transavia|britishairways|\bba\.com|"
    r"flytap|lufthansa|klm|airfrance|wizzair|norwegian|renfe|iryo|ouigo|irishrail|alsa\.|flixbus|buseireann|"
    r"aircoach|booking\.com|airbnb|hotels\.com|expedia|edreams|trainline|omio|marriott|hilton|nh-hotels|melia|"
    r"accor|ihg)",
    re.IGNORECASE,
)
_BOOKING_SUBJECT_RE = re.compile(
    r"(reserva|booking|confirmaci[oó]n|confirmation|confirmed|itinerari|itinerary|e-?ticket|billete|"
    r"tarjeta de embarque|boarding pass|check-?in|localizador|tu viaje|your trip|vuelo|flight|tren|train|"
    r"reservation|stay|estancia|\b[A-Z0-9]{6}\s*\|)",
    re.IGNORECASE,
)
# Subjects that identify a booking even from an unknown sender (agencies, small hotels).
_STRONG_BOOKING_SUBJECT_RE = re.compile(
    r"(confirmaci[oó]n (de )?(tu |la )?reserva|booking confirm|reserva confirmada|e-?ticket|"
    r"tarjeta de embarque|boarding pass|itinerario de viaje|travel itinerary|confirmaci[oó]n (de )?vuelo|"
    r"flight confirmation)",
    re.IGNORECASE,
)
_MARKETING_ADDR_RE = re.compile(r"(^|[^a-z])(marketing|newsletters?|news|promos?|offers?|ofertas?|deals)([^a-z]|$)")


def _normalize(text: str) -> str:
    stripped = unicodedata.normalize("NFKD", text or "")
    return "".join(ch for ch in stripped if not unicodedata.combining(ch)).lower().strip()


def is_travel_booking_candidate(msg: dict[str, Any]) -> bool:
    """Cheap pre-filter (no tokens): does this email look like a booking/trip email worth reading?"""
    _name, address = parseaddr(str(msg.get("from") or ""))
    address = (address or "").lower()
    if _MARKETING_ADDR_RE.search(address):
        return False  # marketing@marketing.ryanairemail.com: the real confirmation/check-in mails suffice
    subject = str(msg.get("subject") or "")
    if _TRAVEL_DOMAIN_RE.search(address) and _BOOKING_SUBJECT_RE.search(subject):
        return True
    return bool(_STRONG_BOOKING_SUBJECT_RE.search(subject))


# ---------------------------------------------------------------------------
# Time zones of the places Javi usually travels between (naive times from the LLM or the
# rule-based fallback are local to each airport/station).
# ---------------------------------------------------------------------------

_PLACE_TZ: tuple[tuple[tuple[str, ...], str], ...] = (
    (("tenerife", "gran canaria", "las palmas", "lanzarote", "fuerteventura", "canarias", "la palma"), "Atlantic/Canary"),
    (
        (
            "madrid", "barcelona", "malaga", "granada", "sevilla", "valencia", "bilbao", "alicante", "almeria",
            "murcia", "palma", "mallorca", "ibiza", "menorca", "santiago", "vigo", "coruna", "oviedo", "asturias",
            "santander", "zaragoza", "jerez", "cordoba", "valladolid", "pamplona", "san sebastian", "girona",
            "reus", "castellon", "badajoz", "salamanca", "leon", "burgos", "espana", "spain",
        ),
        "Europe/Madrid",
    ),
    (("cork", "dublin", "shannon", "kerry", "knock", "galway", "limerick", "kilkenny", "waterford", "ireland", "irlanda"), "Europe/Dublin"),
    (
        (
            "london", "londres", "manchester", "edinburgh", "edimburgo", "liverpool", "bristol", "birmingham",
            "glasgow", "belfast", "stansted", "gatwick", "heathrow", "luton",
        ),
        "Europe/London",
    ),
    (("lisboa", "lisbon", "porto", "oporto", "faro", "madeira", "funchal", "azores"), "Europe/Lisbon"),
    (("paris", "lyon", "marsella", "marseille", "niza", "nice", "toulouse", "burdeos", "bordeaux"), "Europe/Paris"),
    (("roma", "rome", "milan", "napoles", "naples", "venecia", "venice", "florencia", "florence", "bolonia", "bologna", "pisa"), "Europe/Rome"),
    (("berlin", "munich", "frankfurt", "hamburgo", "hamburg", "dusseldorf", "colonia", "cologne"), "Europe/Berlin"),
    (("amsterdam", "eindhoven", "rotterdam"), "Europe/Amsterdam"),
    (("bruselas", "brussels", "charleroi"), "Europe/Brussels"),
    (("ginebra", "geneva", "zurich", "basilea", "basel"), "Europe/Zurich"),
    (("viena", "vienna"), "Europe/Vienna"),
    (("praga", "prague"), "Europe/Prague"),
    (("budapest",), "Europe/Budapest"),
    (("varsovia", "warsaw", "cracovia", "krakow"), "Europe/Warsaw"),
    (("atenas", "athens"), "Europe/Athens"),
    (("marrakech", "marrakesh", "fez", "tanger"), "Africa/Casablanca"),
    (("nueva york", "new york"), "America/New_York"),
)


def tz_for_place(place: str) -> tzinfo | None:
    low = _normalize(place)
    if not low:
        return None
    for names, tz_name in _PLACE_TZ:
        if any(re.search(rf"\b{re.escape(n)}\b", low) for n in names):
            return ZoneInfo(tz_name)
    return None


def _parse_dt(raw: Any, place: str, fallback_tz: tzinfo) -> datetime | None:
    clean = str(raw or "").strip()
    if not clean:
        return None
    clean = clean.replace("Z", "+00:00").replace(" ", "T", 1)
    try:
        dt = datetime.fromisoformat(clean)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=tz_for_place(place) or fallback_tz)
    return dt


def _parse_date(raw: Any) -> date | None:
    clean = str(raw or "").strip()[:10]
    try:
        return date.fromisoformat(clean)
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# Structured segment
# ---------------------------------------------------------------------------

TRAVEL_TYPES = {"flight", "train", "bus", "hotel"}
_TYPE_LABEL = {"flight": "Vuelo", "train": "Tren", "bus": "Bus", "hotel": "Hotel"}
_TYPE_EMOJI = {"flight": "✈️", "train": "🚆", "bus": "🚌", "hotel": "🏨"}
_TYPE_NOUN = {"flight": "Vuelo", "train": "Tren", "bus": "Autobús", "hotel": "Alojamiento"}


@dataclass
class TravelSegment:
    type: str
    carrier: str = ""
    number: str = ""
    origin: str = ""
    destination: str = ""
    origin_detail: str = ""
    destination_detail: str = ""
    departure: datetime | None = None
    arrival: datetime | None = None
    booking_ref: str = ""
    terminal: str = ""
    seat: str = ""
    checkin_opens: datetime | None = None
    name: str = ""
    address: str = ""
    check_in: date | None = None
    check_out: date | None = None
    check_in_time: str = ""
    check_out_time: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def is_transport(self) -> bool:
        return self.type in {"flight", "train", "bus"}

    @property
    def number_key(self) -> str:
        return re.sub(r"[^A-Z0-9]", "", self.number.upper())

    @property
    def emoji(self) -> str:
        return _TYPE_EMOJI.get(self.type, "🧳")

    @property
    def noun(self) -> str:
        return _TYPE_NOUN.get(self.type, "Viaje")

    def title(self) -> str:
        """Same style Javi writes by hand: «Vuelo: Cork - Málaga (FR7735)»."""
        if self.type == "hotel":
            label = "Airbnb" if "airbnb" in self.carrier.lower() else "Hotel"
            return f"{label}: {self.name or self.destination or 'Alojamiento'}"
        route = " - ".join(p for p in (self.origin, self.destination) if p)
        base = f"{_TYPE_LABEL[self.type]}: {route}" if route else _TYPE_LABEL[self.type]
        if self.number:
            shown = self.number_key if self.type == "flight" else self.number.strip()
            return f"{base} ({shown})"
        return base

    def dedup_key(self) -> str:
        if self.type == "hotel":
            anchor = _slug(self.booking_ref) or _slug(self.name) or "hotel"
            return f"travel:seg:hotel:{anchor}:{self.check_in.isoformat() if self.check_in else 'nodate'}"
        day = self.departure.date().isoformat() if self.departure else "nodate"
        if self.number_key:
            return f"travel:seg:{self.type}:{self.number_key}:{day}"
        route = f"{_slug(self.origin)}-{_slug(self.destination)}"
        return f"travel:seg:{self.type}:{_slug(self.booking_ref) or 'noref'}:{route}:{day}"

    def start_end(self) -> tuple[str, str]:
        """ISO start/end for the calendar (hotels are all-day, check-out day included)."""
        if self.type == "hotel":
            assert self.check_in is not None
            out = self.check_out if self.check_out and self.check_out >= self.check_in else self.check_in
            return self.check_in.isoformat(), (out + timedelta(days=1)).isoformat()
        assert self.departure is not None
        end = self.arrival if self.arrival and self.arrival > self.departure else self.departure + timedelta(hours=2)
        return self.departure.isoformat(), end.isoformat()

    def location(self) -> str:
        if self.type == "hotel":
            return self.address or self.name
        base = self.origin_detail or self.origin
        if self.terminal and self.terminal.lower() not in base.lower():
            base = f"{base} ({self.terminal})" if base else self.terminal
        return base

    def description(self, source_subject: str = "") -> str:
        lines: list[str] = []
        if self.booking_ref:
            lines.append(f"• Reserva: {self.booking_ref}")
        if self.carrier:
            lines.append(f"• Compañía: {self.carrier}")
        if self.type == "hotel":
            if self.check_in:
                ci = f" desde las {self.check_in_time}" if self.check_in_time else ""
                lines.append(f"• Entrada: {self.check_in.strftime('%d/%m/%Y')}{ci}")
            if self.check_out:
                co = f" hasta las {self.check_out_time}" if self.check_out_time else ""
                lines.append(f"• Salida: {self.check_out.strftime('%d/%m/%Y')}{co}")
            if self.address:
                lines.append(f"• Dirección: {self.address}")
        else:
            if self.departure:
                where = self.origin_detail or self.origin
                lines.append(f"• Salida: {self.departure.strftime('%d/%m/%Y %H:%M')} ({where}, hora local)")
            if self.arrival:
                where = self.destination_detail or self.destination
                lines.append(f"• Llegada: {self.arrival.strftime('%d/%m/%Y %H:%M')} ({where}, hora local)")
            if self.terminal:
                lines.append(f"• Terminal: {self.terminal}")
            if self.seat:
                lines.append(f"• Asiento: {self.seat}")
        lines.append("")
        origin = f" desde el correo «{source_subject.strip()}»" if source_subject.strip() else " desde tu correo"
        lines.append(f"Añadido automáticamente por Ian{origin}.")
        return "\n".join(lines)


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", _normalize(text)).strip("-")


# ---------------------------------------------------------------------------
# LLM extraction
# ---------------------------------------------------------------------------

EXTRACTION_SYSTEM = """Extraes reservas de viaje de correos electrónicos. Responde SOLO con JSON válido, sin texto extra.

Formato:
{"is_booking": true|false,
 "segments": [
  {"type": "flight|train|bus|hotel",
   "carrier": "Ryanair", "number": "FR7735",
   "from": "Cork", "to": "Málaga",
   "from_detail": "Aeropuerto de Cork", "to_detail": "Aeropuerto de Málaga-Costa del Sol",
   "departure": "2026-12-15T18:20:00+00:00", "arrival": "2026-12-15T22:35:00+01:00",
   "booking_ref": "C4N9YJ", "terminal": "T1", "seat": "",
   "checkin_opens": "",
   "name": "", "address": "", "check_in": "", "check_out": "", "check_in_time": "", "check_out_time": ""}
 ]}

Reglas:
- is_booking=true solo si el correo confirma un viaje o estancia reservada del usuario (confirmación, cambio de horario, recordatorio de check-in, tarjeta de embarque). Publicidad, ofertas o newsletters: is_booking=false y segments=[].
- Un segmento por trayecto (ida y vuelta = 2 segmentos; escalas = un segmento por vuelo).
- Horas: la hora local de cada aeropuerto/estación, en ISO 8601 CON el desfase UTC correcto de ese lugar en esa fecha (Irlanda/Reino Unido/Canarias +00:00 en invierno, España peninsular +01:00 en invierno, etc.).
- "from"/"to": nombre de la ciudad en español con tildes (Londres, Málaga, Sevilla).
- "number": código del vuelo/tren tal cual (FR7735, IB3166, AVE 03123). Vacío si no aparece.
- "checkin_opens": solo si el correo dice cuándo abre el check-in online (ISO con desfase); si no, "".
- Hoteles/Airbnb: type "hotel", "name", "address", "check_in"/"check_out" como fecha AAAA-MM-DD y horas HH:MM si aparecen.
- Si un dato no aparece, usa "". No inventes."""


def build_extraction_prompt(message: dict[str, Any], *, today: date, user_tz_name: str) -> str:
    body = str(message.get("body") or message.get("snippet") or "")
    if len(body) > 6000:
        body = body[:6000] + "\n...[recortado]"
    return (
        f"Hoy es {today.isoformat()}. Zona horaria del usuario: {user_tz_name}.\n"
        f"De: {message.get('from', '')}\n"
        f"Fecha del correo: {message.get('date', '')}\n"
        f"Asunto: {message.get('subject', '')}\n\n"
        f"{body}"
    )


def _extract_json_object(raw: str) -> dict[str, Any] | None:
    text = (raw or "").strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        parsed = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def parse_extraction(raw: str, *, fallback_tz: tzinfo) -> list[TravelSegment]:
    """Turn the LLM JSON into validated segments (invalid or incomplete ones are dropped)."""
    data = _extract_json_object(raw)
    if not data or not data.get("is_booking"):
        return []
    segments: list[TravelSegment] = []
    for item in data.get("segments") or []:
        if not isinstance(item, dict):
            continue
        seg = segment_from_dict(item, fallback_tz=fallback_tz)
        if seg is not None:
            segments.append(seg)
    return segments


def segment_from_dict(item: dict[str, Any], *, fallback_tz: tzinfo) -> TravelSegment | None:
    def s(key: str) -> str:
        return str(item.get(key) or "").strip()

    seg_type = s("type").lower()
    if seg_type in {"plane", "vuelo", "avion", "avión"}:
        seg_type = "flight"
    if seg_type in {"tren", "rail"}:
        seg_type = "train"
    if seg_type in {"autobus", "autobús", "coach"}:
        seg_type = "bus"
    if seg_type in {"airbnb", "accommodation", "alojamiento", "apartment"}:
        seg_type = "hotel"
    if seg_type not in TRAVEL_TYPES:
        return None

    seg = TravelSegment(
        type=seg_type,
        carrier=s("carrier"),
        number=s("number"),
        origin=s("from"),
        destination=s("to"),
        origin_detail=s("from_detail"),
        destination_detail=s("to_detail"),
        booking_ref=s("booking_ref").upper(),
        terminal=s("terminal"),
        seat=s("seat"),
        name=s("name"),
        address=s("address"),
        check_in_time=s("check_in_time"),
        check_out_time=s("check_out_time"),
    )
    if seg_type == "hotel":
        seg.check_in = _parse_date(item.get("check_in"))
        seg.check_out = _parse_date(item.get("check_out"))
        if seg.check_in is None or not (seg.name or seg.address):
            return None
        return seg

    seg.departure = _parse_dt(item.get("departure"), f"{seg.origin} {seg.origin_detail}", fallback_tz)
    seg.arrival = _parse_dt(item.get("arrival"), f"{seg.destination} {seg.destination_detail}", fallback_tz)
    seg.checkin_opens = _parse_dt(item.get("checkin_opens"), f"{seg.origin} {seg.origin_detail}", fallback_tz)
    if seg.departure is None or not (seg.number or (seg.origin and seg.destination)):
        return None
    if seg.arrival is not None and seg.arrival <= seg.departure:
        seg.arrival = None
    return seg


# ---------------------------------------------------------------------------
# Rule-based fallback (no LLM / mock mode): simple Spanish flight confirmations only
# ---------------------------------------------------------------------------

_MONTHS_ES = {
    "enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6, "julio": 7,
    "agosto": 8, "septiembre": 9, "setiembre": 9, "octubre": 10, "noviembre": 11, "diciembre": 12,
}
_FLIGHT_NO_RE = re.compile(r"\b([A-Z]{2}|[A-Z]\d|\d[A-Z])\s?(\d{2,4})\b")
_ROUTE_RE = re.compile(r"([A-ZÁÉÍÓÚÑ]\w+)\s*(?:-|–|→)\s*([A-ZÁÉÍÓÚÑ]\w+)")
_DATE_ES_RE = re.compile(r"(\d{1,2}) de (" + "|".join(_MONTHS_ES) + r")(?: de (\d{4}))?", re.IGNORECASE)
_LINE_TIME_RE = r"{label}[^\n]*?(\d{{1,2}}):(\d{{2}})"
_REF_RE = re.compile(r"(?:localizador|c[oó]digo de reserva|booking reference|reference)[:\s]+([A-Z0-9]{5,8})\b", re.IGNORECASE)
_PAREN_RE = re.compile(r"\(([^)]*)\)")


def fallback_extract_flight(message: dict[str, Any], *, today: date, fallback_tz: tzinfo) -> list[TravelSegment]:
    subject = str(message.get("subject") or "")
    body = str(message.get("body") or "")
    text = f"{subject}\n{body}"
    if not re.search(r"\b(vuelo|flight)\b", text, re.IGNORECASE):
        return []
    num = _FLIGHT_NO_RE.search(subject) or _FLIGHT_NO_RE.search(body)
    route = _ROUTE_RE.search(subject)
    day = _DATE_ES_RE.search(body)
    dep_m = re.search(_LINE_TIME_RE.format(label="Salida"), body, re.IGNORECASE)
    if not (num and route and day and dep_m):
        return []
    year = int(day.group(3)) if day.group(3) else today.year
    dep_date = date(year, _MONTHS_ES[day.group(2).lower()], int(day.group(1)))
    if not day.group(3) and dep_date < today:
        dep_date = dep_date.replace(year=today.year + 1)

    origin, destination = route.group(1), route.group(2)
    dep_line = next((ln for ln in body.splitlines() if "salida" in ln.lower()), "")
    arr_line = next((ln for ln in body.splitlines() if "llegada" in ln.lower()), "")
    dep_paren = _PAREN_RE.search(dep_line)
    arr_paren = _PAREN_RE.search(arr_line)
    terminal_m = re.search(r"\bT(\d)\b", dep_paren.group(1)) if dep_paren else None

    dep_tz = tz_for_place(f"{origin} {dep_paren.group(1) if dep_paren else ''}") or fallback_tz
    departure = datetime(dep_date.year, dep_date.month, dep_date.day, int(dep_m.group(1)), int(dep_m.group(2)), tzinfo=dep_tz)
    arrival = None
    arr_m = re.search(_LINE_TIME_RE.format(label="Llegada"), body, re.IGNORECASE)
    if arr_m:
        arr_tz = tz_for_place(f"{destination} {arr_paren.group(1) if arr_paren else ''}") or fallback_tz
        arrival = datetime(dep_date.year, dep_date.month, dep_date.day, int(arr_m.group(1)), int(arr_m.group(2)), tzinfo=arr_tz)
        if arrival <= departure:
            arrival = arrival + timedelta(days=1)
    ref = _REF_RE.search(body)
    sender_name = parseaddr(str(message.get("from") or ""))[0]
    return [
        TravelSegment(
            type="flight",
            carrier=sender_name.replace("Vuelos ", "").strip(),
            number=f"{num.group(1)}{num.group(2)}",
            origin=origin,
            destination=destination,
            origin_detail=dep_paren.group(1).strip() if dep_paren else "",
            destination_detail=arr_paren.group(1).strip() if arr_paren else "",
            departure=departure,
            arrival=arrival,
            booking_ref=ref.group(1).upper() if ref else "",
            terminal=f"T{terminal_m.group(1)}" if terminal_m else "",
        )
    ]


# ---------------------------------------------------------------------------
# Dedup against events already in the calendar
# ---------------------------------------------------------------------------


def find_duplicate_event(segment: TravelSegment, events: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Return an existing calendar event that already covers this segment (same number or ~same title)."""
    title_norm = _normalize(segment.title())
    number = segment.number_key if len(segment.number_key) >= 3 else ""
    for ev in events:
        ev_title = str(ev.get("title") or "")
        ev_desc = str(ev.get("description") or "")
        ev_title_norm = _normalize(ev_title)
        ev_text = _alnum_spaced(f"{ev_title} {ev_desc}")
        if number and re.search(rf"(?<![A-Z0-9]){re.escape(number)}(?![0-9])", ev_text):
            return ev
        if number and _transport_numbers(ev_title) - {number}:
            continue  # the event names another flight/train (e.g. the same-day return)
        if difflib.SequenceMatcher(None, title_norm, ev_title_norm).ratio() >= 0.9:
            return ev
        if segment.type == "hotel":
            name = _normalize(segment.name)
            if name and name in ev_title_norm:
                return ev
            if segment.booking_ref and segment.booking_ref in ev_desc.upper():
                return ev
        elif segment.origin and segment.destination:
            o, d = _normalize(segment.origin), _normalize(segment.destination)
            o_at, d_at = ev_title_norm.find(o), ev_title_norm.find(d)
            # Same route in the same direction ("Vuelo Cork Malaga"), not the way back.
            if 0 <= o_at < d_at:
                return ev
    return None


_TRANSPORT_NO_RE = re.compile(r"\b(?:[A-Z]{2,4}|[A-Z]\d|\d[A-Z])\d{2,5}\b")


def _transport_numbers(text: str) -> set[str]:
    return set(_TRANSPORT_NO_RE.findall(_alnum_spaced(text)))


def _alnum_spaced(text: str) -> str:
    """Uppercase text where `FR 7735` / `FR-7735` collapse to `FR7735` but words stay separated."""
    upper = _normalize(text).upper()
    upper = re.sub(r"\b([A-Z]{1,4})[\s-]+(\d{2,5})\b", r"\1\2", upper)
    return re.sub(r"[^A-Z0-9]+", " ", upper)
