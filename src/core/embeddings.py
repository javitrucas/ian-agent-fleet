"""Lightweight embedding helpers (cosine similarity + zero-dependency deterministic fallback vector)."""

from __future__ import annotations

import hashlib
import math
import re

_WORD_RE = re.compile(r"[a-z0-9áéíóúüñ]+", re.IGNORECASE)


def local_semantic_vector(text: str, dim: int = 96) -> list[float]:
    """Deterministic normalized bag-of-words + character-trigram hash projection for offline similarity."""
    vec = [0.0] * dim
    cleaned = (text or "").lower().strip()
    if not cleaned:
        return vec

    tokens = _WORD_RE.findall(cleaned)
    for tok in tokens:
        idx = int.from_bytes(hashlib.blake2b(tok.encode("utf-8"), digest_size=4).digest(), "little") % dim
        vec[idx] += 2.0
        if len(tok) >= 4:
            for i in range(len(tok) - 2):
                tri = tok[i : i + 3]
                tidx = int.from_bytes(hashlib.blake2b(tri.encode("utf-8"), digest_size=4).digest(), "little") % dim
                vec[tidx] += 0.7

    norm = math.sqrt(sum(v * v for v in vec))
    if norm <= 1e-9:
        return vec
    return [round(v / norm, 6) for v in vec]


def cosine_similarity(a: list[float], b: list[float]) -> float:
    """Compute cosine similarity between two embedding vectors of equal length."""
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na <= 1e-9 or nb <= 1e-9:
        return 0.0
    return float(dot / (na * nb))
