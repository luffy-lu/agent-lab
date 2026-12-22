"""Embedding 封装：入库用 embed，查询用 query_embed。"""

from __future__ import annotations

from functools import lru_cache

from fastembed import TextEmbedding

EMBEDDING_MODEL = "BAAI/bge-small-zh-v1.5"
EMBEDDING_DIM = 512


@lru_cache(maxsize=1)
def get_model() -> TextEmbedding:
    return TextEmbedding(model_name=EMBEDDING_MODEL)


def embed_documents(texts: list[str]) -> list[list[float]]:
    if not texts:
        return []
    return [vec.tolist() for vec in get_model().embed(texts)]


def embed_query(query: str) -> list[float]:
    return next(iter(get_model().query_embed(query))).tolist()