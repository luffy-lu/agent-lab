"""把 pages.jsonl 切成带页码元数据的 chunks_<strategy>.jsonl。"""

from __future__ import annotations

import re
import argparse
import json
from dataclasses import asdict, dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data" / "rag"
PAGES_PATH = DATA_DIR / "pages.jsonl"

CHUNK_SIZE = 400
CHUNK_OVERLAP = 80
SEMANTIC_THRESHOLD = 0.55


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

HEADING_RE = re.compile(
    r"^(?:第[一二三四五六七八九十百0-9]+[章节篇]"
    r"|[一二三四五六七八九十]+、"
    r"|（[一二三四五六七八九十]+）"
    r"|\d+(?:\.\d+)+[、.．\s])"
)


def heading_chunks(
    pages: list[dict],
    *,
    doc_id: str = "source",
    size: int = CHUNK_SIZE,
    overlap: int = CHUNK_OVERLAP,
) -> list[Chunk]:
    """按页内标题边界切；标题放进 content，超长小节再按窗口切。"""
    chunks: list[Chunk] = []
    for page in pages:
        page_no = page["page"]
        heading = ""
        body: list[str] = []

        def flush() -> None:
            nonlocal body
            text = "\n".join(body).strip()
            body = []
            if not text:
                return
            content = f"{heading}\n{text}" if heading else text
            for piece in _slice_text(content, size, overlap):
                chunks.append(
                    Chunk(doc_id, "heading", len(chunks), page_no, page_no, piece)
                )

        for raw in page["text"].splitlines():
            line = raw.strip()
            if not line:
                continue
            looks_like_heading = (
                len(line) <= 50
                and HEADING_RE.match(line) is not None
                and not line.endswith(("。", "；", "，", ".", ","))
            )
            if looks_like_heading:
                flush()
                heading = line
            else:
                body.append(line)
        flush()
    return chunks

# 加 semantic 切片
SENTENCE_RE = re.compile(r"[^。！？!?；;]+[。！？!?；;]?")


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = sum(x * x for x in a) ** 0.5
    nb = sum(y * y for y in b) ** 0.5
    return dot / (na * nb) if na and nb else 0.0


def semantic_chunks(
    pages: list[dict],
    *,
    doc_id: str = "source",
    size: int = CHUNK_SIZE,
    threshold: float = SEMANTIC_THRESHOLD,
) -> list[Chunk]:
    """相邻句子相似度低于 threshold 时切块；单块不超过 size 字符。"""
    from src.rag.embed import embed_documents

    sentences: list[dict] = []
    for page in pages:
        for match in SENTENCE_RE.finditer(page["text"]):
            text = match.group(0).strip()
            if not text:
                continue
            for piece in _slice_text(text, size, 0):
                sentences.append({"page": page["page"], "text": piece})
    if not sentences:
        return []

    vectors = embed_documents([s["text"] for s in sentences])
    chunks: list[Chunk] = []
    current = [sentences[0]]
    current_len = len(sentences[0]["text"])

    def flush() -> None:
        content = " ".join(s["text"] for s in current).strip()
        if content:
            chunks.append(
                Chunk(
                    doc_id,
                    "semantic",
                    len(chunks),
                    current[0]["page"],
                    current[-1]["page"],
                    content,
                )
            )

    for i in range(1, len(sentences)):
        sentence = sentences[i]
        similarity = cosine(vectors[i - 1], vectors[i])
        if current_len + 1 + len(sentence["text"]) > size or similarity < threshold:
            flush()
            current = [sentence]
            current_len = len(sentence["text"])
        else:
            current.append(sentence)
            current_len += 1 + len(sentence["text"])
    flush()
    return chunks

def load_pages(path: Path = PAGES_PATH) -> list[dict]:
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def save_chunks(chunks: list[Chunk], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for chunk in chunks:
            f.write(json.dumps(asdict(chunk), ensure_ascii=False) + "\n")


def build_chunks(strategy: str, pages: list[dict]) -> list[Chunk]:
    if strategy == "fixed":
        return fixed_chunks(pages)
    if strategy == "heading":
        return heading_chunks(pages)
    if strategy == "semantic":
        return semantic_chunks(pages)
    raise ValueError(f"unknown strategy: {strategy}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "strategy", nargs="?", default="fixed",
        choices=["fixed", "heading", "semantic"],
    )
    args = parser.parse_args()
    pages = load_pages()
    chunks = build_chunks(args.strategy, pages)
    out = DATA_DIR / f"chunks_{args.strategy}.jsonl"
    save_chunks(chunks, out)
    print(f"strategy={args.strategy} chunks={len(chunks)} -> {out}")


if __name__ == "__main__":
    main()