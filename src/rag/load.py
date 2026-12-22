"""把 PDF 解析成逐页文本，输出 data/rag/pages.jsonl。"""

from __future__ import annotations

import json
from pathlib import Path

from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data" / "rag"
PDF_PATH = DATA_DIR / "source.pdf"
PAGES_PATH = DATA_DIR / "pages.jsonl"


def clean_text(text: str) -> str:
    lines: list[str] = []
    for raw in text.splitlines():
        line = " ".join(raw.split())
        if line:
            lines.append(line)
    return "\n".join(lines)


def load_pages(pdf_path: Path = PDF_PATH) -> list[dict]:
    reader = PdfReader(str(pdf_path))
    pages: list[dict] = []
    for page_no, page in enumerate(reader.pages, start=1):
        text = clean_text(page.extract_text() or "")
        if text:
            pages.append({"page": page_no, "text": text})
    return pages


def main() -> None:
    reader = PdfReader(str(PDF_PATH))
    pages = load_pages()
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with PAGES_PATH.open("w", encoding="utf-8") as f:
        for page in pages:
            f.write(json.dumps(page, ensure_ascii=False) + "\n")
    total = sum(len(p["text"]) for p in pages)
    print(f"PDF 总页数：{len(reader.pages)}，有文字：{len(pages)}，总字符：{total}")
    if pages:
        print(f"平均每页字符：{total // len(pages)}")
    print(f"已写入 {PAGES_PATH}")


if __name__ == "__main__":
    main()