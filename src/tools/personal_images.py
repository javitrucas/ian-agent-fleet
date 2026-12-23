"""Find the user's own images in the Obsidian vault: embeds in notes and loose image files. Read-only."""

from __future__ import annotations

import logging
import os
import posixpath
import re
import time
import unicodedata
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator

from src.tools._http_cache import validate_public_http_url
from src.tools.obsidian import _parse_frontmatter

log = logging.getLogger(__name__)

MAX_IMAGE_BYTES = 8 * 1024 * 1024
_MAX_NOTE_BYTES = 2 * 1024 * 1024
_TOTAL_SEC = 15.0
_SCAN_SEC = 9.0  # the rest is kept for loading and downloads
_REQUEST_SEC = 5.0
_WORKERS = 6
_MAX_LIMIT = 12
_USER_AGENT = "Mozilla/5.0 (compatible; image-preview)"

_EXTENSIONS = frozenset({".jpg", ".jpeg", ".png", ".webp", ".gif"})
_STOPWORDS = frozenset(
    "a al con de del el en ese esa este esta la las lo los me mi mis para por que se su sus tengo tiene un una unos unas y "
    "ensename muestrame ver foto fotos fotografia fotografias imagen imagenes nota notas obsidian".split()
)
_WIKI_EMBED_RE = re.compile(r"!\[\[([^\]|#]+)(?:[|#]([^\]]*))?\]\]")
_MD_EMBED_RE = re.compile(r"!\[([^\]]*)\]\(\s*(?:<([^>]+)>|((?:[^()\s]|\([^()\s]*\))+))[^)]*\)")

# How much a query word counts depending on where it appears.
_FILENAME, _ALT, _HEADING, _NOTE, _NEARBY = 5.0, 4.0, 3.0, 2.0, 1.0


class PersonalImagesError(Exception):
    """Spanish message that can be said to the user as is."""


@dataclass(frozen=True)
class FoundImage:
    title: str
    note: str  # vault-relative path of the note that embeds it, "" if none
    data: bytes


@dataclass
class _Candidate:
    location: str | Path  # remote URL or file inside the vault
    title: str
    modified: float
    score: float = 0.0
    note: str = ""


def find_personal_images(query: str, limit: int, *, vault_path: str | Path) -> list[FoundImage]:
    """Best matches first, or the most recently modified ones if the query is empty. Blocks for 15 s at most."""
    root = Path(vault_path).resolve() if str(vault_path or "").strip() else None
    if root is None or not root.is_dir():
        raise PersonalImagesError("No encuentro la carpeta de las notas.")
    start = time.monotonic()
    words = [word for word in dict.fromkeys(_tokens(query)) if word not in _STOPWORDS]
    candidates = _candidates(root, words, start + _SCAN_SEC)
    found = _load(candidates, max(1, min(_MAX_LIMIT, int(limit))), start + _TOTAL_SEC)
    if candidates and not found:
        raise PersonalImagesError("He encontrado imágenes, pero no se han podido abrir o su formato no se puede mostrar.")
    return found


# --------------------------------------------------------------------------------------
# Matching
# --------------------------------------------------------------------------------------


def _tokens(text: str) -> list[str]:
    decomposed = unicodedata.normalize("NFD", (text or "").lower())
    return re.findall(r"[^\W_]+", "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn"))


def _matches(word: str, token: str) -> bool:
    if word == token:
        return True
    # Plurals and shortened words: «motos» finds «moto», «cumple» finds «cumpleaños».
    return (len(word) >= 4 and token.startswith(word)) or (
        len(token) >= 4 and word.startswith(token) and len(word) - len(token) <= 2
    )


def _score(words: list[str], *fields: tuple[float, str]) -> float:
    """Average of each word's best field; 0 unless at least half of the words appear."""
    if not words:
        return 0.0
    tokens = [(weight, set(_tokens(text))) for weight, text in fields]
    best = [max((w for w, found in tokens if any(_matches(word, t) for t in found)), default=0.0) for word in words]
    return sum(best) / len(best) if 2 * sum(1 for value in best if value) >= len(best) else 0.0


