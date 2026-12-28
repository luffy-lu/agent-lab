"""BM25 关键词检索与向量检索的 RRF 融合。"""

from __future__ import annotations

import logging
import re

import jieba
from rank_bm25 import BM25Okapi

from src.rag.store import connect, search as vector_search

jieba.setLogLevel(logging.ERROR)
TOKEN_RE = re.compile(r"[0-9A-Za-z\u4e00-\u9fff]")


def tokenize(text: str) -> list[str]:
    return [word.lower() for word in jieba.lcut_for_search(text) if TOKEN_RE.search(word)]


def _all_chunks(strategy: str) -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT doc_id, chunk_id, page_start, page_end, content
            FROM rag_chunks
            WHERE strategy = %s
            ORDER BY doc_id, chunk_id
            """,
            (strategy,),
        ).fetchall()
    return [
        {
            "doc_id": row[0],
            "chunk_id": row[1],
            "page_start": row[2],
            "page_end": row[3],
            "content": row[4],
        }
        for row in rows
    ]


def bm25_search(query: str, top_k: int = 10, strategy: str = "semantic") -> list[dict]:
    chunks = _all_chunks(strategy)
    if not chunks:
        return []
    corpus = [tokenize(chunk["content"]) for chunk in chunks]
    bm25 = BM25Okapi(corpus)
    scores = bm25.get_scores(tokenize(query))
    order = sorted(range(len(chunks)), key=lambda i: scores[i], reverse=True)[:top_k]
    return [
        {**chunks[i], "score": float(scores[i])}
        for i in order
        if scores[i] > 0
    ]


def rrf_fuse(result_lists: list[list[dict]], *, k: int = 60, top_k: int = 5) -> list[dict]:
    """Reciprocal Rank Fusion：只看名次，不看不同检索器的原始分数。"""
    fused: dict[tuple[str, int], float] = {}
    items: dict[tuple[str, int], dict] = {}
    for hits in result_lists:
        for rank, hit in enumerate(hits, start=1):
            key = (hit["doc_id"], hit["chunk_id"])
            fused[key] = fused.get(key, 0.0) + 1.0 / (k + rank)
            items[key] = hit
    ranked = sorted(fused, key=lambda key: (-fused[key], key))[:top_k]
    return [{**items[key], "rrf_score": fused[key]} for key in ranked]


def hybrid_search(
    query: str,
    top_k: int = 5,
    strategy: str = "semantic",
    candidate_k: int = 20,
) -> list[dict]:
    vector_hits = vector_search(query, top_k=candidate_k, strategy=strategy)
    bm25_hits = bm25_search(query, top_k=candidate_k, strategy=strategy)
    return rrf_fuse([vector_hits, bm25_hits], top_k=top_k)