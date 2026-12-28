"""统一检索入口：vector / bm25 / hybrid / rerank 只换这一处。"""

from __future__ import annotations

import os

DEFAULT_STRATEGY = os.getenv("RAG_STRATEGY", "semantic")


def retrieve(
    query: str,
    top_k: int = 5,
    strategy: str = DEFAULT_STRATEGY,
    mode: str = "hybrid",
) -> list[dict]:
    if mode == "vector":
        from src.rag.store import search

        return search(query, top_k=top_k, strategy=strategy)
    if mode == "bm25":
        from src.rag.hybrid import bm25_search

        return bm25_search(query, top_k=top_k, strategy=strategy)
    if mode == "hybrid":
        from src.rag.hybrid import hybrid_search

        return hybrid_search(query, top_k=top_k, strategy=strategy)
    if mode == "rerank":
        from src.rag.rerank import rerank_search

        return rerank_search(query, top_k=top_k, strategy=strategy)
    raise ValueError(f"unknown retrieval mode: {mode}")