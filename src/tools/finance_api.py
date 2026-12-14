"""Google Sheets Finance tools (analysis is read-only; `add_expense` appends rows) with realistic mock data."""

from __future__ import annotations

import calendar
import json
import logging
import re
import ssl
import threading
import time
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from googleapiclient.discovery import build

from src.core.interfaces import ToolSpec
from src.core.user_location import DynamicTimezone
from src.tools.expense_inference import ExpenseInference, describe_row, format_eur, fold, parse_amount_text
from src.tools.google_auth import load_google_credentials

logger = logging.getLogger(__name__)

# Reads always use the readonly scope; the full scope is only requested to append rows.
SHEETS_READONLY_SCOPES = ("https://www.googleapis.com/auth/spreadsheets.readonly",)
SHEETS_WRITE_SCOPES = ("https://www.googleapis.com/auth/spreadsheets",)

_DATE_PREFIX_RE = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{2,4})")

# Google Sheets returns transient 5xx/429 (we saw a 503 in the weekly review): retry with backoff.
_SHEETS_RETRY_DELAYS = (1.0, 3.0)
_TRANSIENT_HTTP_STATUSES = {429, 500, 502, 503, 504}


def _is_transient_sheets_error(exc: BaseException) -> bool:
    status = getattr(getattr(exc, "resp", None), "status", None)
    try:
        if status is not None and int(status) in _TRANSIENT_HTTP_STATUSES:
            return True
    except (TypeError, ValueError):
        pass
    if isinstance(exc, (TimeoutError, ConnectionError, BrokenPipeError, ssl.SSLError)):
        return True
    low = str(exc).lower()
    return any(k in low for k in ("timed out", "unavailable", "broken pipe", "connection reset", "eof occurred"))


def _execute_with_retry(make_request: Any, *, delays: tuple[float, ...] = _SHEETS_RETRY_DELAYS, sleep: Any = time.sleep) -> Any:
    """Run ``make_request().execute()`` retrying transient errors (3 attempts by default)."""
    attempt = 0
    while True:
        try:
            return make_request().execute()
        except Exception as exc:  # noqa: BLE001
            if attempt >= len(delays) or not _is_transient_sheets_error(exc):
                raise
            logger.warning("Google Sheets transitorio (%s); reintento %d/%d", exc, attempt + 1, len(delays))
            sleep(delays[attempt])
            attempt += 1


def _parse_amount(raw: Any) -> float:
    if isinstance(raw, (int, float)):
        return float(raw)
    cleaned = str(raw).replace("€", "").replace("EUR", "").replace("\xa0", "").strip()
    if "," in cleaned and "." in cleaned:
        cleaned = cleaned.replace(".", "").replace(",", ".")
    elif "," in cleaned:
        cleaned = cleaned.replace(",", ".")
    try:
        return float(cleaned)
    except ValueError:
        return 0.0


def _normalize_date(raw: Any) -> str:
    """Normalize `D/M/YY, HH:MM`, `DD/MM/YYYY`, or `YYYY-MM-DD` to `YYYY-MM-DD`."""
    text = str(raw or "").strip()
    if not text:
        return ""
    if re.match(r"^\d{4}-\d{2}-\d{2}", text):
        return text[:10]
    match = _DATE_PREFIX_RE.match(text)
    if match:
        day, month, year = int(match.group(1)), int(match.group(2)), int(match.group(3))
        if year < 100:
            year += 2000
        try:
            return date(year, month, day).isoformat()
        except ValueError:
            pass
    for fmt in ("%Y-%m-%d %H:%M", "%d-%m-%Y"):
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            continue
    return text


# ---------------------------------------------------------------------------
# Writing rows that look like the ones typed by hand
# ---------------------------------------------------------------------------

_HEADER_ALIASES: dict[str, tuple[str, ...]] = {
    "fecha": ("fecha", "date", "dia"),
    "concepto": ("concepto", "descripcion", "description", "detalle"),
    "categoria": ("categoria", "category"),
    "importe": ("importe", "monto", "importe_eur", "amount", "cantidad"),
    "tipo": ("tipo", "type"),
    "metodo": ("metodo", "metodo_pago", "metodo de pago", "method", "pago", "cuenta"),
    "notas": ("notas", "notes", "nota"),
}
_ISO_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})(.*)$")
_DMY_DATE_RE = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{2,4})(.*)$")
_TIME_SUFFIX_RE = re.compile(r"^(,?\s+)(\d{1,2}):(\d{2})")
# Locales whose decimal separator is the comma (fallback when the sheet has no decimals yet).
_DOT_DECIMAL_LOCALES = ("en", "ga", "ja", "zh", "ko", "th", "he", "hi")


def _header_key(header: str) -> str:
    folded = fold(header)
    for key, aliases in _HEADER_ALIASES.items():
        if folded in aliases:
            return key
    return ""


def _detect_date_style(samples: list[str]) -> dict[str, Any]:
    """Infer how dates are typed ("14/12/2026", "9/9/26, 20:39", "2026-12-14") from existing cells."""
    for raw in reversed(samples):
        text = str(raw or "").strip()
        if not text:
            continue
        m = _ISO_DATE_RE.match(text)
        if m:
            t = _TIME_SUFFIX_RE.match(m.group(4))
            return {"kind": "iso", "time_sep": t.group(1) if t else ""}
        m = _DMY_DATE_RE.match(text)
        if m:
            t = _TIME_SUFFIX_RE.match(m.group(4))
            unpadded = any(
                re.match(r"^\d/|^\d{1,2}/\d/", str(s).strip()) for s in samples if _DMY_DATE_RE.match(str(s).strip())
            )
            return {
                "kind": "dmy",
                "pad": not unpadded,
                "year_digits": 2 if len(m.group(3)) == 2 else 4,
                "time_sep": t.group(1) if t else "",
            }
    return {"kind": "iso", "time_sep": ""}


def _format_date(iso_day: str, style: dict[str, Any], hora: str = "") -> str:
    m = _ISO_DATE_RE.match(str(iso_day or "").strip())
    if not m:
        return str(iso_day or "")
    year, month, day = m.group(1), int(m.group(2)), int(m.group(3))
    if style.get("kind") == "dmy":
        if style.get("pad", True):
            text = f"{day:02d}/{month:02d}/"
        else:
            text = f"{day}/{month}/"
        text += year[-2:] if style.get("year_digits") == 2 else year
    else:
        text = f"{year}-{month:02d}-{day:02d}"
    if style.get("time_sep") and re.fullmatch(r"\d{1,2}:\d{2}", str(hora or "")):
        text += f"{style['time_sep']}{hora}"
    return text


def _detect_amount_style(samples: list[str]) -> dict[str, Any]:
    """Decimal separator, fixed decimals and € placement as seen in the existing cells."""
    comma = dot = fixed2 = with_decimals = 0
    prefix = suffix = 0
    for raw in samples:
        text = str(raw or "").strip()
        if not text:
            continue
        if text.startswith("€"):
            prefix += 1
        elif text.endswith("€"):
            suffix += 1
        core = re.sub(r"[^\d,.]", "", text)
        m = re.search(r"([.,])(\d{1,2})$", core)
        if m and not re.fullmatch(r"\d{1,3}([.,]\d{3})+", core):
            with_decimals += 1
            if m.group(1) == ",":
                comma += 1
            else:
                dot += 1
            if len(m.group(2)) == 2:
                fixed2 += 1
    total = len([s for s in samples if str(s or "").strip()])
    return {
        "decimal": "," if comma > dot else ("." if dot > comma else ""),
        "fixed2": with_decimals == 0 or fixed2 >= max(1, with_decimals) * 0.8,
        "currency": "prefix" if total and prefix > total / 2 else ("suffix" if total and suffix > total / 2 else ""),
    }


