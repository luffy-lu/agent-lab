"""把 pages.jsonl 切成带页码元数据的 chunks_<strategy>.jsonl。"""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict, dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data" / "rag"
PAGES_PATH = DATA_DIR / "pages.jsonl"

CHUNK_SIZE = 400
CHUNK_OVERLAP = 80


@dataclass
class Chunk:
    doc_id: str
    strategy: str
    chunk_id: int
    page_start: int
    page_end: int
    content: str


def _slice_text(text: str, size: int, overlap: int) -> list[str]:
    if size <= overlap:
        raise ValueError("CHUNK_SIZE 必须大于 CHUNK_OVERLAP")
    pieces: list[str] = []
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        piece = text[start:end].strip()
        if piece:
            pieces.append(piece)
        if end == len(text):
            break
        start = end - overlap
    return pieces


def fixed_chunks(
    pages: list[dict],
    *,
    doc_id: str = "source",
    size: int = CHUNK_SIZE,
    overlap: int = CHUNK_OVERLAP,
) -> list[Chunk]:
    """固定字符窗口，窗口可以跨页。"""
    offsets: list[tuple[int, int, int]] = []
    cursor = 0
    for page in pages:
        block = page["text"].strip()
        offsets.append((cursor, cursor + len(block), page["page"]))
        cursor += len(block) + 2
    text = "\n\n".join(p["text"].strip() for p in pages)

    chunks: list[Chunk] = []
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        content = text[start:end].strip()
        if content:
            hit_pages = [p for a, b, p in offsets if a < end and b > start]
            chunks.append(
                Chunk(
                    doc_id=doc_id,
                    strategy="fixed",
                    chunk_id=len(chunks),
                    page_start=min(hit_pages),
                    page_end=max(hit_pages),
                    content=content,
                )
            )
        if end == len(text):
            break
        start = end - overlap
    return chunks


def load_pages(path: Path = PAGES_PATH) -> list[dict]:
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def save_chunks(chunks: list[Chunk], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for chunk in chunks:
            f.write(json.dumps(asdict(chunk), ensure_ascii=False) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("strategy", nargs="?", default="fixed", choices=["fixed"])
    args = parser.parse_args()
    pages = load_pages()
    chunks = fixed_chunks(pages)
    out = DATA_DIR / f"chunks_{args.strategy}.jsonl"
    save_chunks(chunks, out)
    print(f"strategy={args.strategy} chunks={len(chunks)} -> {out}")


if __name__ == "__main__":
    main()