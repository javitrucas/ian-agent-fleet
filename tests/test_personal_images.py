"""Fotos propias en el vault: orden, resolución de nombres como Obsidian y límites de seguridad. Sin red."""

import io
import logging
import os
import urllib.request
import urllib.response
from email.message import Message

import pytest

from src.tools import _http_cache, personal_images
from src.tools.personal_images import PersonalImagesError, find_personal_images

PNG = b"\x89PNG\r\n\x1a\n"


@pytest.fixture
def vault(tmp_path):
    root = tmp_path / "vault"
    root.mkdir()
    return root


def put(root, rel, content=b"", mtime=None):
    """Images carry their own path, so each result can be told apart."""
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content.encode() if isinstance(content, str) else content or PNG + rel.encode())
    if mtime:
        os.utime(path, (mtime, mtime))
    return path


def find(vault, query, limit=12):
    return find_personal_images(query, limit, vault_path=vault)


def files(found):
    return [image.data.removeprefix(PNG).decode() for image in found]


@pytest.fixture
def web(monkeypatch):
    """Answers below urllib's openers, so the real redirect handling runs."""
    pages: dict[str, tuple[int, dict, bytes]] = {}
    asked: list[str] = []

    def respond(_self, request):
        asked.append(request.full_url)
        code, headers, body = pages[request.full_url]
        message = Message()
        for name, value in headers.items():
            message[name] = value
        response = urllib.response.addinfourl(io.BytesIO(body), message, request.full_url, code)
        response.msg = ""
        return response

    monkeypatch.setattr(urllib.request.HTTPSHandler, "https_open", respond)
    monkeypatch.setattr(urllib.request.HTTPHandler, "http_open", respond)
    monkeypatch.setattr(_http_cache.socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("93.184.216.34", 0))])
    return pages, asked


def test_ranking_by_where_the_word_appears(vault):
    for name in ("a", "b", "c", "d", "moto", "otra"):
        put(vault, f"img/{name}.png")
    put(vault, "Diario.md", (
        "![[otra.png]]\n\n## Viaje\nCon la moto por la costa\n![[a.png]]\n\n## La moto\n![[b.png]]\n\n## Más\n![Mi moto](img/c.png)\n"
    ))
    put(vault, "Moto.md", "![[d.png]]")
    found = find(vault, "enséñame la foto de mi MOTO")
    assert files(found) == ["img/moto.png", "img/c.png", "img/b.png", "img/d.png", "img/a.png"]
    assert [(image.title, image.note) for image in found[:2]] == [("moto", ""), ("Mi moto", "Diario.md")]
    assert len(find(vault, "moto", limit=2)) == 2


def test_accents_plurals_and_half_of_the_words(vault):
    put(vault, "jardin_otono.png")
    assert files(find(vault, "jardines en otoño")) == ["jardin_otono.png"]
    assert files(find(vault, "jardín")) == ["jardin_otono.png"]
    assert find(vault, "jardín nevado enero") == []


def test_empty_query_returns_the_most_recently_modified(vault):
    put(vault, "vieja.png", mtime=1_000)
    put(vault, "nueva.png", mtime=3_000)
    put(vault, "media.png", mtime=2_000)
    put(vault, "Nota.md", "![[media.png]]")
    found = find(vault, "mis fotos", limit=2)
    assert files(found) == ["nueva.png", "media.png"]
    assert [image.note for image in found] == ["", "Nota.md"]


@pytest.mark.parametrize("embed,expected", [
    ("![[Pizarra.PNG|300]]", "_assets/2026-12/pizarra.png"),
    ("![[2026-12/pizarra.png]]", "_assets/2026-12/pizarra.png"),
    ("![[copia.png]]", "notas/copia.png"),
    ("![[otra/copia.png]]", "otra/copia.png"),
    ("![x](mi%20foto%20(1).png)", "notas/mi foto (1).png"),
    ("![x](<mi foto (1).png>)", "notas/mi foto (1).png"),
    ("![x](../otra/copia.png)", "otra/copia.png"),
])
def test_embeds_resolve_like_obsidian(vault, embed, expected):
    for rel in ("_assets/2026-12/pizarra.png", "notas/copia.png", "otra/copia.png", "notas/mi foto (1).png"):
        put(vault, rel)
    put(vault, "notas/Reforma.md", embed)
    found = find(vault, "reforma")
    assert files(found) == [expected]
    assert found[0].note == "notas/Reforma.md"