def _format_amount(value: float, style: dict[str, Any]) -> str:
    text = f"{float(value):.2f}"
    if not style.get("fixed2", True):
        text = text.rstrip("0").rstrip(".") if "." in text else text
    if style.get("decimal") == ",":
        text = text.replace(".", ",")
    if style.get("currency") == "prefix":
        text = f"€{text}"
    elif style.get("currency") == "suffix":
        text = f"{text} €"
    return text


def _append_range(sheet_range: str) -> str:
    """"Hoja 1!A1:F200" → "Hoja 1!A:F": search the whole columns so rows past the read window count."""
    if "!" not in sheet_range:
        return sheet_range
    sheet, cells = sheet_range.rsplit("!", 1)
    cols = re.findall(r"[A-Za-z]+", cells)
    if not cols:
        return sheet_range
    return f"{sheet}!{cols[0]}:{cols[-1]}" if len(cols) > 1 else f"{sheet}!{cols[0]}:{cols[0]}"


def _http_status(exc: BaseException) -> int | None:
    status = getattr(getattr(exc, "resp", None), "status", None)
    try:
        return int(status) if status is not None else None
    except (TypeError, ValueError):
        return None


def _build_mock_expenses() -> list[dict[str, Any]]:
    today = date.today()
    cur_ym = today.strftime("%Y-%m")
    prev_month_last_day = today.replace(day=1) - timedelta(days=1)
    prev_ym = prev_month_last_day.strftime("%Y-%m")

    return [
        {"fecha": f"{cur_ym}-01", "categoria": "Vivienda", "concepto": "Alquiler piso", "importe": 850.00, "metodo": "Transferencia", "tipo": "Gasto", "notas": "Mensualidad fija"},
        {"fecha": f"{cur_ym}-02", "categoria": "Suministros", "concepto": "Fibra + Móvil", "importe": 42.90, "metodo": "Domiciliación", "tipo": "Gasto", "notas": "Tarifa combinada"},
        {"fecha": f"{cur_ym}-03", "categoria": "Supermercado", "concepto": "Compra semanal Mercadona", "importe": 78.45, "metodo": "Tarjeta", "tipo": "Gasto", "notas": "Alimentación y limpieza"},
        {"fecha": f"{cur_ym}-05", "categoria": "Transporte", "concepto": "Abono transporte mensual", "importe": 54.60, "metodo": "Tarjeta", "tipo": "Gasto", "notas": "Metro y autobús"},
        {"fecha": f"{cur_ym}-06", "categoria": "Suscripciones", "concepto": "Google AI / Cloud + Spotify", "importe": 14.99, "metodo": "Tarjeta", "tipo": "Gasto", "notas": "Suscripciones digitales"},
        {"fecha": f"{cur_ym}-07", "categoria": "Ocio", "concepto": "Cena con amigos", "importe": 36.50, "metodo": "Bizum", "tipo": "Gasto", "notas": "Tapas centro"},
        {"fecha": f"{cur_ym}-08", "categoria": "Salud", "concepto": "Farmacia", "importe": 18.20, "metodo": "Tarjeta", "tipo": "Gasto", "notas": "Vitaminas"},
        {"fecha": f"{cur_ym}-09", "categoria": "Supermercado", "concepto": "Frutería y mercado", "importe": 31.80, "metodo": "Efectivo", "tipo": "Gasto", "notas": "Producto fresco"},
        {"fecha": f"{prev_ym}-01", "categoria": "Vivienda", "concepto": "Alquiler piso", "importe": 850.00, "metodo": "Transferencia", "tipo": "Gasto", "notas": "Mensualidad fija"},
        {"fecha": f"{prev_ym}-10", "categoria": "Suministros", "concepto": "Factura electricidad", "importe": 68.30, "metodo": "Domiciliación", "tipo": "Gasto", "notas": "Consumo mensual"},
        {"fecha": f"{prev_ym}-15", "categoria": "Supermercado", "concepto": "Compra mensual", "importe": 145.90, "metodo": "Tarjeta", "tipo": "Gasto", "notas": "Despensa"},
        {"fecha": f"{prev_ym}-22", "categoria": "Ocio", "concepto": "Entradas cine y cena", "importe": 41.00, "metodo": "Tarjeta", "tipo": "Gasto", "notas": "Fin de semana"},
    ]


