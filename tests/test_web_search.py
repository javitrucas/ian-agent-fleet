"""Unit tests for WebSearchService (`ddgs`, `r.jina.ai`, HTML fallback, SSRF guard, TTL cache)."""

from __future__ import annotations

from typing import Any

import pytest

from src.tools.web_search import WebSearchService


def test_web_search_mock_mode_and_cache() -> None:
    svc = WebSearchService(use_mock=True)

    r1 = svc.web_search("Open-Meteo API", max_results=2)
    assert r1["status"] == "ok"
    assert r1["source"] == "mock"
    assert r1["cached"] is False
    assert len(r1["results"]) == 2

    r2 = svc.web_search("Open-Meteo API", max_results=2)
    assert r2["cached"] is True

    news = svc.web_search_news("Valencia tech", max_results=1)
    assert news["status"] == "ok"
    assert len(news["results"]) == 1

    page = svc.read_web_page("https://example.org/post", max_chars=500)
    assert page["status"] == "ok"
    assert page["reader"] == "mock"
    assert page["cached"] is False

    page2 = svc.read_web_page("https://example.org/post", max_chars=500)
    assert page2["cached"] is True


def test_web_search_ssrf_blocks_local_and_private_urls() -> None:
    svc = WebSearchService(use_mock=False)
    for bad_url in (
        "http://localhost:8000/api/settings",
        "http://127.0.0.1:8080/admin",
        "http://192.168.1.1/",
        "http://169.254.169.254/latest/meta-data/",
        "file:///etc/passwd",
    ):
        with pytest.raises(ValueError):
            svc.read_web_page(bad_url)


def test_web_search_real_ddgs_and_jina_with_html_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    svc = WebSearchService(use_mock=False)
    ddgs_calls: list[str] = []

    monkeypatch.setattr(
        svc,
        "_run_ddgs_text",
        lambda q, region, tl, limit: (
            ddgs_calls.append(q)
            or [{"title": "Doc Python", "href": "https://docs.python.org/3/", "body": "Documentación oficial"}]
        ),
    )
    monkeypatch.setattr(
        svc,
        "_run_ddgs_news",
        lambda q, region, tl, limit: [
            {"title": "Novedad", "url": "https://example.com/news", "body": "Resumen", "date": "2026-12-10", "source": "Blog"}
        ],
    )

    search_res = svc.web_search("python urllib", max_results=3)
    assert search_res["status"] == "ok"
    assert search_res["source"] == "ddgs"
    assert search_res["results"][0]["url"] == "https://docs.python.org/3/"
    assert svc.web_search("python urllib", max_results=3)["cached"] is True
    assert len(ddgs_calls) == 1

    news_res = svc.web_search_news("python release", max_results=2)
    assert news_res["status"] == "ok"
    assert news_res["results"][0]["source"] == "Blog"

    # Jina success
    def _fake_jina_ok(url: str, **kwargs: Any) -> str:
        assert url.startswith("https://r.jina.ai/")
        return "Title: Python Docs\n\nURL Source: https://docs.python.org/3/\n\nMarkdown Content:\nHola Python"

    monkeypatch.setattr("src.tools.web_search.validate_public_http_url", lambda u: u)
    monkeypatch.setattr("src.tools.web_search.fetch_text", _fake_jina_ok)
    page_ok = svc.read_web_page("https://docs.python.org/3/", max_chars=1000)
    assert page_ok["status"] == "ok"
    assert page_ok["reader"] == "jina"
    assert page_ok["title"] == "Python Docs"
    assert "Hola Python" in page_ok["content"]

    # Jina failure -> HTML fallback
    def _fake_jina_fail_then_html(url: str, **kwargs: Any) -> str:
        if url.startswith("https://r.jina.ai/"):
            raise RuntimeError("HTTP 429 rate limited")
        return "<html><head><title>Receta Lentejas</title></head><body><script>bad()</script><h1>Lentejas</h1><p>Paso 1.</p></body></html>"

    monkeypatch.setattr("src.tools.web_search.fetch_text", _fake_jina_fail_then_html)
    page_fb = svc.read_web_page("https://example.org/lentejas", max_chars=1000)
    assert page_fb["status"] == "ok"
    assert page_fb["reader"] == "html_fallback"
    assert page_fb["title"] == "Receta Lentejas"
    assert "Paso 1." in page_fb["content"]
    assert "bad()" not in page_fb["content"]