# --------------------------------------------------------------------------------------
# Vault
# --------------------------------------------------------------------------------------


def _key(path: str) -> str:
    # Synced vaults mix composed and decomposed accents in file names.
    return unicodedata.normalize("NFC", path).lower()


def _allowed(parts: tuple[str, ...]) -> bool:
    """Same rule as the vault service: nothing hidden (trash and Git included) and no templates."""
    return not any(part.startswith(".") for part in parts) and parts[:1] != ("_templates",)


def _vault_files(root: Path, deadline: float) -> tuple[dict[str, Path], list[Path]]:
    """Images by normalized relative path, and notes. Links that resolve outside the vault are left out."""
    images: dict[str, Path] = {}
    notes: list[Path] = []
    for folder, dirs, files in os.walk(root):  # does not follow linked folders
        if time.monotonic() > deadline:
            break
        base = Path(folder).relative_to(root)
        dirs[:] = sorted(d for d in dirs if _allowed((*base.parts, d)))
        for name in sorted(files):
            suffix = posixpath.splitext(name)[1].lower()
            if name.startswith(".") or (suffix != ".md" and suffix not in _EXTENSIONS):
                continue
            real = Path(folder, name).resolve()
            if not real.is_relative_to(root) or not _allowed(real.relative_to(root).parts) or not real.is_file():
                continue
            if suffix == ".md":
                notes.append(Path(folder, name))
            else:
                images[_key((base / name).as_posix())] = real
    return images, notes


def _embeds(body: str) -> Iterator[tuple[str, str, str, str]]:
    """(target, alt text, heading, surrounding text) of every embed outside code blocks."""
    heading = previous = ""
    fenced = False
    lines = body.splitlines()
    for i, line in enumerate(lines):
        text = line.strip()
        if text.startswith(("```", "~~~")):
            fenced = not fenced
        if fenced or not text:
            continue
        if re.match(r"#{1,6}\s", text):
            heading, previous = text.lstrip("# "), ""
            continue
        found = [(m[1], m[2] or "") for m in _WIKI_EMBED_RE.finditer(text)]
        for m in _MD_EMBED_RE.finditer(text):
            target = m[2] or m[3]
            found.append((target if _is_remote(target) else urllib.parse.unquote(target), m[1]))
        if not found:
            previous = text
            continue
        # The next line, plus the quoted visual analysis Ian writes below his own attachments.
        after = lines[i + 1 : i + 2]
        for below in lines[i + 2 : i + 14]:
            if not below.startswith(">"):
                break
            after.append(below)
        around = _MD_EMBED_RE.sub(" ", _WIKI_EMBED_RE.sub(" ", text))
        nearby = " ".join([previous, around, *(a for a in after if not a.startswith("#") and "![" not in a)])
        for target, alt in found:
            # «|300» and «|300x200» are sizes, not text.
            alt = " ".join(part.strip() for part in alt.split("|") if not re.fullmatch(r"\s*\d+(x\d+)?\s*", part))
            yield target.strip(), alt.strip(), heading, nearby


def _is_remote(target: str) -> bool:
    return target.strip().lower().startswith(("http://", "https://"))


def _resolve(target: str, folder: str, images: dict[str, Path], by_name: dict[str, list[str]]) -> Path | None:
    """Only files already listed can be reached, whatever the link says."""
    rel = _key(target.replace("\\", "/")).lstrip("/")
    for path in (posixpath.join(_key(folder), rel), rel):
        if (real := images.get(posixpath.normpath(path))) is not None:
            return real
    if ".." in rel.split("/"):
        return None
    # Like Obsidian, a name is enough: the longest matching path wins, then the note's folder, then the shortest path.
    options = by_name.get(posixpath.basename(rel), [])
    return images[min(options, key=lambda p: (
        not f"/{p}".endswith(f"/{rel}"), posixpath.dirname(p) != _key(folder), p.count("/"), p,
    ))] if options else None