def test_size_is_not_a_title_and_code_is_not_an_embed(vault):
    put(vault, "plano.png")
    put(vault, "ejemplo.png")
    put(vault, "Reforma.md", "![[plano.png|300x200]]\n```\n![[ejemplo.png]]\n```\n")
    assert [image.title for image in find(vault, "reforma")] == ["plano"]


def test_nothing_leaves_the_vault(vault, tmp_path):
    outside = put(tmp_path, "fuera/secreto.png")
    (vault / "secreto_enlace.png").symlink_to(outside)
    (vault / "carpeta").symlink_to(outside.parent, target_is_directory=True)
    put(vault, "Secreto.md", (
        f"![a](../fuera/secreto.png)\n![b]({outside})\n![[../fuera/secreto.png]]\n![[secreto_enlace.png]]\n"
        "![[carpeta/secreto.png]]\n![c](%2e%2e/fuera/secreto.png)\n![d](file:///etc/secreto.png)\n"
    ))
    assert find(vault, "secreto") == []


def test_hidden_folders_and_templates_are_skipped(vault):
    hidden = put(vault, ".trash/gato.png")
    put(vault, "_templates/gato.png")
    put(vault, ".obsidian/Gato.md", "![[visible.png]]")
    put(vault, "visible.png")
    (vault / "gato_enlace.png").symlink_to(hidden)
    put(vault, "Nota.md", "![gato](.trash/gato.png)")
    assert find(vault, "gato") == []


def test_only_real_images_within_the_size_cap(vault, monkeypatch):
    put(vault, "perro1.png", "<svg onload=alert(1)>")
    put(vault, "perro2.svg", "<svg/>")
    with pytest.raises(PersonalImagesError, match="formato"):
        find(vault, "perro")
    monkeypatch.setattr(personal_images, "MAX_IMAGE_BYTES", 40)
    put(vault, "perro3.png", PNG + b"x" * 40)
    put(vault, "perro4.png", PNG + b"ok")
    assert files(find(vault, "perro", limit=1)) == ["ok"]


def test_remote_images_follow_checked_redirects(vault, web):
    pages, asked = web
    pages["https://fotos.example/playa.png?sig=1"] = (302, {"Location": "https://cdn.example/x"}, b"")
    pages["https://cdn.example/x"] = (200, {}, PNG + b"mar")
    put(vault, "Verano.md", "![](https://fotos.example/playa.png?sig=1)")
    found = find(vault, "playa")
    assert files(found) == ["mar"]
    assert (found[0].title, found[0].note) == ("playa", "Verano.md")
    assert len(asked) == 2


@pytest.mark.parametrize("url", [
    "http://127.0.0.1/playa.png", "http://localhost/playa.png", "http://169.254.169.254/playa.png", "http://[::1/playa.png",
])
def test_unsafe_remote_urls_are_never_requested(vault, web, url):
    pages, asked = web
    put(vault, "Verano.md", f"![playa]({url})")
    with pytest.raises(PersonalImagesError):
        find(vault, "playa")
    assert asked == []


def test_redirect_to_a_private_address_is_blocked(vault, web, caplog):
    caplog.set_level(logging.DEBUG)
    pages, asked = web
    pages["https://fotos.example/playa.png"] = (302, {"Location": "http://10.0.0.1/playa.png"}, b"")
    put(vault, "Verano.md", "texto-privado\n![playa](https://fotos.example/playa.png)")
    with pytest.raises(PersonalImagesError):
        find(vault, "playa")
    assert asked == ["https://fotos.example/playa.png"]
    assert "texto-privado" not in caplog.text and "fotos.example" not in caplog.text


def test_remote_size_cap(vault, web, monkeypatch):
    pages, _ = web
    monkeypatch.setattr(personal_images, "MAX_IMAGE_BYTES", 40)
    pages["https://fotos.example/playa.png"] = (200, {}, PNG + b"x" * 40)
    put(vault, "Verano.md", "![playa](https://fotos.example/playa.png)")
    with pytest.raises(PersonalImagesError):
        find(vault, "playa")


def test_nothing_found_and_missing_vault(vault):
    put(vault, "Rara.md", "---\nfecha: 2026-13-45\n---\n![[no_existe.png]]")
    assert find(vault, "rara") == []
    for missing in (vault / "nada", ""):
        with pytest.raises(PersonalImagesError, match="carpeta de las notas"):
            find_personal_images("gato", 3, vault_path=missing)
