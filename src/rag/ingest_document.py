"""把上传目录中的一个 PDF 摄入当前生效的检索索引。"""

from __future__ import annotations

import os
from dataclasses import asdict
from pathlib import Path

from src.rag.chunk import fixed_chunks, heading_chunks, semantic_chunks
from src.rag.load import load_pages
from src.rag.store import replace_document_chunks

UPLOAD_DIR = Path(os.getenv("UPLOAD_DIR", "uploads"))
STRATEGY = os.getenv("RAG_STRATEGY", "semantic")
CHUNKERS = {
    "fixed": fixed_chunks,
    "heading": heading_chunks,
    "semantic": semantic_chunks,
}


def ingest_document(doc_id: str) -> dict:
    pdf_path = UPLOAD_DIR / f"{doc_id}.pdf"
    if not pdf_path.exists():
        raise FileNotFoundError(f"PDF 不存在: {pdf_path}")
    pages = load_pages(pdf_path)
    if not pages:
        raise ValueError("PDF 没有可抽取的文字（可能是扫描件）")
    chunks = CHUNKERS[STRATEGY](pages, doc_id=doc_id)
    count = replace_document_chunks(doc_id, STRATEGY, [asdict(chunk) for chunk in chunks])
    return {"pages": len(pages), "chunks": count}