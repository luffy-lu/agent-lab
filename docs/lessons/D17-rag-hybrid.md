# D17 · 混合检索：BM25 + 向量 + RRF（W3 周一，2h）

- 日期：12/28 周一
- 用时：2h
- 改动：`src/rag/hybrid.py`、`src/rag/retriever.py`、`src/rag/store.py`、`src/rag/eval.py`、`pyproject.toml`
- 前置：W2 完成。当前评测基线：`fixed 0.750`、`heading 0.750`、`semantic 0.800`（20 条可回答题，Recall@5）。

## Why（只读）

W2 只用向量检索。它擅长"意思相近"，但会漏掉**字面必须精确**的东西：模型名（KOSMOS-1）、数字、缩写、专有名词。BM25 正好相反：按词频和稀有词匹配，专抓这类信号。

所以 W3 第一件事不是再加一个模型，而是做**混合检索**：

```
                ┌─ 向量 top-N ──┐
question ───────┤               ├─ RRF 融合 → top-20 候选 → （明天）rerank
                └─ BM25 top-N ──┘
```

用你当前的 20 条可回答题实测，`semantic` 切片的向量 Recall@5 = 0.800，单用 BM25 或 hybrid 都能到 0.950。**混合不是"一定更高"的数学定理**，它解决的是"不同问题需要不同召回器"的结构问题；具体数字要用同一套 eval 量出来。

## What（只读）

1. **BM25**：对 query 分词后，按词项在文档中的频次（TF）、稀有度（IDF）和文档长度归一化打分。`rank_bm25.BM25Okapi` 适合几百到几千块的本地实验。
2. **中文要分词**：英文按空格，中文没有空格；这里用 `jieba.lcut_for_search`，过滤空格和标点。分词器的选择会影响 BM25，别把分数当跨语料可比。
3. **RRF（Reciprocal Rank Fusion）**：把多个榜单按名次融合，`score = Σ 1 / (k + rank)`，常用 `k=60`。它不需要把 BM25 分数和余弦相似度硬换算成同一把尺子；我们按 `(doc_id, chunk_id)` 去重。
4. **候选池要大**：向量和 BM25 各取 `candidate_k=20`，融合后只留 top-5；明天 rerank 会在这个"宽进"的候选上做"严出"。
5. **多文档后 `doc_id` 不能丢**：每个上传文档的 `chunk_id` 都从 0 开始，只用 `chunk_id` 做键会冲突。今天顺手让 `store.search()` 返回 `doc_id`。
6. **只改一个变量**：今天固定 `strategy="semantic"`（W2 的胜者），只比较 vector / bm25 / hybrid；不要同时换 chunk 策略或 top_k。

## 通勤读（不占晚上 2h）

