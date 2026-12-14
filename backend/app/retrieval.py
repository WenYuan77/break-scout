"""Hybrid product retrieval: BM25 keywords + dense embeddings, fused with RRF.

The catalog is tiny, so the vector index is a NumPy matrix and search is brute
force cosine similarity. The interface is what matters: swap ``_dense_scores``
for pgvector or FAISS and nothing above this module changes.

Embeddings are optional. Without ``fastembed`` installed (or with
``SCOUT_EMBEDDINGS=off``) the retriever degrades to BM25 only.
"""

from __future__ import annotations

import logging
import re
from typing import Any

import numpy as np
from rank_bm25 import BM25Okapi

from .catalog import Catalog
from .config import Settings

log = logging.getLogger(__name__)

_TOKEN = re.compile(r"[a-z0-9]+")
_STOP = frozenset(
    [
        "a",
        "about",
        "an",
        "and",
        "any",
        "are",
        "as",
        "at",
        "be",
        "but",
        "by",
        "can",
        "do",
        "does",
        "for",
        "from",
        "has",
        "have",
        "how",
        "i",
        "in",
        "is",
        "it",
        "its",
        "me",
        "my",
        "need",
        "of",
        "on",
        "or",
        "please",
        "some",
        "something",
        "tell",
        "that",
        "the",
        "their",
        "there",
        "this",
        "to",
        "want",
        "was",
        "what",
        "which",
        "with",
        "would",
        "you",
        "your",
        "looking",
        "show",
        "give",
        "get",
        "got",
        "find",
        "im",
    ]
)
RRF_K = 60
# Cosine similarity below which a product is not a plausible match for the query.
# Measured on this catalog with bge-small: real matches score 0.65+, off-catalog
# requests ("kayak paddle", "GPS watch", "drone") top out below 0.60.
DENSE_FLOOR = 0.60


def tokenize(text: str) -> list[str]:
    tokens = []
    for tok in _TOKEN.findall(text.lower()):
        if tok in _STOP:
            continue
        # A deliberately light stemmer: enough to match "tents" with "tent".
        if len(tok) > 3 and tok.endswith("ies"):
            tok = tok[:-3] + "y"
        elif len(tok) > 3 and tok.endswith("s") and not tok.endswith("ss"):
            tok = tok[:-1]
        tokens.append(tok)
    return tokens


def product_document(p: dict[str, Any]) -> str:
    specs = ". ".join(f"{k}: {v}" for k, v in p["specs"].items())
    return (
        f"{p['name']}. {p['category']}. {p['tagline']}. {p['description']} "
        f"Features: {'; '.join(p['features'])}. Best for: {', '.join(p['best_for'])}. {specs}"
    )


class Retriever:
    def __init__(self, catalog: Catalog, settings: Settings) -> None:
        self.catalog = catalog
        self.products = list(catalog.products)
        self.documents = [product_document(p) for p in self.products]
        self.bm25 = BM25Okapi([tokenize(d) for d in self.documents])
        self._embedder = None
        self._matrix: np.ndarray | None = None
        if settings.embeddings != "off":
            self._load_embeddings(settings)

    @property
    def mode(self) -> str:
        return "hybrid" if self._matrix is not None else "bm25"

    def _load_embeddings(self, settings: Settings) -> None:
        try:
            from fastembed import TextEmbedding

            self._embedder = TextEmbedding(model_name=settings.embedding_model)
            vectors = np.array(list(self._embedder.embed(self.documents)), dtype=np.float32)
            self._matrix = vectors / np.linalg.norm(vectors, axis=1, keepdims=True)
        except Exception as exc:  # missing package, no network for the model download, ...
            if settings.embeddings == "on":
                raise
            log.info("Embeddings unavailable (%s); retrieval is BM25 only.", exc)
            self._embedder = None
            self._matrix = None

    def _dense_scores(self, query: str) -> np.ndarray | None:
        if self._matrix is None or self._embedder is None:
            return None
        vec = np.array(next(iter(self._embedder.embed([query]))), dtype=np.float32)
        return self._matrix @ (vec / np.linalg.norm(vec))

    def search(
        self,
        query: str,
        *,
        category: str | None = None,
        max_price: float | None = None,
        in_stock_only: bool = False,
        k: int = 5,
    ) -> list[dict[str, Any]]:
        allowed = [
            i
            for i, p in enumerate(self.products)
            if (category is None or p["category"] == category)
            and (max_price is None or p["price"] <= max_price)
            and (not in_stock_only or p["stock"] > 0)
        ]
        if not allowed:
            return []

        sparse = self.bm25.get_scores(tokenize(query))
        rankings = [sorted(allowed, key=lambda i: -sparse[i])]
        dense = self._dense_scores(query)
        if dense is not None:
            rankings.append(sorted(allowed, key=lambda i: -dense[i]))

        # Reciprocal rank fusion: robust to the two scorers living on different scales.
        fused: dict[int, float] = {}
        for ranking in rankings:
            for rank, idx in enumerate(ranking):
                fused[idx] = fused.get(idx, 0.0) + 1.0 / (RRF_K + rank + 1)

        ordered = sorted(allowed, key=lambda i: -fused[i])
        # Nearest-neighbour search always returns something. Cut off implausible
        # matches so an off-catalog request comes back empty instead of arbitrary.
        if dense is not None:
            ordered = [i for i in ordered if dense[i] >= DENSE_FLOOR]
        else:
            ordered = [i for i in ordered if sparse[i] > 0]
        return [self.products[i] for i in ordered[:k]]
