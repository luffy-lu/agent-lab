# D15 · 切片策略对比实验（W2 周六，4h）

- 日期：12/26 周六
- 用时：4h
- 改动：`src/rag/chunk.py`（加 heading / semantic）、`data/rag/*`、`docs/rag-report.md`
- 前置：D14 完成，`fixed` 基线 Recall@5 已记录

## Why（只读）

固定长度切片简单，但它会：

- 把一个完整段落在句子中间切断；
- 把标题和正文拆散，丢掉"这一节在讲什么"；
- 把多个主题塞进同一个块，让向量变得模糊。

今天加两种切片：

```
fixed     按固定字符窗口切（D10 基线）
heading   遇到章节/小节标题就切，标题跟着正文
semantic  句子之间语义相似度低就切
```

**目的不是证明"语义切分一定更好"**。不同文档、不同问题下结果可能相反；我们要做的是：同一份 PDF、同一套 25 题、同一个 embedding 模型、同一个 top_k，只换切法，看 Recall@5 和失败模式。

> 这是探索性对比：三类切法产生的 chunk 数、平均长度不同，变量没有完全控制。报告里要老实写这个限制。W3 再引入 BM25 + 向量混合检索和 rerank，不要在 W2 就加。

## What（只读）

1. **heading**：识别页内标题行（如 `一、`、`（一）`、`1.1`、`第X章`），标题和正文合成一个块；太长的节内再按 400 字窗口切，保留 80 字 overlap。没有标题的页面就退回按块长度切。
2. **semantic**：先把每页拆成句子，用同一个 embedding 模型编码相邻句子；相似度 `< 0.55` 或超过 400 字就开新块。阈值是超参数，不是真理。
3. **公平比较**：用同一 `embedding` 模型、同一 `top_k=5`、同一 eval 集。比较的是召回，不是"我感觉切得更自然"。
4. **成本**：semantic 需要额外编码句子；heading 不需要。要记录 ingest 时间和 chunk 数，不能只看分数。
5. **只有 `fixed` 是基线**。先跑完三个数字，再考虑调整。不要在同一个下午反复换阈值直到分数最高——这会过拟合 25 条题，而且说不清原因。

## How

### S1（20 分钟）锁定基线与实验记录

```bash
cd ~/ai/agent-lab
PYTHONPATH=. uv run python -m src.rag.eval --strategy fixed --k 5
```

记下 `fixed` 的 Recall@5、chunk 数和平均块长。新建 `docs/rag-report.md`，先放一节"实验配置"：

```markdown
## 实验配置
- PDF：<文件名，页数>
- embedding：BAAI/bge-small-zh-v1.5，512 维
- fixed：CHUNK_SIZE=400，CHUNK_OVERLAP=80，top_k=5
- eval：25 题（20 可回答 + 5 无答案），gold page = PDF 物理页
- 指标：题目级 Recall@5（top-5 命中任一 gold page）的题数 / 20
```

**S1 判据**：`fixed` 的基线是 D14 的同一数字（不是重新改题后的数字）；当前评测集已经冻结。

### S2（60 分钟）加 heading 切片

在 `src/rag/chunk.py` 顶部加 `import re`，并在 `fixed_chunks` 后追加：

```python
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
```

> PDF 抽出的文本没有 HTML/Markdown 结构，这里是**标题启发式**。标题可能识别错，也可能漏；检查输出再决定要不要改正则，不要声称它是"通用最佳切法"。

先生成并抽查：

```bash
PYTHONPATH=. uv run python -m src.rag.chunk heading
uv run python - <<'PY'
import json
rows = [json.loads(line) for line in open("data/rag/chunks_heading.jsonl", encoding="utf-8")]
print("heading chunks:", len(rows))
for r in rows[:5]:
    print(r["chunk_id"], r["page_start"], repr(r["content"][:80]))
PY
```

**S2 判据**：`chunks_heading.jsonl` 已生成；抽查至少 5 块，标题/正文顺序合理且 `page_start` 正确。若标题没识别出来，先看 PDF 抽出的标题长什么样，再决定是否改 `HEADING_RE`。

### S3（80 分钟）加 semantic 切片

继续在 `src/rag/chunk.py` 里加常量（放在顶部）：

```python
SEMANTIC_THRESHOLD = 0.55
```

在 `heading_chunks` 后追加：

```python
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
```

再在 `chunk.py` 里加分发函数，并把 `main()` 换成多策略版本：

```python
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
```

运行：

```bash
PYTHONPATH=. uv run python -m src.rag.chunk semantic
uv run python - <<'PY'
import json, statistics
for s in ("fixed", "heading", "semantic"):
    rows = [json.loads(l) for l in open(f"data/rag/chunks_{s}.jsonl", encoding="utf-8")]
    lens = [len(r["content"]) for r in rows]
    print(s, "chunks=", len(rows), "avg_len=", round(statistics.mean(lens), 1))
PY
```

