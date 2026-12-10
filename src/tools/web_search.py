"""Lightweight zero-key web search (`ddgs`) and Markdown page reader (`r.jina.ai`) with TTL cache."""

from __future__ import annotations

import html
import re
import urllib.parse
from html.parser import HTMLParser
from typing import Any

from src.core.interfaces import ToolSpec
from src.tools._http_cache import TTLCache, fetch_text, validate_public_http_url

JINA_READER_PREFIX = "https://r.jina.ai/"
_VALID_TIMELIMITS = {"d", "w", "m", "y"}
_WHITESPACE_RE = re.compile(r"\n{3,}")


class _SimpleHTMLTextExtractor(HTMLParser):
    """Minimal stdlib HTML -> readable text fallback when r.jina.ai is unavailable."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._in_title = False
        self.title_parts: list[str] = []
        self._chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        low = tag.lower()
        if low in {"script", "style", "noscript", "svg"}:
            self._skip_depth += 1
        elif low == "title":
            self._in_title = True
        elif low in {"p", "div", "br", "li", "h1", "h2", "h3", "h4", "tr", "section", "article"}:
            self._chunks.append("\n")

    def handle_endtag(self, tag: str) -> None:
        low = tag.lower()
        if low in {"script", "style", "noscript", "svg"} and self._skip_depth > 0:
            self._skip_depth -= 1
        elif low == "title":
            self._in_title = False
        elif low in {"p", "li", "h1", "h2", "h3", "h4"}:
            self._chunks.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0:
            return
        cleaned = " ".join(data.split())
        if not cleaned:
            return
        if self._in_title:
            self.title_parts.append(cleaned)
        self._chunks.append(cleaned + " ")

    def get_text(self) -> tuple[str, str]:
        title = html.unescape(" ".join(self.title_parts)).strip()
        raw = "".join(self._chunks)
        lines = [line.strip() for line in raw.splitlines()]
        compact = "\n".join(line for line in lines if line)
        compact = _WHITESPACE_RE.sub("\n\n", compact).strip()
        return title, compact


def _extract_title_from_jina(markdown_text: str) -> str:
    for line in markdown_text.splitlines()[:10]:
        if line.startswith("Title:"):
            return line.split(":", 1)[1].strip()
    return ""


class WebSearchService:
    """Zero-cost web search (`ddgs`) and page reader (`r.jina.ai`) without background daemons."""

    def __init__(
        self,
        *,
        use_mock: bool = False,
        search_ttl_sec: float = 600.0,
        page_ttl_sec: float = 900.0,
        timeout_sec: float = 12.0,
    ) -> None:
        self.use_mock = bool(use_mock)
        self.search_ttl_sec = float(search_ttl_sec)
        self.page_ttl_sec = float(page_ttl_sec)
        self.timeout_sec = float(timeout_sec)
        self._cache = TTLCache(max_entries=256)

    def _run_ddgs_text(self, query: str, region: str, timelimit: str | None, max_results: int) -> list[dict[str, Any]]:
        from ddgs import DDGS

        kwargs: dict[str, Any] = {
            "region": region,
            "safesearch": "moderate",
            "max_results": max_results,
        }
        if timelimit:
            kwargs["timelimit"] = timelimit
        return list(DDGS().text(query, **kwargs) or [])

    def _run_ddgs_news(self, query: str, region: str, timelimit: str | None, max_results: int) -> list[dict[str, Any]]:
        from ddgs import DDGS

        kwargs: dict[str, Any] = {
            "region": region,
            "safesearch": "moderate",
            "max_results": max_results,
        }
        if timelimit:
            kwargs["timelimit"] = timelimit
        return list(DDGS().news(query, **kwargs) or [])

    def web_search(
        self,
        query: str,
        max_results: int = 5,
        region: str = "es-es",
        timelimit: str = "",
    ) -> dict[str, Any]:
        """Search the public web via DuckDuckGo (`ddgs`, free, no API key)."""
        clean_query = (query or "").strip()
        if not clean_query:
            raise ValueError("La consulta `query` es obligatoria para buscar en la web.")

        limit = max(1, min(10, int(max_results or 5)))
        clean_region = (region or "es-es").strip().lower() or "es-es"
        clean_tl = (timelimit or "").strip().lower()
        if clean_tl and clean_tl not in _VALID_TIMELIMITS:
            clean_tl = ""

        cache_key = f"search:{clean_region}:{clean_tl}:{limit}:{clean_query.lower()}"
        hit, cached = self._cache.get(cache_key)
        if hit:
            return {**cached, "cached": True}

        if self.use_mock:
            results = [
                {
                    "title": f"Resultado simulado 1 sobre {clean_query}",
                    "url": "https://example.org/guia",
                    "snippet": f"Resumen informativo simulado en español sobre '{clean_query}'.",
                },
                {
                    "title": f"Documentación y referencia de {clean_query}",
                    "url": "https://docs.python.org/3/",
                    "snippet": f"Detalles técnicos y guía rápida relacionada con '{clean_query}'.",
                },
            ][:limit]
            payload = {
                "status": "ok",
                "source": "mock",
                "cached": False,
                "query": clean_query,
                "region": clean_region,
                "count": len(results),
                "results": results,
            }
            self._cache.set(cache_key, payload, ttl_sec=self.search_ttl_sec)
            return payload

        try:
            raw_items = self._run_ddgs_text(clean_query, clean_region, clean_tl or None, limit)
        except Exception as exc:
            return {
                "status": "error",
                "source": "ddgs",
                "query": clean_query,
                "message": f"Error al buscar en DuckDuckGo: {exc}",
                "results": [],
            }

        results = [
            {
                "title": str(item.get("title") or "").strip(),
                "url": str(item.get("href") or item.get("url") or "").strip(),
                "snippet": str(item.get("body") or item.get("snippet") or "").strip(),
            }
            for item in raw_items[:limit]
            if isinstance(item, dict)
        ]
        payload = {
            "status": "ok",
            "source": "ddgs",
            "cached": False,
            "query": clean_query,
            "region": clean_region,
            "count": len(results),
            "results": results,
        }
        self._cache.set(cache_key, payload, ttl_sec=self.search_ttl_sec)
        return payload

    def web_search_news(
        self,
        query: str,
        max_results: int = 5,
        region: str = "es-es",
        timelimit: str = "w",
    ) -> dict[str, Any]:
        """Search recent news via DuckDuckGo (`ddgs`, free, no API key)."""
        clean_query = (query or "").strip()
        if not clean_query:
            raise ValueError("La consulta `query` es obligatoria para buscar noticias.")

        limit = max(1, min(10, int(max_results or 5)))
        clean_region = (region or "es-es").strip().lower() or "es-es"
        clean_tl = (timelimit or "w").strip().lower()
        if clean_tl not in _VALID_TIMELIMITS:
            clean_tl = "w"

        cache_key = f"news:{clean_region}:{clean_tl}:{limit}:{clean_query.lower()}"
        hit, cached = self._cache.get(cache_key)
        if hit:
            return {**cached, "cached": True}

        if self.use_mock:
            results = [
                {
                    "title": f"Actualidad reciente: {clean_query}",
                    "url": "https://example.org/noticias",
                    "snippet": f"Titular simulado reciente sobre '{clean_query}'.",
                    "date": "2026-12-10",
                    "source": "Medio Demo",
                }
            ][:limit]
            payload = {
                "status": "ok",
                "source": "mock",
                "cached": False,
                "query": clean_query,
                "count": len(results),
                "results": results,
            }
            self._cache.set(cache_key, payload, ttl_sec=self.search_ttl_sec)
            return payload

        try:
            raw_items = self._run_ddgs_news(clean_query, clean_region, clean_tl, limit)
        except Exception as exc:
            return {
                "status": "error",
                "source": "ddgs_news",
                "query": clean_query,
                "message": f"Error al buscar noticias en DuckDuckGo: {exc}",
                "results": [],
            }

        results = [
            {
                "title": str(item.get("title") or "").strip(),
                "url": str(item.get("url") or item.get("href") or "").strip(),
                "snippet": str(item.get("body") or "").strip(),
                "date": str(item.get("date") or "").strip(),
                "source": str(item.get("source") or "").strip(),
            }
            for item in raw_items[:limit]
            if isinstance(item, dict)
        ]
        payload = {
            "status": "ok",
            "source": "ddgs_news",
            "cached": False,
            "query": clean_query,
            "count": len(results),
            "results": results,
        }
        self._cache.set(cache_key, payload, ttl_sec=self.search_ttl_sec)
        return payload

    def read_web_page(self, url: str, max_chars: int = 6000) -> dict[str, Any]:
        """Read a public web page as clean Markdown via `r.jina.ai` (with stdlib HTML fallback)."""
        safe_url = validate_public_http_url(url)
        limit_chars = max(500, min(15000, int(max_chars or 6000)))

        cache_key = f"page:{safe_url}"
        hit, cached = self._cache.get(cache_key)
        if hit:
            content = str(cached["full_content"])
            truncated = len(content) > limit_chars
            return {
                "status": "ok",
                "url": safe_url,
                "reader": cached["reader"],
                "title": cached["title"],
                "cached": True,
                "truncated": truncated,
                "content": content[:limit_chars],
            }

        if self.use_mock:
            content = (
                f"# Contenido simulado de {safe_url}\n\n"
                "Artículo de prueba extraído en formato Markdown limpio para verificar la lectura web sin coste."
            )
            self._cache.set(
                cache_key,
                {"reader": "mock", "title": f"Página simulada ({safe_url})", "full_content": content},
                ttl_sec=self.page_ttl_sec,
            )
            return {
                "status": "ok",
                "url": safe_url,
                "reader": "mock",
                "title": f"Página simulada ({safe_url})",
                "cached": False,
                "truncated": len(content) > limit_chars,
                "content": content[:limit_chars],
            }

        reader = "jina"
        title = ""
        full_content = ""
        jina_url = f"{JINA_READER_PREFIX}{urllib.parse.quote(safe_url, safe=':/?&=#+%@')}"
        try:
            full_content = fetch_text(
                jina_url,
                headers={"Accept": "text/markdown, text/plain;q=0.9"},
                timeout_sec=self.timeout_sec,
            ).strip()
            title = _extract_title_from_jina(full_content)
        except Exception as jina_exc:
            reader = "html_fallback"
            try:
                raw_html = fetch_text(safe_url, timeout_sec=self.timeout_sec)
                parser = _SimpleHTMLTextExtractor()
                parser.feed(raw_html)
                parser.close()
                title, full_content = parser.get_text()
            except Exception as html_exc:
                return {
                    "status": "error",
                    "url": safe_url,
                    "message": f"No se pudo leer la página ({jina_exc}; fallback: {html_exc})",
                }

        if not full_content:
            return {
                "status": "error",
                "url": safe_url,
                "message": "La página no devolvió contenido legible.",
            }

        self._cache.set(
            cache_key,
            {"reader": reader, "title": title, "full_content": full_content},
            ttl_sec=self.page_ttl_sec,
        )
        truncated = len(full_content) > limit_chars
        return {
            "status": "ok",
            "url": safe_url,
            "reader": reader,
            "title": title,
            "cached": False,
            "truncated": truncated,
            "content": full_content[:limit_chars],
        }

    def build_tools(self) -> list[ToolSpec]:
        """Return ToolSpecs for DuckDuckGo search, news, and Markdown page reading."""
        return [
            ToolSpec(
                name="web_search",
                description=(
                    "Busca información actualizada en Internet gratis vía DuckDuckGo (`ddgs`). "
                    "Úsala para consultar datos recientes, documentación técnica, precios, trámites o resolver dudas."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Términos de búsqueda en lenguaje natural."},
                        "max_results": {"type": "integer", "description": "Máximo de resultados (1-10, defecto 5)."},
                        "region": {"type": "string", "description": "Región/idioma (defecto 'es-es'; ej. 'wt-wt' global)."},
                        "timelimit": {
                            "type": "string",
                            "description": "Filtro temporal opcional: 'd' (día), 'w' (semana), 'm' (mes), 'y' (año).",
                        },
                    },
                    "required": ["query"],
                },
                func=self.web_search,
            ),
            ToolSpec(
                name="web_search_news",
                description="Busca noticias recientes sobre un tema o evento en Internet (DuckDuckGo News).",
                parameters={
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Tema o noticia a buscar."},
                        "max_results": {"type": "integer", "description": "Máximo de noticias (1-10, defecto 5)."},
                        "region": {"type": "string", "description": "Región (defecto 'es-es')."},
                        "timelimit": {"type": "string", "description": "'d' (día), 'w' (semana, defecto), 'm' (mes)."},
                    },
                    "required": ["query"],
                },
                func=self.web_search_news,
            ),
            ToolSpec(
                name="read_web_page",
                description=(
                    "Lee y extrae el contenido limpio en Markdown de una URL pública (vía r.jina.ai, con fallback HTML) "
                    "para resumir artículos, documentación, recetas o páginas de seguimiento."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "url": {"type": "string", "description": "URL pública completa (https://... o http://...)."},
                        "max_chars": {
                            "type": "integer",
                            "description": "Longitud máxima de texto a devolver (500-15000, defecto 6000).",
                        },
                    },
                    "required": ["url"],
                },
                func=self.read_web_page,
            ),
        ]
