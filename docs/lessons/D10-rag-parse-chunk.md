# D10 · RAG 起手：PDF 解析与固定切片（W2 周一，2h）

- 日期：12/21 周一
- 用时：2h
- 改动：`src/rag/load.py`、`src/rag/chunk.py`、`data/rag/*`、`.gitignore`
- 前置：W1 总验收至少 7 项。D9 的录屏或 README 没做完，也先开 RAG 主线——这两项可以留到 W8 的 buffer。

## Why（只读）

模型不知道你那份 PDF 里写了什么。把整本 PDF 塞进 prompt 又贵又超上下文，还会被无关段落带偏。**RAG（Retrieval-Augmented Generation，检索增强生成）** 的做法像开卷考试：

```
先查资料（retrieve） → 把查到的几段放在问题旁边 → 再让模型回答（generate）
```

这样模型不用记住你的私有文档，只要会读你给的证据。但 RAG 不是"消灭幻觉"：检索可能找错，模型也可能不按证据回答，所以后面必须有引用和评测。

本周手写整条链路，**不用 LangChain**：

```
离线：source.pdf → pages.jsonl → chunks_*.jsonl → embedding → pgvector
在线：question → query 向量 → top-k 证据 → 带 [n] 编号的 prompt → 回答 + 来源
```

今天只做最前面两件事：把 PDF 变成逐页文本，再切成带页码的固定长度块。**先把基线跑通，不急着比较哪种切法最好**。

## What（只读）

1. **离线摄入（ingest）和在线查询是两套时间预算**。摄入可以慢、可以重跑；用户提问时要快。所以把解析、切片、embedding、入库写成可重复执行的命令，不在每次提问时重做。
2. **切块（chunk）是检索的最小单位**。块太大：一个向量混了很多主题，检索不准、上下文浪费；块太小：一句话缺上下文，答不全。本周先用 `CHUNK_SIZE=400` 字符、`CHUNK_OVERLAP=80` 字符做基线。
3. **元数据比文本更重要**。每个块必须带 `page_start`、`page_end`，最后引用才能回到原文。页码记录的是 **PDF 的物理页序号**（`PdfReader` 的第 1、2、3… 页），不一定等于页面底部印刷的页码。
4. **解析质量决定上限**。扫描版 PDF 没有文字层，`extract_text()` 会返回空；这种文档本周不做 OCR，直接换一份文字可选中的 PDF。
5. **固定窗口会跨页、会在句子中间切断**，这就是我们故意保留的基线。周六会用同一套评测集把它和按标题、语义切分比较。

本周路线图：

| 日期 | 交付物 |
|---|---|
| 周一 D10 | 解析 PDF → 固定切片（今天） |
| 周二 D11 | embedding + pgvector 入库 |
| 周三 D12 | 问句检索 top-k |
| 周四 D13 | 带 `[n]` 引用的回答 |
| 周五 D14 | 25 条评测集 + Recall@5 基线 |
| 周六 D15 | 标题切分 / 语义切分，各跑一遍评测 |
| 周日 D16 | 对比表、错误分析、README、总验收 |

## 通勤读（不占晚上 2h）

只读不抄，最后 15 分钟合上笔记，凭记忆说 3 条。