def _candidates(root: Path, words: list[str], deadline: float) -> list[_Candidate]:
    images, notes = _vault_files(root, deadline)
    by_name: dict[str, list[str]] = {}
    best: dict[str | Path, _Candidate] = {}
    for rel, real in images.items():
        by_name.setdefault(posixpath.basename(rel), []).append(rel)
        try:
            modified = real.stat().st_mtime
        except OSError:
            modified = 0.0
        best[real] = _Candidate(real, real.stem, modified, _score(words, (_FILENAME, real.stem)))

    for note in notes:
        if time.monotonic() > deadline:
            log.warning("Búsqueda de imágenes en las notas incompleta por tiempo")
            break
        try:
            stat = note.stat()
            if stat.st_size > _MAX_NOTE_BYTES:
                continue
            raw = note.read_text(encoding="utf-8", errors="replace")
            if "![" not in raw:
                continue
            meta, body = _parse_frontmatter(raw)
        except (OSError, ValueError):  # ValueError: impossible dates in the frontmatter
            continue
        rel_note = note.relative_to(root)
        about = " ".join([note.stem, *(str(meta.get(key) or "") for key in ("title", "aliases"))])
        for target, alt, heading, nearby in _embeds(body):
            location: str | Path | None
            if _is_remote(target):
                location = target
                name = posixpath.basename(re.split(r"[?#]", target.split("://", 1)[1])[0])
                stem = posixpath.splitext(urllib.parse.unquote(name))[0]
            else:
                location = _resolve(target, rel_note.parent.as_posix(), images, by_name)
                if location is None:
                    continue
                stem = location.stem
            score = _score(words, (_FILENAME, stem), (_ALT, alt), (_HEADING, heading), (_NOTE, about), (_NEARBY, nearby))
            known = best.get(location)
            if known is None:
                known = best[location] = _Candidate(location, stem, stat.st_mtime)
            if not known.note or score > known.score:
                known.score, known.note, known.title = score, rel_note.as_posix(), alt or stem or note.stem

    found = [item for item in best.values() if item.score or not words]
    return sorted(found, key=lambda item: (-item.score, -item.modified))


# --------------------------------------------------------------------------------------
# Loading
# --------------------------------------------------------------------------------------


class _PublicOnlyRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001, ANN201
        validate_public_http_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _download(url: str, deadline: float) -> bytes:
    request = urllib.request.Request(validate_public_http_url(url), headers={"User-Agent": _USER_AGENT, "Accept": "image/*"})
    timeout = max(0.1, min(_REQUEST_SEC, deadline - time.monotonic()))
    data = bytearray()
    with urllib.request.build_opener(_PublicOnlyRedirects).open(request, timeout=timeout) as response:
        while len(data) <= MAX_IMAGE_BYTES and (chunk := response.read1(65536)):
            data += chunk
            if time.monotonic() > deadline:  # a slow drip never trips the socket timeout
                raise TimeoutError
    return bytes(data)


def _is_image(data: bytes) -> bool:
    return data.startswith((b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n", b"GIF87a", b"GIF89a")) or (
        data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    )


def _open(item: _Candidate, deadline: float) -> FoundImage | None:
    try:
        if isinstance(item.location, Path):
            with item.location.open("rb") as file:
                data = file.read(MAX_IMAGE_BYTES + 1)
        else:
            data = _download(item.location, deadline)
    except Exception as exc:  # only the type: messages may carry private links
        log.debug("Imagen personal descartada: %s", type(exc).__name__)
        return None
    if len(data) > MAX_IMAGE_BYTES or not _is_image(data):
        return None
    return FoundImage(re.sub(r"[_\s]+", " ", item.title).strip()[:120], item.note, data)


def _load(candidates: list[_Candidate], limit: int, deadline: float) -> list[FoundImage]:
    """Open the best candidates in order, replacing the ones that fail with the next."""
    found: list[FoundImage] = []
    queue = candidates[: limit * 4]
    pool = ThreadPoolExecutor(_WORKERS, thread_name_prefix="personal-images")
    try:
        while queue and len(found) < limit and (left := deadline - time.monotonic()) > 0:
            missing = limit - len(found)
            batch: list[Any] = [pool.submit(_open, item, deadline) for item in queue[:missing]]
            queue = queue[missing:]
            done, _ = wait(batch, timeout=left)
            found += [image for future in batch if future in done and (image := future.result()) is not None]
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return found