class FinanceService:
    """Google Sheets expenses service (plus realistic mock mode).

    Every read uses the `spreadsheets.readonly` scope. The only write is appending new
    expense rows (`append_expense_rows` / `add_expense`), with the full scope requested
    just for that call; existing rows are never modified or deleted.
    """

    timezone_name = DynamicTimezone()

    def __init__(
        self,
        *,
        use_mock: bool,
        sheet_id: str,
        sheet_range: str,
        credentials_path: Path,
        token_path: Path,
        timezone_name: str = "Europe/Madrid",
        llm_client: Any = None,
    ) -> None:
        self.use_mock = use_mock
        self.sheet_id = sheet_id
        self.sheet_range = sheet_range
        self.credentials_path = credentials_path
        self.token_path = token_path
        self.timezone_name = timezone_name or "Europe/Madrid"
        # Optional cheap LLM used only as a last resort to pick a category.
        self.llm_client = llm_client
        self._service: Any = None
        self._thread_local = threading.local()
        self._mock_appended: list[dict[str, Any]] = []
        self._cache_lock = threading.Lock()
        self._rows_cache: list[dict[str, Any]] | None = None
        self._rows_cache_ts: float = 0.0
        self._cache_ttl_sec: float = 20.0

    def _get_api_service(self, *, write: bool = False) -> Any:
        # googleapiclient/httplib2 is not thread-safe: sharing one client between the web
        # request threads and the context snapshot caused `SSLError: RECORD_LAYER_FAILURE`.
        # Keep one client per thread (same pattern as CalendarService).
        if self._service is not None:  # injected in tests
            return self._service
        attr = "write_service" if write else "service"
        svc = getattr(self._thread_local, attr, None)
        if svc is None:
            creds = load_google_credentials(
                self.credentials_path, self.token_path, SHEETS_WRITE_SCOPES if write else SHEETS_READONLY_SCOPES
            )
            svc = build("sheets", "v4", credentials=creds, cache_discovery=False)
            setattr(self._thread_local, attr, svc)
        return svc

    def get_sheet_metadata(self) -> dict[str, Any]:
        """Read spreadsheet title, sheet names, and access mode (strictly readonly)."""
        if self.use_mock:
            return {
                "mode": "mock",
                "access": "readonly",
                "sheet_id": self.sheet_id or "MOCK_EXPENSES_SHEET",
                "title": "Finanzas Personales Demo (Simulador)",
                "sheets": [
                    {"title": "Gastos", "row_count": 200, "column_count": 6},
                ],
                "configured_range": self.sheet_range,
            }

        service = self._get_api_service()
        meta = _execute_with_retry(
            lambda: service.spreadsheets().get(
                spreadsheetId=self.sheet_id, fields="properties.title,sheets.properties"
            )
        )
        sheets = [
            {
                "title": s["properties"]["title"],
                "row_count": s["properties"].get("gridProperties", {}).get("rowCount"),
                "column_count": s["properties"].get("gridProperties", {}).get("columnCount"),
            }
            for s in meta.get("sheets", [])
        ]
        return {
            "mode": "google_sheets",
            "access": "readonly",
            "sheet_id": self.sheet_id,
            "title": meta.get("properties", {}).get("title", ""),
            "sheets": sheets,
            "configured_range": self.sheet_range,
        }

    def _fetch_all_rows(self) -> list[dict[str, Any]]:
        if self.use_mock:
            return _build_mock_expenses() + [dict(r) for r in self._mock_appended]

        now = time.monotonic()
        with self._cache_lock:
            if self._rows_cache is not None and (now - self._rows_cache_ts) < self._cache_ttl_sec:
                return self._rows_cache

        service = self._get_api_service()
        result = _execute_with_retry(
            lambda: service.spreadsheets().values().get(spreadsheetId=self.sheet_id, range=self.sheet_range)
        )
        values = result.get("values", [])
        if not values:
            return []

        headers = [h.strip().lower() for h in values[0]]
        rows: list[dict[str, Any]] = []
        for raw_row in values[1:]:
            if not any(str(cell).strip() for cell in raw_row):
                continue
            padded = list(raw_row) + [""] * max(0, len(headers) - len(raw_row))
            record = dict(zip(headers, padded))
            raw_date = str(record.get("fecha", record.get("date", ""))).strip()
            rows.append(
                {
                    "fecha": _normalize_date(raw_date),
                    "fecha_original": raw_date,
                    "categoria": str(
                        record.get("categoria", record.get("categoría", record.get("category", "Otros")))
                    ).strip()
                    or "Otros",
                    "concepto": str(
                        record.get("concepto", record.get("descripcion", record.get("description", "")))
                    ).strip(),
                    "importe": _parse_amount(
                        record.get("monto", record.get("importe", record.get("importe_eur", record.get("amount", 0))))
                    ),
                    "metodo": str(
                        record.get("metodo", record.get("método", record.get("metodo_pago", "")))
                    ).strip(),
                    "tipo": str(record.get("tipo", record.get("type", "Gasto"))).strip() or "Gasto",
                    "notas": str(record.get("notas", record.get("notes", ""))).strip(),
                }
            )
        with self._cache_lock:
            self._rows_cache = rows
            self._rows_cache_ts = time.monotonic()
        return rows

    def read_expense_rows(
        self,
        category: str = "",
        month: str = "",
        tipo: str = "Gasto",
        limit: int = 50,
    ) -> dict[str, Any]:
        """Read movement rows filtered optionally by category, YYYY-MM month, and tipo."""
        rows = self._fetch_all_rows()
        cat_q = category.strip().lower()
        month_q = month.strip()
        tipo_q = tipo.strip().lower()

        filtered = []
        for row in rows:
            if cat_q and cat_q not in row["categoria"].lower():
                continue
            if month_q and not row["fecha"].startswith(month_q):
                continue
            if tipo_q and tipo_q != "todos" and row["tipo"].lower() != tipo_q:
                continue
            filtered.append(row)

        return {
            "mode": "mock" if self.use_mock else "google_sheets",
            "access": "readonly",
            "filters": {"category": category, "month": month, "tipo": tipo},
            "count": len(filtered[:limit]),
            "total_matching_rows": len(filtered),
            "rows": filtered[:limit],
        }

    def summarize_expenses(
        self,
        month: str = "",
        group_by: str = "category",
        tipo: str = "Gasto",
    ) -> dict[str, Any]:
        """Compute total and breakdown by category or month (strictly readonly)."""
        all_rows = self._fetch_all_rows()
        month_q = month.strip()
        if month_q:
            all_rows = [r for r in all_rows if r["fecha"].startswith(month_q)]

        total_salidas = round(sum(float(r["importe"]) for r in all_rows if r["tipo"].lower() == "gasto"), 2)
        total_inversion = round(
            sum(
                float(r["importe"])
                for r in all_rows
                if r["tipo"].lower() == "gasto" and "inversi" in r["categoria"].lower()
            ),
            2,
        )
        total_gastos_corrientes = round(total_salidas - total_inversion, 2)
        total_ingresos = round(sum(float(r["importe"]) for r in all_rows if r["tipo"].lower() == "ingreso"), 2)
        ahorro_total = round(total_ingresos - total_gastos_corrientes, 2)
        tasa_ahorro_pct = round((ahorro_total / total_ingresos) * 100, 1) if total_ingresos > 0 else 0.0

        tipo_q = tipo.strip().lower()
        if tipo_q and tipo_q != "todos":
            rows = [r for r in all_rows if r["tipo"].lower() == tipo_q]
        else:
            rows = all_rows

        totals: dict[str, float] = defaultdict(float)
        counts: dict[str, int] = defaultdict(int)
        grand_total = 0.0

        for row in rows:
            amount = float(row["importe"])
            grand_total += amount
            key = row["fecha"][:7] if group_by == "month" else (row["categoria"] or "Sin categoría")
            totals[key] += amount
            counts[key] += 1

        breakdown = [
            {
                "group": k,
                "total_eur": round(v, 2),
                "transactions": counts[k],
                "percentage": round((v / grand_total) * 100, 1) if grand_total > 0 else 0.0,
            }
            for k, v in sorted(totals.items(), key=lambda item: item[1], reverse=True)
        ]

        return {
            "mode": "mock" if self.use_mock else "google_sheets",
            "access": "readonly",
            "month_filter": month or "(todos los meses)",
            "tipo_filter": tipo or "todos",
            "group_by": group_by,
            "total_eur": round(grand_total, 2),
            "total_gastos_eur": total_salidas,
            "total_gastos_corrientes_eur": total_gastos_corrientes,
            "total_inversion_eur": total_inversion,
            "total_ingresos_eur": total_ingresos,
            "ahorro_total_eur": ahorro_total,
            "tasa_ahorro_pct": tasa_ahorro_pct,
            "balance_neto_eur": round(total_ingresos - total_salidas, 2),
            "transactions": len(rows),
            "breakdown": breakdown,
        }

    def compare_periods(self, period_a: str = "", period_b: str = "") -> dict[str, Any]:
        """Compare `period_a` (YYYY-MM) against `period_b` (or against historical monthly average)."""
        all_rows = self._fetch_all_rows()
        months = sorted({r["fecha"][:7] for r in all_rows if len(r.get("fecha", "")) >= 7}, reverse=True)
        if not months:
            return {"mode": "mock" if self.use_mock else "google_sheets", "access": "readonly", "error": "Sin movimientos."}

        target_a = period_a.strip() if period_a.strip() in months else months[0]
        target_b = period_b.strip()

        def _summarize(rows_list: list[dict[str, Any]], divisor: int = 1) -> dict[str, Any]:
            d = max(1, divisor)
            inc = sum(float(r["importe"]) for r in rows_list if r["tipo"].lower() == "ingreso") / d
            inv = sum(
                float(r["importe"])
                for r in rows_list
                if r["tipo"].lower() == "gasto" and "inversi" in r["categoria"].lower()
            ) / d
            cons = sum(
                float(r["importe"])
                for r in rows_list
                if r["tipo"].lower() == "gasto" and "inversi" not in r["categoria"].lower()
            ) / d
            sav = inc - cons
            cats: dict[str, float] = defaultdict(float)
            for r in rows_list:
                if r["tipo"].lower() == "gasto":
                    cats[r["categoria"] or "Otros"] += float(r["importe"]) / d
            return {
                "income_eur": round(inc, 2),
                "consumption_eur": round(cons, 2),
                "investment_eur": round(inv, 2),
                "savings_eur": round(sav, 2),
                "savings_rate_pct": round((sav / inc) * 100, 1) if inc > 0 else 0.0,
                "by_cat": {k: round(v, 2) for k, v in cats.items()},
            }

        rows_a = [r for r in all_rows if r["fecha"].startswith(target_a)]
        sum_a = _summarize(rows_a, divisor=1)

        if target_b and target_b.lower() != "historico":
            rows_b = [r for r in all_rows if r["fecha"].startswith(target_b)]
            sum_b = _summarize(rows_b, divisor=1)
            baseline_label = target_b
        else:
            other_months = [m for m in months if m != target_a] or [target_a]
            rows_b = [r for r in all_rows if r["fecha"][:7] in set(other_months)]
            sum_b = _summarize(rows_b, divisor=len(other_months))
            baseline_label = f"Media histórica ({len(other_months)} meses)"

        all_cats = sorted(set(sum_a["by_cat"].keys()) | set(sum_b["by_cat"].keys()))
        cat_diffs: list[dict[str, Any]] = []
        for cat in all_cats:
            va = sum_a["by_cat"].get(cat, 0.0)
            vb = sum_b["by_cat"].get(cat, 0.0)
            diff = round(va - vb, 2)
            diff_pct = round((diff / vb) * 100, 1) if vb > 0 else (100.0 if va > 0 else 0.0)
            cat_diffs.append(
                {
                    "category": cat,
                    "period_a_eur": va,
                    "baseline_eur": vb,
                    "diff_eur": diff,
                    "diff_pct": diff_pct,
                }
            )
        cat_diffs.sort(key=lambda c: abs(c["diff_eur"]), reverse=True)

        cons_diff = round(sum_a["consumption_eur"] - sum_b["consumption_eur"], 2)
        cons_pct = round((cons_diff / sum_b["consumption_eur"]) * 100, 1) if sum_b["consumption_eur"] > 0 else 0.0

        return {
            "mode": "mock" if self.use_mock else "google_sheets",
            "access": "readonly",
            "period_a": target_a,
            "baseline_label": baseline_label,
            "period_a_summary": {k: v for k, v in sum_a.items() if k != "by_cat"},
            "baseline_summary": {k: v for k, v in sum_b.items() if k != "by_cat"},
            "deltas": {
                "income_diff_eur": round(sum_a["income_eur"] - sum_b["income_eur"], 2),
                "consumption_diff_eur": cons_diff,
                "consumption_diff_pct": cons_pct,
                "investment_diff_eur": round(sum_a["investment_eur"] - sum_b["investment_eur"], 2),
                "savings_diff_eur": round(sum_a["savings_eur"] - sum_b["savings_eur"], 2),
                "savings_rate_diff_pts": round(sum_a["savings_rate_pct"] - sum_b["savings_rate_pct"], 1),
            },
            "by_category": cat_diffs,
        }

    def detect_anomalies_and_recurring(self, month: str = "") -> dict[str, Any]:
        """Detect unusual category/transaction spikes and recurring monthly payments (strictly readonly)."""
        all_rows = self._fetch_all_rows()
        months = sorted({r["fecha"][:7] for r in all_rows if len(r.get("fecha", "")) >= 7}, reverse=True)
        if not months:
            return {
                "mode": "mock" if self.use_mock else "google_sheets",
                "access": "readonly",
                "category_spikes": [],
                "transaction_outliers": [],
                "recurring_payments": [],
            }

        target_month = month.strip() if month.strip() in months else months[0]
        other_months = [m for m in months if m != target_month]
        cur_expenses = [r for r in all_rows if r["fecha"].startswith(target_month) and r["tipo"].lower() == "gasto"]

        # 1. Category monthly spikes vs historical average
        category_spikes: list[dict[str, Any]] = []
        if other_months:
            cur_cat: dict[str, float] = defaultdict(float)
            for r in cur_expenses:
                if "inversi" not in r["categoria"].lower():
                    cur_cat[r["categoria"] or "Otros"] += float(r["importe"])
            hist_cat: dict[str, float] = defaultdict(float)
            for r in all_rows:
                if r["fecha"][:7] in set(other_months) and r["tipo"].lower() == "gasto" and "inversi" not in r["categoria"].lower():
                    hist_cat[r["categoria"] or "Otros"] += float(r["importe"])
            n_hist = len(other_months)
            for cat, cur_val in cur_cat.items():
                avg_val = hist_cat.get(cat, 0.0) / n_hist
                if avg_val > 0 and cur_val >= avg_val * 1.35 and (cur_val - avg_val) >= 20.0:
                    category_spikes.append(
                        {
                            "category": cat,
                            "month_eur": round(cur_val, 2),
                            "hist_avg_eur": round(avg_val, 2),
                            "excess_eur": round(cur_val - avg_val, 2),
                            "ratio": round(cur_val / avg_val, 2),
                        }
                    )
            category_spikes.sort(key=lambda x: x["excess_eur"], reverse=True)

        # 2. Single transaction outliers within the selected month
        cat_amounts: dict[str, list[float]] = defaultdict(list)
        for r in all_rows:
            if r["tipo"].lower() == "gasto" and "inversi" not in r["categoria"].lower():
                cat_amounts[r["categoria"] or "Otros"].append(float(r["importe"]))

        transaction_outliers: list[dict[str, Any]] = []
        for r in cur_expenses:
            cat = r["categoria"] or "Otros"
            if "inversi" in cat.lower() or cat.lower() in _FIXED_CATEGORIES:
                continue
            amt = float(r["importe"])
            samples = cat_amounts.get(cat, [amt])
            mean_amt = sum(samples) / max(1, len(samples))
            if (len(samples) >= 2 and amt >= mean_amt * 1.75 and amt >= 40.0) or amt >= 150.0:
                transaction_outliers.append(
                    {
                        "fecha": r["fecha"],
                        "categoria": cat,
                        "concepto": r["concepto"] or cat,
                        "importe_eur": round(amt, 2),
                        "category_avg_tx_eur": round(mean_amt, 2),
                    }
                )
        transaction_outliers.sort(key=lambda x: x["importe_eur"], reverse=True)

        # 3. Recurring expenses across >= 2 distinct months
        recurring_groups: dict[tuple[str, str], dict[str, Any]] = {}
        for r in all_rows:
            if r["tipo"].lower() != "gasto" or len(r.get("fecha", "")) < 7:
                continue
            cat = r["categoria"] or "Otros"
            concept_norm = re.sub(r"\s+", " ", (r["concepto"] or cat).strip().lower())
            key = (cat.lower(), concept_norm)
            bucket = recurring_groups.setdefault(
                key,
                {
                    "concepto": r["concepto"] or cat,
                    "categoria": cat,
                    "months": set(),
                    "amounts": [],
                    "last_date": "",
                },
            )
            bucket["months"].add(r["fecha"][:7])
            bucket["amounts"].append(float(r["importe"]))
            if r["fecha"] > bucket["last_date"]:
                bucket["last_date"] = r["fecha"]

        recurring_payments: list[dict[str, Any]] = []
        for item in recurring_groups.values():
            m_count = len(item["months"])
            if m_count >= 2:
                avg_a = sum(item["amounts"]) / len(item["amounts"])
                recurring_payments.append(
                    {
                        "concepto": item["concepto"],
                        "categoria": item["categoria"],
                        "months_seen": m_count,
                        "typical_amount_eur": round(avg_a, 2),
                        "annual_projected_eur": round(avg_a * 12, 2),
                        "last_date": item["last_date"],
                    }
                )
        recurring_payments.sort(key=lambda x: x["typical_amount_eur"], reverse=True)

        return {
            "mode": "mock" if self.use_mock else "google_sheets",
            "access": "readonly",
            "month": target_month,
            "category_spikes": category_spikes,
            "transaction_outliers": transaction_outliers[:10],
            "recurring_payments": recurring_payments[:15],
        }

    def forecast_month_end(self, month: str = "") -> dict[str, Any]:
        """Project end-of-month consumption and savings separating fixed bills from variable daily pace."""
        all_rows = self._fetch_all_rows()
        months = sorted({r["fecha"][:7] for r in all_rows if len(r.get("fecha", "")) >= 7}, reverse=True)
        if not months:
            return {"mode": "mock" if self.use_mock else "google_sheets", "access": "readonly", "error": "Sin datos."}

        target_month = month.strip() if month.strip() in months else months[0]
        cur_rows = [r for r in all_rows if r["fecha"].startswith(target_month)]
        other_months = [m for m in months if m != target_month]
        other_rows = [r for r in all_rows if r["fecha"][:7] in set(other_months)] if other_months else []

        year_i, month_i = int(target_month[:4]), int(target_month[5:7])
        days_in_month = calendar.monthrange(year_i, month_i)[1]
        today = date.today()
        is_current = target_month == today.strftime("%Y-%m")
        elapsed_days = max(1, today.day) if is_current else days_in_month
        remaining_days = max(0, days_in_month - elapsed_days)

        cur_income = round(sum(float(r["importe"]) for r in cur_rows if r["tipo"].lower() == "ingreso"), 2)
        cur_investment = round(
            sum(
                float(r["importe"])
                for r in cur_rows
                if r["tipo"].lower() == "gasto" and "inversi" in r["categoria"].lower()
            ),
            2,
        )
        cur_fixed = round(
            sum(
                float(r["importe"])
                for r in cur_rows
                if r["tipo"].lower() == "gasto" and _classify_macro_group(r["categoria"]) == "Gastos Fijos"
            ),
            2,
        )
        cur_variable = round(
            sum(
                float(r["importe"])
                for r in cur_rows
                if r["tipo"].lower() == "gasto" and _classify_macro_group(r["categoria"]) == "Gastos Variables"
            ),
            2,
        )
        cur_consumption = round(cur_fixed + cur_variable, 2)

        # Estimate remaining expected fixed bills that appeared historically in >50% of prior months but not yet this month
        expected_pending_fixed = 0.0
        if is_current and other_months:
            cur_fixed_cats = {
                r["categoria"].strip().lower()
                for r in cur_rows
                if r["tipo"].lower() == "gasto" and _classify_macro_group(r["categoria"]) == "Gastos Fijos"
            }
            hist_fixed_by_cat: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
            for r in other_rows:
                if r["tipo"].lower() == "gasto" and _classify_macro_group(r["categoria"]) == "Gastos Fijos":
                    hist_fixed_by_cat[r["categoria"].strip().lower()][r["fecha"][:7]] += float(r["importe"])
            for cat_low, m_totals in hist_fixed_by_cat.items():
                if cat_low not in cur_fixed_cats and len(m_totals) >= max(1, len(other_months) // 2):
                    expected_pending_fixed += sum(m_totals.values()) / len(m_totals)

        daily_variable_rate = cur_variable / elapsed_days
        projected_fixed = round(cur_fixed + expected_pending_fixed, 2)
        projected_variable = round(cur_variable + (daily_variable_rate * remaining_days if is_current else 0.0), 2)
        projected_consumption = round(projected_fixed + projected_variable, 2)

        # Use current month's income if already received, else fallback to historical average income
        n_other = max(1, len(other_months))
        hist_avg_income = round(
            sum(float(r["importe"]) for r in other_rows if r["tipo"].lower() == "ingreso") / n_other,
            2,
        ) if other_rows else cur_income
        hist_avg_consumption = round(
            sum(
                float(r["importe"])
                for r in other_rows
                if r["tipo"].lower() == "gasto" and "inversi" not in r["categoria"].lower()
            )
            / n_other,
            2,
        ) if other_rows else cur_consumption

        est_income = cur_income if cur_income > 0 else hist_avg_income
        projected_savings = round(est_income - projected_consumption, 2)
        projected_savings_rate = round((projected_savings / est_income) * 100, 1) if est_income > 0 else 0.0
        vs_hist_diff = round(projected_consumption - hist_avg_consumption, 2)

        if not is_current:
            pace_status = "mes cerrado"
        elif hist_avg_consumption <= 0:
            pace_status = "sin histórico previo comparable"
        elif vs_hist_diff > 40:
            pace_status = "por encima de tu ritmo habitual"
        elif vs_hist_diff < -40:
            pace_status = "por debajo de tu media histórica (buen margen)"
        else:
            pace_status = "en línea con tu media histórica"

        return {
            "mode": "mock" if self.use_mock else "google_sheets",
            "access": "readonly",
            "month": target_month,
            "is_current_month": is_current,
            "elapsed_days": elapsed_days,
            "days_in_month": days_in_month,
            "current_income_eur": cur_income,
            "current_fixed_eur": cur_fixed,
            "current_variable_eur": cur_variable,
            "current_consumption_eur": cur_consumption,
            "current_investment_eur": cur_investment,
            "daily_variable_rate_eur": round(daily_variable_rate, 2),
            "projected_fixed_eur": projected_fixed,
            "projected_variable_eur": projected_variable,
            "projected_consumption_eur": projected_consumption,
            "projected_savings_eur": projected_savings,
            "projected_savings_rate_pct": projected_savings_rate,
            "hist_avg_consumption_eur": hist_avg_consumption,
            "vs_hist_diff_eur": vs_hist_diff,
            "pace_status": pace_status,
        }

    # ------------------------------------------------------------------
    # Writes (append only)
    # ------------------------------------------------------------------
    def all_rows(self) -> list[dict[str, Any]]:
        """Every parsed movement row (cached ~20 s); used by the Apple Pay autofill."""
        return list(self._fetch_all_rows())

    def inference(self) -> ExpenseInference:
        """Category/method inference fed with the sheet's own history."""
        try:
            history = self._fetch_all_rows()
        except Exception as exc:  # noqa: BLE001 - still propose something if the read fails
            logger.warning("No se pudo leer el histórico de gastos para inferir categorías: %s", exc)
            history = []
        return ExpenseInference(history, llm_client=self.llm_client)

    def _service_account_email(self) -> str:
        try:
            raw = json.loads(Path(self.credentials_path).read_text(encoding="utf-8"))
            return str(raw.get("client_email") or "") if isinstance(raw, dict) else ""
        except Exception:  # noqa: BLE001
            return ""

    def _permission_error(self) -> dict[str, Any]:
        email = self._service_account_email()
        who = f"la cuenta de servicio {email}" if email else "la cuenta de servicio de Google de Ian"
        return {
            "status": "error",
            "error": "permission_denied",
            "message": (
                f"No tengo permiso para escribir en la hoja de gastos. Compártela como Editor con {who} "
                "(Compartir → añadir ese email → Editor) y vuelve a intentarlo."
            ),
        }

    def _spreadsheet_locale(self, service: Any) -> str:
        try:
            meta = _execute_with_retry(
                lambda: service.spreadsheets().get(spreadsheetId=self.sheet_id, fields="properties.locale")
            )
            return str(meta.get("properties", {}).get("locale") or "")
        except Exception:  # noqa: BLE001
            return ""

    @staticmethod
    def _validate_row(row: dict[str, Any]) -> dict[str, Any]:
        amount = parse_amount_text(row.get("importe"))
        fecha = _normalize_date(row.get("fecha"))
        concepto = str(row.get("concepto") or "").strip()
        if amount is None:
            raise ValueError(f"Importe no válido: {row.get('importe')!r}")
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", fecha):
            raise ValueError(f"Fecha no válida: {row.get('fecha')!r}")
        if not concepto:
            raise ValueError("Falta el concepto del gasto.")
        return {
            "fecha": fecha,
            "concepto": concepto[:120],
            "categoria": str(row.get("categoria") or "").strip() or "Otros",
            "importe": amount,
            "tipo": "Ingreso" if fold(row.get("tipo")) == "ingreso" else "Gasto",
            "metodo": str(row.get("metodo") or "").strip(),
            "notas": str(row.get("notas") or "").strip(),
            "hora": str(row.get("hora") or "").strip(),
        }

    def append_expense_rows(self, rows: list[dict[str, Any]]) -> dict[str, Any]:
        """Append rows at the end of the sheet, following its header order and how cells are typed.

        Each row: `fecha` (YYYY-MM-DD), `concepto`, `categoria`, `importe`, `tipo`, `metodo`
        (optional `notas`, `hora` HH:MM). Uses `values.append` + `USER_ENTERED`, so dates and
        amounts become real dates/numbers exactly as if Javi had typed them.
        """
        try:
            clean = [self._validate_row(r) for r in (rows or [])]
        except ValueError as exc:
            return {"status": "error", "message": str(exc)}
        if not clean:
            return {"status": "error", "message": "No hay filas que apuntar."}
        public = [{k: v for k, v in r.items() if k != "hora"} for r in clean]

        if self.use_mock:
            self._mock_appended.extend(dict(r) for r in public)
            return {"status": "ok", "mode": "mock", "appended": len(public), "rows": public}

        try:
            read_svc = self._get_api_service()
            current = _execute_with_retry(
                lambda: read_svc.spreadsheets().values().get(spreadsheetId=self.sheet_id, range=self.sheet_range)
            )
            values = current.get("values", [])
            if not values or not any(str(h).strip() for h in values[0]):
                return {"status": "error", "message": "La hoja de gastos no tiene fila de cabeceras; no sé en qué columnas escribir."}
            headers = [str(h).strip() for h in values[0]]
            keys = [_header_key(h) for h in headers]
            data_rows = [r for r in values[1:] if any(str(c).strip() for c in r)][-40:]

            def _column(key: str) -> list[str]:
                if key not in keys:
                    return []
                idx = keys.index(key)
                return [str(r[idx]) for r in data_rows if idx < len(r) and str(r[idx]).strip()]

            date_style = _detect_date_style(_column("fecha"))
            amount_style = _detect_amount_style(_column("importe"))
            if not amount_style["decimal"]:
                locale = self._spreadsheet_locale(read_svc).lower()
                amount_style["decimal"] = "." if (not locale or locale.startswith(_DOT_DECIMAL_LOCALES)) else ","

            out_values: list[list[str]] = []
            for row in clean:
                cells: list[str] = []
                for key in keys:
                    if key == "fecha":
                        cells.append(_format_date(row["fecha"], date_style, row.get("hora", "")))
                    elif key == "importe":
                        cells.append(_format_amount(row["importe"], amount_style))
                    elif key in {"concepto", "categoria", "tipo", "metodo", "notas"}:
                        cells.append(str(row.get(key) or ""))
                    else:
                        cells.append("")
                out_values.append(cells)

            write_svc = self._get_api_service(write=True)
            res = _execute_with_retry(
                lambda: write_svc.spreadsheets().values().append(
                    spreadsheetId=self.sheet_id,
                    range=_append_range(self.sheet_range),
                    valueInputOption="USER_ENTERED",
                    insertDataOption="INSERT_ROWS",
                    body={"values": out_values},
                )
            )
        except Exception as exc:  # noqa: BLE001
            low = str(exc).lower()
            if _http_status(exc) == 403 or ("permission" in low and "denied" in low):
                logger.warning("Sin permiso de escritura en la hoja de gastos: %s", exc)
                return self._permission_error()
            logger.exception("No se pudieron apuntar los gastos en la hoja")
            return {"status": "error", "message": f"No pude escribir en la hoja de gastos: {exc}"}
        finally:
            with self._cache_lock:
                self._rows_cache = None

        return {
            "status": "ok",
            "mode": "google_sheets",
            "appended": len(public),
            "updated_range": str((res or {}).get("updates", {}).get("updatedRange", "")),
            "rows": public,
            "written_values": out_values,
        }

    def _resolve_fecha(self, fecha: str) -> str:
        today = datetime.now(ZoneInfo(self.timezone_name)).date()
        text = fold(fecha)
        if not text or text == "hoy":
            return today.isoformat()
        if text == "ayer":
            return (today - timedelta(days=1)).isoformat()
        if text == "anteayer":
            return (today - timedelta(days=2)).isoformat()
        return _normalize_date(fecha)

    def add_expense(
        self,
        concepto: str,
        importe: Any,
        categoria: str = "",
        metodo: str = "",
        fecha: str = "",
        tipo: str = "Gasto",
    ) -> dict[str, Any]:
        """Append ONE movement to the sheet, inferring category/method from history when missing."""
        amount = parse_amount_text(importe)
        if amount is None:
            return {"status": "error", "message": f"No entiendo el importe {importe!r}. Dímelo como 12,50."}
        if not str(concepto or "").strip():
            return {"status": "error", "message": "Falta el concepto (qué compraste o dónde)."}
        day = self._resolve_fecha(fecha)
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
            return {"status": "error", "message": f"No entiendo la fecha {fecha!r}. Usa AAAA-MM-DD, DD/MM/AAAA, hoy o ayer."}
        inf = self.inference()
        row = inf.propose_row(
            concepto=str(concepto), importe=amount, fecha=day, categoria=categoria, metodo=metodo, tipo=tipo
        )
        res = self.append_expense_rows([row])
        if res.get("status") != "ok":
            return res
        return {
            "status": "ok",
            "mode": res.get("mode"),
            "row": row,
            "message": f"Apuntado en la hoja: {describe_row(row)}.",
            "category_is_new": bool(inf.categories) and not inf.match_category(row["categoria"]),
        }

    def build_tools(self) -> list[ToolSpec]:
        """Expose the read-only analysis tools plus `add_expense` (append one row) as ToolSpecs."""
        return [
            ToolSpec(
                name="get_sheet_metadata",
                description="Obtiene metadatos del documento de Google Sheets configurado en modo solo lectura.",
                parameters={"type": "object", "properties": {}},
                func=self.get_sheet_metadata,
            ),
            ToolSpec(
                name="read_expense_rows",
                description="Lee filas de movimientos (solo lectura), filtrando por categoría, mes (AAAA-MM) o tipo (Gasto/Ingreso/todos).",
                parameters={
                    "type": "object",
                    "properties": {
                        "category": {"type": "string", "description": "Categoría a filtrar (ej: Hogar, Alquiler, Ocio)."},
                        "month": {"type": "string", "description": "Mes en formato AAAA-MM (ej: 2026-09)."},
                        "tipo": {
                            "type": "string",
                            "enum": ["Gasto", "Ingreso", "todos"],
                            "description": "Tipo de movimiento (por defecto Gasto).",
                        },
                        "limit": {"type": "integer", "description": "Máximo de filas a devolver (por defecto 50)."},
                    },
                },
                func=self.read_expense_rows,
            ),
            ToolSpec(
                name="summarize_expenses",
                description="Calcula totales de gastos corrientes, inversión, ingresos y ahorro real con desglose por categoría o mes.",
                parameters={
                    "type": "object",
                    "properties": {
                        "month": {"type": "string", "description": "Mes opcional en formato AAAA-MM."},
                        "group_by": {
                            "type": "string",
                            "enum": ["category", "month"],
                            "description": "Criterio de agrupación: category o month.",
                        },
                        "tipo": {
                            "type": "string",
                            "enum": ["Gasto", "Ingreso", "todos"],
                            "description": "Tipo a desglosar (por defecto Gasto).",
                        },
                    },
                },
                func=self.summarize_expenses,
            ),
            ToolSpec(
                name="compare_periods",
                description="Compara un mes (AAAA-MM) frente a otro mes concreto o frente a la media histórica mensual por categoría.",
                parameters={
                    "type": "object",
                    "properties": {
                        "period_a": {"type": "string", "description": "Mes principal (AAAA-MM). Vacío = último mes."},
                        "period_b": {"type": "string", "description": "Segundo mes (AAAA-MM) o vacío/'historico' para comparar vs media."},
                    },
                },
                func=self.compare_periods,
            ),
            ToolSpec(
                name="detect_anomalies_and_recurring",
                description="Detecta picos de gasto anómalos frente al histórico, tickets atípicos y pagos/suscripciones recurrentes.",
                parameters={
                    "type": "object",
                    "properties": {
                        "month": {"type": "string", "description": "Mes opcional (AAAA-MM) sobre el que revisar anomalías."}
                    },
                },
                func=self.detect_anomalies_and_recurring,
            ),
            ToolSpec(
                name="forecast_month_end",
                description="Proyecta el gasto y ahorro a cierre de mes separando facturas fijas del ritmo diario de gasto variable.",
                parameters={
                    "type": "object",
                    "properties": {
                        "month": {"type": "string", "description": "Mes opcional (AAAA-MM). Vacío = mes actual o último."}
                    },
                },
                func=self.forecast_month_end,
            ),
            ToolSpec(
                name="add_expense",
                description=(
                    "Apunta UN movimiento nuevo al final de la hoja de gastos (no modifica ni borra filas). "
                    "Si no indicas categoría o método, se deducen del histórico de la hoja (p. ej. 'Revolut', 'BBVA'). "
                    "Úsalo cuando el usuario diga 'apunta 12 € del súper con Revolut'. Devuelve la fila escrita."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "concepto": {"type": "string", "description": "Qué o dónde (ej: 'Mercadona', 'cena con amigos')."},
                        "importe": {"type": "number", "description": "Importe en EUR, positivo (ej: 12.5)."},
                        "categoria": {
                            "type": "string",
                            "description": "Categoría EXISTENTE en la hoja (ej: Ocio, Alquiler). Vacío = deducirla.",
                        },
                        "metodo": {"type": "string", "description": "Método de pago (Revolut, BBVA…). Vacío = el habitual."},
                        "fecha": {"type": "string", "description": "AAAA-MM-DD, 'hoy' o 'ayer'. Vacío = hoy."},
                        "tipo": {"type": "string", "enum": ["Gasto", "Ingreso"], "description": "Por defecto Gasto."},
                    },
                    "required": ["concepto", "importe"],
                },
                func=self.add_expense,
            ),
        ]


