"""把 chunks_<strategy>.jsonl 写入 pgvector。"""

from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path

import psycopg
from pgvector import Vector
from pgvector.psycopg import register_vector

from src.rag.embed import embed_documents, embed_query


ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data" / "rag"
DB_URL = os.getenv(
    "RAG_DATABASE_URL",
    "postgresql://postgres:postgres@localhost:5432/postgres",
)

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS rag_chunks (
    id BIGSERIAL PRIMARY KEY,
    doc_id TEXT NOT NULL,
    strategy TEXT NOT NULL,
    chunk_id INTEGER NOT NULL,
    page_start INTEGER NOT NULL,
    page_end INTEGER NOT NULL,
    content TEXT NOT NULL,
    embedding VECTOR(512) NOT NULL,
    UNIQUE (doc_id, strategy, chunk_id)
)
"""


def connect() -> psycopg.Connection:
    conn = psycopg.connect(DB_URL, autocommit=True)
    register_vector(conn)
    return conn


def ensure_schema() -> None:
    with psycopg.connect(DB_URL, autocommit=True) as conn:
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
    with connect() as conn:
        conn.execute(SCHEMA_SQL)


def load_chunks(strategy: str) -> list[dict]:
    path = DATA_DIR / f"chunks_{strategy}.jsonl"
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def ingest(strategy: str = "fixed") -> int:
    chunks = load_chunks(strategy)
    ensure_schema()
    t0 = time.perf_counter()
    embeddings = embed_documents([c["content"] for c in chunks])
    rows = [
        (
            c["doc_id"], c["strategy"], c["chunk_id"],
            c["page_start"], c["page_end"], c["content"], Vector(vec),
        )
        for c, vec in zip(chunks, embeddings, strict=True)
    ]
    with connect() as conn:
        with conn.transaction():
            conn.execute("DELETE FROM rag_chunks WHERE strategy = %s", (strategy,))
            with conn.cursor() as cur:
                cur.executemany(
                    """
                    INSERT INTO rag_chunks
                        (doc_id, strategy, chunk_id, page_start, page_end, content, embedding)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """,
                    rows,
                )
    print(f"strategy={strategy} chunks={len(rows)} elapsed={time.perf_counter() - t0:.1f}s")
    return len(rows)

def search(query: str, top_k: int = 5, strategy: str = "fixed") -> list[dict]:
    query_vec = Vector(embed_query(query))
    sql = """
        SELECT doc_id, chunk_id, page_start, page_end, content,
               1 - (embedding <=> %s) AS score
        FROM rag_chunks
        WHERE strategy = %s
        ORDER BY embedding <=> %s
        LIMIT %s
    """
    with connect() as conn:
        rows = conn.execute(sql, (query_vec, strategy, query_vec, top_k)).fetchall()
    return [
        {
            "doc_id": row[0],
            "chunk_id": row[1],
            "page_start": row[2],
            "page_end": row[3],
            "content": row[4],
            "score": float(row[5]),
        }
        for row in rows
    ]

def replace_document_chunks(doc_id: str, strategy: str, chunks: list[dict]) -> int:
    """用一份文档的 chunks 替换它在 rag_chunks 里的向量。"""
    if not chunks:
        raise ValueError("没有可入库的 chunks")
    ensure_schema()
    embeddings = embed_documents([c["content"] for c in chunks])
    rows = [
        (
            doc_id, strategy, c["chunk_id"],
            c["page_start"], c["page_end"], c["content"], Vector(vec),
        )
        for c, vec in zip(chunks, embeddings, strict=True)
    ]
    with connect() as conn:
        with conn.transaction():
            conn.execute("DELETE FROM rag_chunks WHERE doc_id = %s", (doc_id,))
            with conn.cursor() as cur:
                cur.executemany(
                    """
                    INSERT INTO rag_chunks
                        (doc_id, strategy, chunk_id, page_start, page_end, content, embedding)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """,
                    rows,
                )
    return len(rows)


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)

    p_ingest = sub.add_parser("ingest")
    p_ingest.add_argument("--strategy", default="fixed")

    p_search = sub.add_parser("search")
    p_search.add_argument("query")
    p_search.add_argument("--strategy", default="fixed")
    p_search.add_argument("--top-k", type=int, default=5)
    args = parser.parse_args()

    if args.command == "ingest":
        ingest(args.strategy)
    else:
        hits = search(args.query, top_k=args.top_k, strategy=args.strategy)
        for rank, hit in enumerate(hits, start=1):
            snippet = " ".join(hit["content"].split())[:70]
            print(
                f"#{rank} score={hit['score']:.3f} "
                f"p.{hit['page_start']}-{hit['page_end']} | {snippet}"
            )


if __name__ == "__main__":
    main()