**预期**：三个文件都生成。semantic 通常会比其他策略产生更多块（句子边界更碎）；这不是 bug，记录下来，算平均长度和 Recall 时一起看。

**S3 判据**：
- semantic 的每个 chunk 都能回指 `page_start/page_end`；
- 块不会超过 400 字；
- 能解释为什么 semantic 的块数/总成本更高。

> 如果 semantic 几乎每句一块，或整篇只有一块：用 0.55 作为初始阈值，记下这次的数字；可以另跑一次 0.50 看敏感度，但报告里要写明配置。不要只报告最好看的那一次。

### S4（45 分钟）把两个新策略入库

```bash
PYTHONPATH=. uv run python -m src.rag.store ingest --strategy heading
PYTHONPATH=. uv run python -m src.rag.store ingest --strategy semantic
docker exec pgvector psql -U postgres -c "SELECT strategy, count(*) FROM rag_chunks GROUP BY strategy ORDER BY strategy;"
```

**预期**：`fixed / heading / semantic` 三行的 count 分别等于三个 `chunks_*.jsonl` 的行数。之前的 `fixed` 数据还在，没有被覆盖。

**S4 判据**：三张策略的数据同时存在；重复 ingest 某个 strategy 不会翻倍。

### S5（35 分钟）跑两个新评测，记录数字

```bash
PYTHONPATH=. uv run python -m src.rag.eval --strategy fixed --k 5
PYTHONPATH=. uv run python -m src.rag.eval --strategy heading --k 5
PYTHONPATH=. uv run python -m src.rag.eval --strategy semantic --k 5
```

把三个 `Recall@5`、chunk 数和平均块长抄进 `docs/rag-report.md` 的草表（最终表格明天再定稿）。确认三个 `data/rag/eval_*.json` 都在。然后提交：

```bash
git add -A
git commit -m "D15: compare fixed, heading and semantic chunking"
```

## Verify

```bash
cd ~/ai/agent-lab
ls -1 data/rag/chunks_*.jsonl
docker exec pgvector psql -U postgres -c "SELECT strategy, count(*) FROM rag_chunks GROUP BY strategy;"
PYTHONPATH=. uv run python -m src.rag.eval --strategy heading --k 5
PYTHONPATH=. uv run python -m src.rag.eval --strategy semantic --k 5
uv run pytest -q
```

## Done

- [ ] `chunks_heading.jsonl` 和 `chunks_semantic.jsonl` 都生成
- [ ] heading 块抽查过，标题/页码合理
- [ ] semantic 块不超过 400 字，阈值和块数已记录
- [ ] 三种 strategy 同时在 `rag_chunks` 表里
- [ ] 三种策略都跑过同一套 25 题、top_k=5 的 Recall@5
- [ ] 没有改 eval 的 gold page，也没有只报最好的一次
- [ ] 已 commit

## 卡住时

| 现象 | 解决 |
|---|---|
| heading 没有生成任何标题块 | 先看 PDF 抽出的行是否像 `1.1` / `一、`；用 `print(page["text"][:500])` 看格式，再调 `HEADING_RE`；不要用 `#` 规则假设 PDF 有 Markdown |
| semantic 块太碎 | `0.55` 偏高：看块数/平均长度，试 0.50 记录对比；阈值对中文和模型敏感，没有通用最优值 |
| semantic 太慢 | 100 页量级通常可接受；句子多时 embedding 是主要耗时，不要每试一次阈值就重新 embed 所有句子（可以把向量临时缓存，W2 不强制） |
| 几乎每句一块，长度很短 | 检查 `SENTENCE_RE` 是否把换行/脚注当句子；报告平均块长，并在报告里说明该切法的边界质量问题 |
| `ValueError: unknown strategy` | 用 `python -m src.rag.chunk <strategy>`，strategy 只能是 fixed/heading/semantic；检查 `build_chunks` 分发是否已加 |
| semantic 导入失败 | 用 `PYTHONPATH=. uv run python -m src.rag.chunk semantic`；不要直接 `python src/rag/chunk.py` |
| ingest 后行数翻倍 | `ingest()` 会按 strategy 删除再插入；确认没有改坏 `DELETE FROM rag_chunks WHERE strategy = %s` |
| 三种召回都一样，是不是没效果 | 先看是否真是同一份 query/eval；数字一样完全可能。重点看失败例子的类型；不要为了不同而调参 |
| 时间不够做语义切分 | 保底：至少完成 heading + 对比表 + 2 个失败案例；semantic 放到 W3 第一天。但报告要写"未完成"，不要编数字 |