| 时段 | 读什么 | 读到能回答 |
|---|---|---|
| 上午 | [Hello-Agents 第 3 章](https://datawhalechina.github.io/hello-agents/#/chapter3/第三章%20大语言模型基础) 的 3.1（从词向量到 Transformer） | embedding 是什么？为什么"语义相近"可以用向量距离衡量？ |
| 下午 | 同章 3.2.2 文本分词、3.3.2 模型幻觉 | token 为什么不是"字"？上下文窗口和幻觉为什么让 RAG 有存在价值？ |

## How

> 从仓库根目录开始：`cd ~/ai/agent-lab`。命令里的数字、页码会随你的 PDF 变化，重点是看结构。

### S1（20 分钟）准备一份文字版 PDF

挑一份 **60–120 页、文字可以选中复制的中文 PDF**，放到 `data/rag/source.pdf`。推荐用 [2023 中国人工智能系列白皮书：大模型技术（121 页）](https://www.caai.cn/site/content/3172.html)；下载慢或打不开就用你手头任意一份足够长的文字版 PDF，不要在这里耗超过 20 分钟。

```bash
cd ~/ai/agent-lab
mkdir -p data/rag eval src/rag
touch src/rag/__init__.py
uv add pypdf
ls -lh data/rag/source.pdf
```

先确认这份 PDF 能被抽取文字：

```bash
uv run python - <<'PY'
from pypdf import PdfReader

r = PdfReader("data/rag/source.pdf")
print("总页数:", len(r.pages))
for i in [min(5, len(r.pages) - 1), min(10, len(r.pages) - 1)]:
    text = r.pages[i].extract_text() or ""
    print(f"--- 第 {i + 1} 页前 200 字 ---")
    print(text[:200])
PY
```

**预期**：至少能看到一块可读的中文。如果输出全是空行或是乱码，换一份 PDF。

> 有些 PDF 用 AES 加密（空密码可读），pypdf 会提示 `cryptography` 未安装；`uv add cryptography` 后再试。扫描件没有文字层，本周直接跳过。

### S2（35 分钟）写 `src/rag/load.py`

先建空文件 `src/rag/__init__.py`（让 `src.rag` 成为包），再写：

```python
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
```

运行：

```bash
PYTHONPATH=. uv run python -m src.rag.load
```

**预期**（数字会随 PDF 变化）：

```
PDF 总页数：121，有文字：121，总字符：42000
平均每页字符：347
已写入 /Users/luhui/ai/agent-lab/data/rag/pages.jsonl
```

**S2 判据**：`data/rag/pages.jsonl` 是每行一个 JSON；每一行有 `page` 和 `text` 两个字段，`page` 从 1 连续到总页数（空页会跳过，所以可能不连续，这是正常的）。

### S3（40 分钟）写 `src/rag/chunk.py`：先做固定窗口

```python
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
```

运行：

```bash
PYTHONPATH=. uv run python -m src.rag.chunk fixed
```

**预期**：

```
strategy=fixed chunks=105 -> /Users/luhui/ai/agent-lab/data/rag/chunks_fixed.jsonl
```

你的 `chunks` 数量会不同。检查重叠和页码：

```bash
uv run python - <<'PY'
import json

rows = [json.loads(line) for line in open("data/rag/chunks_fixed.jsonl", encoding="utf-8")]
print("块数:", len(rows))
print("第 0 块页码范围:", rows[0]["page_start"], rows[0]["page_end"])
print("末块页码:", rows[-1]["page_end"])
print("第 0 块末尾 60 字:", rows[0]["content"][-60:])
print("第 1 块开头 60 字:", rows[1]["content"][:60])
PY
```

**预期**：`第 0 块末尾` 和 `第 1 块开头` 有约 80 字符的重叠（首尾空白被 `strip()` 裁掉，显示出来会略少于 80 字）。

**S3 判据**：每个块都有 `doc_id / strategy / chunk_id / page_start / page_end / content`；`chunk_id` 从 0 递增；相邻块有重叠；跨页窗口的 `page_start` 和 `page_end` 能正确覆盖多个页码。

### S4（15 分钟）抽查：别直接相信自动解析

随机打开几块内容，对照 PDF 原页确认：

1. 每块前 100 字是不是可读中文？
2. `page_start` 指向的 PDF 物理页，是否确实包含这块的开头？
3. 是否有整页没有进入 `pages.jsonl`？（扫描页/图片页就会这样）
4. 页码是物理页，不是印刷页码——记下这个区别。

把 `data/rag/` 下的原始 PDF 和中间文件加入 `.gitignore`：

```gitignore
# RAG artifacts（可重建，体积大）
data/rag/source.pdf
data/rag/pages.jsonl
data/rag/chunks_*.jsonl
data/rag/eval_*.json
```

`eval/rag_eval.jsonl` 不在这里，它必须进 Git——评测集是资产。

### S5（10 分钟）提交

```bash
git add -A
git status --short
git commit -m "D10: parse PDF and build fixed chunks"
```

## Verify

```bash
cd ~/ai/agent-lab
uv run python -c "import src.rag.load, src.rag.chunk; print('ok')"
uv run python -m src.rag.chunk fixed
uv run pytest -q
```

## Done

- [ ] `data/rag/source.pdf` 是一份能抽取文字的长 PDF（目标 100 页量级）
- [ ] `src/rag/load.py` 能把 PDF 写为 `pages.jsonl`
- [ ] `src/rag/chunk.py` 能生成 `chunks_fixed.jsonl`
- [ ] 每块有 `page_start` / `page_end`，乱抽 3 块能和 PDF 原页对上
- [ ] 相邻块有 ~80 字符重叠
- [ ] `data/rag/` 的生成物已加入 `.gitignore`
- [ ] 已 commit

## 卡住时

| 现象 | 解决 |
|---|---|
| `No module named pypdf` | 在仓库根目录 `uv add pypdf`，命令都用 `uv run python` |
| `cryptography>=3.1 is required` | `uv add cryptography` 后重试；很多 PDF 是空密码 AES 加密 |
| `extract_text()` 返回空 | 这是扫描件/图片 PDF，本周换一份有文字层的 |
| `No module named src` | 在仓库根目录运行，并加 `PYTHONPATH=.` |
| 页数不是 PDF 总页数 | `load_pages()` 跳过了没有文字的页，正常；引用用原始 `page` 字段 |
| 块被切在句子中间 | 固定窗口基线本来就会这样，周六拿它和标题/语义切分对比 |
| 想改 `CHUNK_SIZE` / `CHUNK_OVERLAP` | 今天记下基线值 400/80，不要边做边调参；周六统一对比 |
| `.jsonl` 一行很长看起来像乱码 | 它是合法 JSON；用 `json.loads(line)` 看，不要用文本编辑器硬读 |
