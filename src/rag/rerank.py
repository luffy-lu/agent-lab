"""用本地 cross-encoder 对 hybrid 召回的候选重新打分。"""

from __future__ import annotations

from functools import lru_cache

from fastembed.rerank.cross_encoder import TextCrossEncoder

from src.rag.hybrid import hybrid_search

RERANK_MODEL = "BAAI/bge-reranker-v2-m3-int8"
RERANK_CANDIDATES = 30


@lru_cache(maxsize=1)
def get_reranker() -> TextCrossEncoder:
    return TextCrossEncoder(model_name=RERANK_MODEL)


def rerank_hits(query: str, hits: list[dict], top_k: int = 5) -> list[dict]:
    if not hits:
        return []
    scores = list(get_reranker().rerank(query, [hit["content"] for hit in hits]))
    scored = sorted(zip(hits, scores), key=lambda pair: pair[1], reverse=True)[:top_k]
    return [{**hit, "rerank_score": float(score)} for hit, score in scored]


def rerank_search(
    query: str,
    top_k: int = 5,
    strategy: str = "semantic",
    candidates: int = RERANK_CANDIDATES,
) -> list[dict]:
    fetched = hybrid_search(query, top_k=candidates, strategy=strategy, candidate_k=candidates)
    return rerank_hits(query, fetched, top_k=top_k)