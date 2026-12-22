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

from src.rag.embed import embed_documents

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


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["ingest"])
    parser.add_argument("--strategy", default="fixed")
    args = parser.parse_args()
    if args.command == "ingest":
        ingest(args.strategy)


if __name__ == "__main__":
    main()