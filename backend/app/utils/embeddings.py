"""Text embeddings via the configured LLM gateway, for requirement de-duplication.

The gateway (``LLM_BASE_URL``) exposes an OpenAI-compatible ``/embeddings`` endpoint; the model comes
from ``LLM_EMBEDDING_MODEL``. Every entry point degrades instead of raising: when the gateway is
unreachable, unconfigured, or the model does not support embeddings, ``embed_texts`` and
``similar_pairs`` return ``None`` so callers can fall back to a lexical comparison.
"""

from __future__ import annotations

import math
from typing import List, Optional, Tuple

from app.config import Config
from app.utils.logger import get_logger

logger = get_logger(__name__)


def _client():
    """An OpenAI-compatible client pointed at the gateway, or None when embeddings are unavailable."""
    if not Config.LLM_API_KEY:
        return None
    try:
        from openai import OpenAI
    except Exception:  # noqa: BLE001 - the SDK is optional at runtime
        return None
    return OpenAI(api_key=Config.LLM_API_KEY, base_url=Config.LLM_BASE_URL)


def embed_texts(texts: List[str], *, client=None, model: Optional[str] = None) -> Optional[List[List[float]]]:
    """Embed each text, or None if the gateway cannot (so the caller falls back to lexical overlap)."""
    cleaned = [(t or "").strip() for t in texts]
    if not cleaned:
        return []
    oc = client or _client()
    if oc is None:
        return None
    try:
        resp = oc.embeddings.create(model=model or Config.LLM_EMBEDDING_MODEL, input=cleaned)
        return [list(item.embedding) for item in resp.data]
    except Exception as exc:  # noqa: BLE001 - dedup is best-effort
        logger.warning("Embedding request failed (%s); falling back to lexical overlap", exc)
        return None


def cosine(a: List[float], b: List[float]) -> float:
    """Cosine similarity of two vectors (0.0 when either is empty)."""
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def similar_pairs(
    texts: List[str], *, threshold: float = 0.86, client=None
) -> Optional[List[Tuple[int, int, float]]]:
    """Index pairs whose embeddings are at least ``threshold`` similar, or None when embeddings fail."""
    vecs = embed_texts(texts, client=client)
    if vecs is None:
        return None
    pairs: List[Tuple[int, int, float]] = []
    for i in range(len(vecs)):
        for j in range(i + 1, len(vecs)):
            sim = cosine(vecs[i], vecs[j])
            if sim >= threshold:
                pairs.append((i, j, sim))
    return pairs
