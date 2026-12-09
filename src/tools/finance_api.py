"""Google Sheets strictly read-only Finance tools with realistic mock data."""

from __future__ import annotations

import calendar
import re
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from googleapiclient.discovery import build

from src.core.interfaces import ToolSpec
from src.tools.google_auth import load_google_credentials

# Strictly readonly scope as required
SHEETS_READONLY_SCOPES = ("https://www.googleapis.com/auth/spreadsheets.readonly",)

_DATE_PREFIX_RE = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{2,4})")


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
    """Strictly read-only Google Sheets expenses service (plus realistic mock mode)."""

    def __init__(
        self,
        *,
        use_mock: bool,
        sheet_id: str,
        sheet_range: str,
        credentials_path: Path,
        token_path: Path,
    ) -> None:
        self.use_mock = use_mock
        self.sheet_id = sheet_id
        self.sheet_range = sheet_range
        self.credentials_path = credentials_path
        self.token_path = token_path
        self._service: Any = None

    def _get_api_service(self) -> Any:
        if self._service is None:
            creds = load_google_credentials(
                self.credentials_path, self.token_path, SHEETS_READONLY_SCOPES
            )
            self._service = build("sheets", "v4", credentials=creds, cache_discovery=False)
        return self._service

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
        meta = (
            service.spreadsheets()
            .get(spreadsheetId=self.sheet_id, fields="properties.title,sheets.properties")
            .execute()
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
            return _build_mock_expenses()

        service = self._get_api_service()
        result = (
            service.spreadsheets()
            .values()
            .get(spreadsheetId=self.sheet_id, range=self.sheet_range)
            .execute()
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

    def build_tools(self) -> list[ToolSpec]:
        """Expose the 3 strictly read-only Finance tools as ToolSpecs."""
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
                description="Calcula totales de gastos, ingresos y balance neto con desglose por categoría o mes.",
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
    hist_avg_daily = round(hist_avg_consumption / 30.0, 2)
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
    sankey_nodes: list[dict[str, Any]] = [{"id": "Ingresos", "label": "Ingresos", "column": 0}]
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
