"""Deterministic local text embeddings (feature hashing, no GPU or API).

Good enough to retrieve similar past experiments by vocabulary. A model-based
embedder can replace :func:`embed` without schema changes as long as it
returns EMBEDDING_DIM floats.
"""
from __future__ import annotations

import hashlib
import math

from ..agents.text import content_tokens
from ..db import EMBEDDING_DIM


def embed(text: str) -> list[float]:
    vec = [0.0] * EMBEDDING_DIM
    toks = content_tokens(text)
    grams = toks + [f"{a}_{b}" for a, b in zip(toks, toks[1:], strict=False)]
    for g in grams:
        h = int(hashlib.md5(g.encode(), usedforsecurity=False).hexdigest(), 16)
        vec[h % EMBEDDING_DIM] += 1.0 if (h >> 8) & 1 else -1.0
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


def cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=False))
