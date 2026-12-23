"""Searching the web for what a picture shows. No network."""

from __future__ import annotations

import io
import sys
import time
import types
from typing import Any

import pytest
from PIL import Image

from src.tools import reverse_image as ri


def _jpeg(size: tuple[int, int] = (64, 48)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, "red").save(out, "JPEG")
    return out.getvalue()


JPEG = _jpeg()
@pytest.fixture(autouse=True)
def _offline(monkeypatch: pytest.MonkeyPatch) -> None:
    def no_network(*_a: Any, **_k: Any) -> None:
        raise AssertionError("network used")

    monkeypatch.setattr("src.tools._http_cache.socket.getaddrinfo", lambda *a, **k: [(0, 0, 0, "", ("93.184.216.34", 0))])
    monkeypatch.setattr(ri.urllib.request.OpenerDirector, "open", no_network)


@pytest.fixture
def ddgs(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    queries: list[str] = []

    class DDGS:
        def __init__(self, **_k: Any) -> None: ...

        def text(self, query: str, **_k: Any) -> list[dict[str, str]]:
            queries.append(query)
            return [{"title": "Página", "href": "https://es.wikipedia.org/wiki/Torre"}]

        def images(self, query: str, **_k: Any) -> list[dict[str, str]]:
            queries.append(query)
            return [
                {"title": "Foto", "url": "https://fotos.example.com/1", "thumbnail": "http://127.0.0.1/t.jpg"},
                {"title": "Mala", "url": "http://192.168.1.1/admin"},
            ]

    monkeypatch.setitem(sys.modules, "ddgs", types.SimpleNamespace(DDGS=DDGS))
    return queries


def test_searches_what_the_picture_shows(ddgs: list[str]) -> None:
    asked: list[str] = []

    def describe(_jpeg: bytes, question: str) -> str:
        asked.append(question)
        return "\n«Torre Eiffel París»\nMás texto"

    result = ri.search_by_image(JPEG, hint="dónde está", describe=describe)
    assert ddgs == ["Torre Eiffel París"] * 2 and "dónde está" in asked[0]
    assert "no por la imagen exacta" in result.summary and "q=Torre+Eiffel" in result.results_url
    # The private page is dropped and the private thumbnail is never requested.
    assert [m.url for m in result.matches] == ["https://fotos.example.com/1", "https://es.wikipedia.org/wiki/Torre"]
    assert all(m.thumbnail is None for m in result.matches)


def test_same_page_is_shown_once() -> None:
    found = ri._dedupe([
        ri._Candidate("Uno", "https://www.example.com/a?utm_source=x"),
        ri._Candidate("Repetida", "https://example.com/a/", "https://img.example.com/a.jpg"),
        ri._Candidate("Roto", "http://[roto"),
    ])
    assert found == [ri._Candidate("Uno", "https://www.example.com/a?utm_source=x", "https://img.example.com/a.jpg")]


def test_slow_description_is_abandoned(ddgs: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ri, "TOTAL_BUDGET_SEC", 10.3)
    started = time.monotonic()
    result = ri.search_by_image(JPEG, hint="torre", describe=lambda *_a: time.sleep(2) or "tarde")
    assert ddgs == ["torre"] * 2
    assert result.matches and time.monotonic() - started < 1.5


def test_errors_are_in_spanish() -> None:
    with pytest.raises(ri.ReverseImageError, match="No he podido buscar"):
        ri.search_by_image(JPEG)
    with pytest.raises(ri.ReverseImageError, match="No puedo leer"):
        ri.search_by_image(b"no es una imagen")
    with pytest.raises(ri.ReverseImageError, match="vacía"):
        ri.search_by_image(b"")


def test_redirect_to_private_address_is_refused() -> None:
    request = ri.urllib.request.Request("https://example.com/a.jpg")
    with pytest.raises(ValueError):
        ri._PublicOnlyRedirects().redirect_request(request, None, 302, "", {}, "http://169.254.169.254/latest")