_FIXED_CATEGORIES = {"alquiler", "facturas", "gestiones", "suministros", "vivienda"}


def _classify_macro_group(category: str) -> str:
    low = (category or "").strip().lower()
    if "inversi" in low:
        return "Inversión y Ahorro"
    if low in _FIXED_CATEGORIES:
        return "Gastos Fijos"
    return "Gastos Variables"


def _compute_dashboard_analytics(all_rows: list[dict[str, Any]], selected_month: str = "") -> dict[str, Any]:
    """Compute KPIs, Sankey flow, cumulative daily timeline, category comparison, and weekly rhythm."""
    months = sorted({r["fecha"][:7] for r in all_rows if len(r.get("fecha", "")) >= 7}, reverse=True)
    if not months:
        return {
            "selected_month": "",
            "available_months": [],
            "kpis": {
                "total_income": 0.0,
                "total_consumption": 0.0,
                "total_investment": 0.0,
                "net_savings": 0.0,
                "savings_rate_pct": 0.0,
                "daily_avg": 0.0,
                "hist_avg_income": 0.0,
                "hist_avg_consumption": 0.0,
                "hist_avg_daily": 0.0,
            },
            "sankey": {"nodes": [], "links": []},
            "daily_timeline": [],
            "category_comparison": [],
            "weekly_rhythm": {
                "weekday": {"label": "Laborables (L-J)", "total": 0.0, "count": 0, "pct": 0.0, "avg_ticket": 0.0},
                "weekend": {"label": "Fin de Semana (V-D)", "total": 0.0, "count": 0, "pct": 0.0, "avg_ticket": 0.0},
                "no_spend_days": 0,
                "spend_days": 0,
                "total_days": 0,
            },
            "recent_transactions": [],
        }

    target_month = selected_month.strip() if selected_month.strip() in months else months[0]
    other_months = [m for m in months if m != target_month] or [target_month]

    cur_rows = [r for r in all_rows if r["fecha"].startswith(target_month)]
    other_rows = [r for r in all_rows if r["fecha"][:7] in set(other_months)]

    def _sum_group(rows_list: list[dict[str, Any]]) -> tuple[float, float, float]:
        inc = sum(float(r["importe"]) for r in rows_list if r["tipo"].lower() == "ingreso")
        inv = sum(
            float(r["importe"])
            for r in rows_list
            if r["tipo"].lower() == "gasto" and "inversi" in r["categoria"].lower()
        )
        cons = sum(
            float(r["importe"])
            for r in rows_list
            if r["tipo"].lower() == "gasto" and "inversi" not in r["categoria"].lower()
        )
        return round(inc, 2), round(cons, 2), round(inv, 2)

    cur_inc, cur_cons, cur_inv = _sum_group(cur_rows)
    other_inc, other_cons, _other_inv = _sum_group(other_rows)
    n_other = max(1, len(other_months))
    hist_avg_income = round(other_inc / n_other, 2)
    hist_avg_consumption = round(other_cons / n_other, 2)

    year_i, month_i = int(target_month[:4]), int(target_month[5:7])
    days_in_month = calendar.monthrange(year_i, month_i)[1]
    today = date.today()
    if target_month == today.strftime("%Y-%m"):
        elapsed_days = max(1, today.day)
    else:
        elapsed_days = days_in_month

    daily_avg = round(cur_cons / elapsed_days, 2)
    hist_avg_daily = round(hist_avg_consumption / days_in_month, 2)
    net_savings = round(cur_inc - cur_cons, 2)
    savings_rate_pct = round((net_savings / cur_inc) * 100, 1) if cur_inc > 0 else 0.0

    # Sankey: Ingresos -> Macrogroups -> Categories
    cat_totals_cur: dict[str, float] = defaultdict(float)
    for r in cur_rows:
        if r["tipo"].lower() == "gasto":
            cat_totals_cur[r["categoria"] or "Otros"] += float(r["importe"])

    macro_totals: dict[str, float] = defaultdict(float)
    for cat, val in cat_totals_cur.items():
        macro_totals[_classify_macro_group(cat)] += val

    liquid_surplus = max(0.0, round(cur_inc - (cur_cons + cur_inv), 2))
    # Sin ingresos registrados (p. ej. la nómina aún no ha llegado) el origen del flujo es el propio
    # gasto: etiquetarlo "Ingresos (141 €)" contradecía el KPI de ingresos = 0 €.
    source_label = "Ingresos" if cur_inc > 0 else "Gasto del mes"
    sankey_nodes: list[dict[str, Any]] = [{"id": "Ingresos", "label": source_label, "column": 0}]
    sankey_links: list[dict[str, Any]] = []

    macro_order = ["Gastos Fijos", "Gastos Variables", "Inversión y Ahorro"]
    for macro in macro_order:
        val = round(macro_totals.get(macro, 0.0), 2)
        if val <= 0:
            continue
        sankey_nodes.append({"id": macro, "label": macro, "column": 1})
        sankey_links.append({"source": "Ingresos", "target": macro, "value": val})

    if liquid_surplus > 0:
        sankey_nodes.append({"id": "Ahorro Líquido", "label": "Ahorro Líquido", "column": 1})
        sankey_links.append({"source": "Ingresos", "target": "Ahorro Líquido", "value": liquid_surplus})

    for cat, val in sorted(cat_totals_cur.items(), key=lambda item: item[1], reverse=True):
        val_r = round(val, 2)
        if val_r <= 0:
            continue
        macro = _classify_macro_group(cat)
        cat_node_id = f"cat:{cat}"
        sankey_nodes.append({"id": cat_node_id, "label": cat, "column": 2})
        sankey_links.append({"source": macro, "target": cat_node_id, "value": val_r})

    # Cumulative daily consumption timeline (Days 1..days_in_month)
    cur_daily_map: dict[int, float] = defaultdict(float)
    for r in cur_rows:
        if r["tipo"].lower() == "gasto" and "inversi" not in r["categoria"].lower():
            try:
                day_num = int(r["fecha"][8:10])
                cur_daily_map[day_num] += float(r["importe"])
            except (ValueError, IndexError):
                continue

    hist_daily_map: dict[int, float] = defaultdict(float)
    for r in other_rows:
        if r["tipo"].lower() == "gasto" and "inversi" not in r["categoria"].lower():
            try:
                day_num = int(r["fecha"][8:10])
                hist_daily_map[day_num] += float(r["importe"])
            except (ValueError, IndexError):
                continue

    daily_timeline: list[dict[str, Any]] = []
    cur_acc = 0.0
    hist_acc = 0.0
    for d in range(1, days_in_month + 1):
        day_spend = round(cur_daily_map.get(d, 0.0), 2)
        cur_acc = round(cur_acc + day_spend, 2)
        hist_acc = round(hist_acc + (hist_daily_map.get(d, 0.0) / n_other), 2)
        daily_timeline.append(
            {
                "day": d,
                "daily_spend": day_spend,
                "cumulative_spend": cur_acc if d <= elapsed_days or day_spend > 0 else None,
                "hist_avg_cumulative": hist_acc,
            }
        )

    # Category comparison (selected month vs historical monthly average)
    other_cat_totals: dict[str, float] = defaultdict(float)
    for r in other_rows:
        if r["tipo"].lower() == "gasto":
            other_cat_totals[r["categoria"] or "Otros"] += float(r["importe"])

    all_cats = sorted(set(cat_totals_cur.keys()) | set(other_cat_totals.keys()))
    total_outflow = max(1.0, cur_cons + cur_inv)
    category_comparison = []
    for cat in all_cats:
        m_tot = round(cat_totals_cur.get(cat, 0.0), 2)
        h_avg = round(other_cat_totals.get(cat, 0.0) / n_other, 2)
        category_comparison.append(
            {
                "category": cat,
                "macro_group": _classify_macro_group(cat),
                "month_total": m_tot,
                "hist_avg": h_avg,
                "diff_eur": round(m_tot - h_avg, 2),
                "pct_of_total": round((m_tot / total_outflow) * 100, 1),
            }
        )
    category_comparison.sort(key=lambda c: c["month_total"], reverse=True)

    # Weekly rhythm (Weekday L-J vs Weekend V-D) + No-Spend Days
    wd_total = 0.0
    wd_count = 0
    we_total = 0.0
    we_count = 0
    spend_dates: set[str] = set()

    for r in cur_rows:
        if r["tipo"].lower() != "gasto" or "inversi" in r["categoria"].lower():
            continue
        amt = float(r["importe"])
        if amt <= 0:
            continue
        try:
            dt = date.fromisoformat(r["fecha"][:10])
        except ValueError:
            continue
        spend_dates.add(r["fecha"][:10])
        if dt.weekday() <= 3:  # Mon-Thu
            wd_total += amt
            wd_count += 1
        else:  # Fri-Sun
            we_total += amt
            we_count += 1

    rhythm_total = max(1.0, wd_total + we_total)
    spend_days = len(spend_dates)
    no_spend_days = max(0, elapsed_days - spend_days)

    recent_tx = [
        {
            "fecha": r["fecha"],
            "concepto": r["concepto"] or r["categoria"],
            "categoria": r["categoria"],
            "importe": round(float(r["importe"]), 2),
            "tipo": r["tipo"],
            "metodo": r["metodo"],
        }
        for r in sorted(cur_rows, key=lambda x: x.get("fecha", ""), reverse=True)[:15]
    ]

    return {
        "mode": "mock" if not all_rows else None,
        "selected_month": target_month,
        "available_months": months,
        "kpis": {
            "total_income": cur_inc,
            "total_consumption": cur_cons,
            "total_investment": cur_inv,
            "net_savings": net_savings,
            "savings_rate_pct": savings_rate_pct,
            "daily_avg": daily_avg,
            "hist_avg_income": hist_avg_income,
            "hist_avg_consumption": hist_avg_consumption,
            "hist_avg_daily": hist_avg_daily,
            # Comparación justa en mes en curso: lo gastado hasta hoy frente a lo que solías llevar
            # gastado a ese mismo día (no frente a un mes histórico completo).
            "elapsed_days": elapsed_days,
            "days_in_month": days_in_month,
            "hist_consumption_to_date": (
                daily_timeline[min(elapsed_days, len(daily_timeline)) - 1]["hist_avg_cumulative"]
                if daily_timeline
                else 0.0
            ),
        },
        "sankey": {"nodes": sankey_nodes, "links": sankey_links},
        "daily_timeline": daily_timeline,
        "category_comparison": category_comparison,
        "weekly_rhythm": {
            "weekday": {
                "label": "Laborables (L-J)",
                "total": round(wd_total, 2),
                "count": wd_count,
                "pct": round((wd_total / rhythm_total) * 100, 1) if (wd_total + we_total) > 0 else 0.0,
                "avg_ticket": round(wd_total / wd_count, 2) if wd_count > 0 else 0.0,
            },
            "weekend": {
                "label": "Fin de Semana (V-D)",
                "total": round(we_total, 2),
                "count": we_count,
                "pct": round((we_total / rhythm_total) * 100, 1) if (wd_total + we_total) > 0 else 0.0,
                "avg_ticket": round(we_total / we_count, 2) if we_count > 0 else 0.0,
            },
            "no_spend_days": no_spend_days,
            "spend_days": spend_days,
            "total_days": elapsed_days,
        },
        "recent_transactions": recent_tx,
    }


def attach_dashboard_method() -> None:
    """Ensure FinanceService exposes `get_dashboard_analytics` cleanly."""


setattr(
    FinanceService,
    "get_dashboard_analytics",
    lambda self, month="": {
        **_compute_dashboard_analytics(self._fetch_all_rows(), selected_month=month),
        "mode": "mock" if self.use_mock else "google_sheets",
    },
)