| 时段 | 读什么 | 读到能回答 |
|---|---|---|
| 上午 | [Hello-Agents 第 8 章](https://datawhalechina.github.io/hello-agents/#/chapter8/第八章%20记忆与检索) 的 8.3.1–8.3.4 | RAG 的检索链路是什么？bi-encoder 的相似度为什么"快但粗"？ |
| 下午 | 同章 8.3.5 高级检索策略 | 稀疏检索和稠密检索各擅长什么？为什么融合前要处理分数不可比？ |

## How

> 从仓库根目录开始：`cd ~/ai/agent-lab`。下面的数字来自当前 `data/rag/eval_semantic.json` 和现有 25 题。

### S1（15 分钟）装依赖

```bash
uv add rank-bm25 jieba
uv run python -c "import jieba; from rank_bm25 import BM25Okapi; print('ok')"
```

**预期**：`ok`。jieba 第一次运行会建词典缓存，可能打印 `Building prefix dict...`，正常。

### S2（35 分钟）先让 `search()` 返回 `doc_id`

打开 `src/rag/store.py`，把 `search()` 的 SQL 和返回字典改成这样（只改这个函数；其余不动）：

```python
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
```

先跑一下旧评测，确认没有改坏：

```bash
PYTHONPATH=. uv run python -m src.rag.eval --strategy semantic --k 5
# 预期仍是：Recall@5=0.800（16/20）
```

### S3（35 分钟）写 `src/rag/hybrid.py`

```python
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
```

再建统一入口 `src/rag/retriever.py`：

```python
"""统一检索入口：vector / bm25 / hybrid / rerank 只换这一处。"""

from __future__ import annotations

import os

DEFAULT_STRATEGY = os.getenv("RAG_STRATEGY", "semantic")


def retrieve(
    query: str,
    top_k: int = 5,
    strategy: str = DEFAULT_STRATEGY,
    mode: str = "hybrid",
) -> list[dict]:
    if mode == "vector":
        from src.rag.store import search

        return search(query, top_k=top_k, strategy=strategy)
    if mode == "bm25":
        from src.rag.hybrid import bm25_search

        return bm25_search(query, top_k=top_k, strategy=strategy)
    if mode == "hybrid":
        from src.rag.hybrid import hybrid_search

        return hybrid_search(query, top_k=top_k, strategy=strategy)
    if mode == "rerank":
        from src.rag.rerank import rerank_search

        return rerank_search(query, top_k=top_k, strategy=strategy)
    raise ValueError(f"unknown retrieval mode: {mode}")
```

快速看一条 BM25：

```bash
PYTHONPATH=. uv run python - <<'PY'
from src.rag.hybrid import bm25_search
hits = bm25_search("KOSMOS-1 的参数量是多少？", top_k=3)
for h in hits:
    print(h["page_start"], round(h["score"], 2), h["content"][:60])
PY
```

**预期**：返回的不是空，前三块有 `KOSMOS-1` / 参数量相关文字。具体页码/分数会变。

### S4（25 分钟）让 `eval.py` 支持 `--mode`

把 `src/rag/eval.py` 换成下面这版（在 W2 的基础上增加 `mode`；其余函数不变）：

```python
"""读取评测集，计算某个切片策略的 Recall@k。"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

from src.rag.retriever import retrieve

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data" / "rag"
EVAL_PATH = ROOT / "eval" / "rag_eval.jsonl"


def load_eval(path: Path = EVAL_PATH) -> list[dict]:
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def hit_at_k(hits: list[dict], gold_pages: list[int]) -> bool:
    gold = set(gold_pages)
    return any(gold & set(range(h["page_start"], h["page_end"] + 1)) for h in hits)


def evaluate(strategy: str = "fixed", k: int = 5, mode: str = "vector") -> dict:
    rows = load_eval()
    answerable = [row for row in rows if row.get("answerable", True)]
    if not answerable:
        raise ValueError("评测集里没有 answerable=true 的题目")

    details: list[dict] = []
    for row in answerable:
        hits = retrieve(row["question"], top_k=k, strategy=strategy, mode=mode)
        details.append({
            "id": row["id"],
            "question": row["question"],
            "type": row.get("type", "unknown"),
            "gold_pages": row["gold_pages"],
            "hit": hit_at_k(hits, row["gold_pages"]),
            "retrieved": [
                {
                    "chunk_id": h["chunk_id"],
                    "page_start": h["page_start"],
                    "page_end": h["page_end"],
                    "score": round(h["score"], 4),
                }
                for h in hits
            ],
        })

    buckets: dict[str, dict] = defaultdict(lambda: {"hits": 0, "total": 0})
    for d in details:
        buckets[d["type"]]["hits"] += int(d["hit"])
        buckets[d["type"]]["total"] += 1
    by_type = {
        name: {**v, "recall": round(v["hits"] / v["total"], 3)}
        for name, v in buckets.items()
    }
    hits_count = sum(int(d["hit"]) for d in details)
    return {
        "mode": mode,
        "strategy": strategy,
        "k": k,
        "n_answerable": len(answerable),
        "hits": hits_count,
        "recall_at_k": round(hits_count / len(answerable), 3),
        "by_type": by_type,
        "details": details,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--strategy", default="fixed")
    parser.add_argument("--k", type=int, default=5)
    parser.add_argument(
        "--mode", default="vector",
        choices=["vector", "bm25", "hybrid", "rerank"],
    )
    args = parser.parse_args()

    report = evaluate(args.strategy, args.k, args.mode)
    name = (f"eval_{args.strategy}.json" if args.mode == "vector"
            else f"eval_{args.mode}_{args.strategy}.json")
    out = DATA_DIR / name
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        f"mode={report['mode']} strategy={report['strategy']} "
        f"Recall@{report['k']}={report['recall_at_k']:.3f} "
        f"({report['hits']}/{report['n_answerable']})"
    )
    print("by_type:", json.dumps(report["by_type"], ensure_ascii=False))
    for d in report["details"]:
        if not d["hit"]:
            pages = [f"{h['page_start']}-{h['page_end']}" for h in d["retrieved"]]
            print(f"MISS {d['id']} gold={d['gold_pages']} top{report['k']}={pages} | {d['question']}")
    print(f"report -> {out}")


if __name__ == "__main__":
    main()
```

> `rerank` 这个选项今天还不能用（D18 才写 `rerank.py`）；先别选它。vector 的输出文件名沿用 W2 的 `eval_semantic.json`，不会覆盖旧 baseline。

### S5（10 分钟）跑三种检索并对比，然后提交

```bash
PYTHONPATH=. uv run python -m src.rag.eval --strategy semantic --k 5 --mode vector
PYTHONPATH=. uv run python -m src.rag.eval --strategy semantic --k 5 --mode bm25
PYTHONPATH=. uv run python -m src.rag.eval --strategy semantic --k 5 --mode hybrid
```

按你当前的库，应该看到：

```
mode=vector strategy=semantic Recall@5=0.800 (16/20)
mode=bm25 strategy=semantic Recall@5=0.950 (19/20)
mode=hybrid strategy=semantic Recall@5=0.950 (19/20)
```

**不要只看 0.95**：用 `MISS` 行看漏了谁（目前 q04 仍在漏），再从 `data/rag/eval_bm25_semantic.json` 和 `eval_hybrid_semantic.json` 看是否只是"分数高了"但 top-5 仍无证据。如果数字和这里不同，先检查 eval 有没有改过、`strategy` 是否用的是 W2 胜者。

```bash
git add -A
git commit -m "D17: hybrid retrieval with BM25 and RRF"
```

## Verify

```bash
cd ~/ai/agent-lab
uv run python -c "import src.rag.hybrid, src.rag.retriever; print('ok')"
PYTHONPATH=. uv run python -m src.rag.eval --strategy semantic --k 5 --mode hybrid
uv run pytest -q
```

## Done

- [ ] `rank-bm25` 和 `jieba` 已加进 `pyproject.toml`
- [ ] `store.search()` 返回 `doc_id`
- [ ] `hybrid.py` 里能指出 BM25、RRF 公式和 `candidate_k` 各在哪
- [ ] `retriever.py` 能按 mode 分发 vector / bm25 / hybrid
- [ ] 三种 mode 各跑过同一套 25 题，数字已记录
- [ ] 没动 W2 的 eval 题/gold page/默认切片策略
- [ ] 已 commit

## 卡住时

| 现象 | 解决 |
|---|---|
| `No module named rank_bm25` | 包名是 `rank-bm25`，import 名是 `rank_bm25`；在仓库根目录 `uv add rank-bm25 jieba` |
| BM25 全部 0 分 | query 分词后都是停用词/没有命中；先确认 `strategy` 里的内容是同一批文档；再打印 `tokenize(query)` 看 |
| `KeyError: 'doc_id'` | `store.search()` 还没按 S2 改；vector hit 必须有 `doc_id` |
| RRF 结果里出现重复 key | 用 `(doc_id, chunk_id)`；多文档上传后不能只用 `chunk_id` |
| hybrid 数字和 vector 一样 | 可能 BM25 没返回候选（query 全是未登录词）或 `candidate_k` 太小；先单独跑 bm25，看 top-5 是否有东西 |
| `eval.py` 报未知 `--mode` | S4 的 argparse 没加；或者是 scipy 等新依赖缺失，先 `uv sync` |
| 担心 BM25 分词改变 grep 结果 | 这就是实验变量的一部分；记录 `jieba.lcut_for_search` 和 `candidate_k=20`，周末对比只认同一套 eval |
| `jieba` 打印很多前缀词典信息 | 正常日志；代码里 `jieba.setLogLevel(logging.ERROR)` 可静音 |
