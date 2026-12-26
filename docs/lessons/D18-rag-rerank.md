# D18 · Rerank 与引用评测（W3 周二，2h）

- 日期：12/29 周二
- 用时：2h
- 改动：`src/rag/rerank.py`、`src/rag/retriever.py`、`src/rag/answer.py`、`src/rag/eval_citation.py`
- 前置：D17 完成；`--mode hybrid` 已能跑

## Why（只读）

D17 把检索 Recall@5 从 0.800 提到了 0.950：广度有了，但 top-5 里仍可能有"看起来相关、其实答不了这题"的块。

Rerank 是工程上常用的一步"精排"：

```
粗排（快）：向量 + BM25 召回 30 个候选
       ↓
精排（慢但准）：cross-encoder 逐对读「问题 + 候选块」，重新打分
       ↓
只把 top-5 交给 LLM
```

- embedding 是 **bi-encoder**：问题和文档各自编码，最后比向量；快，但彼此没"对话"。
- rerank 通常是 **cross-encoder**：把问题和候选一起送进模型，算相关性；贵（N 个候选就 N 次推理），所以只对少量候选做。
- 用你当前的数据，加 rerank 后 Recall@5 可以到 `1.000 (20/20)`；但 20 题只是小样本，不要把它当"全面超越"的证据。**要同时记录候选池大小、延迟和成本。**

W3 还要回答"回答里的引用到底准不准"。今天我们做两层检查：

1. **自动可算的**：10–20 题里，回答引用的来源页是否覆盖 `gold_pages`（`citation_page_hit_rate`）。
2. **人工抽检**：引用所在段落是否真的支持那一句结论；这个结果不能写成自动指标。

## What（只读）

1. **候选深度**：`RERANK_CANDIDATES=30`。rerank 只能重排它拿到的候选；正确块不在池里，它也无能为力。候选太深会变慢。
2. **Cross-encoder 分数不是概率**，跨 query 不绝对可比；同一 query 内只用来排序即可。
3. **`retrieve()` 要支持 mode 分发**：`answer()` 不再直接调用 `store.search`，这样 CLI、评测、以后 API 看到的是同一条检索路径。
4. **引用页命中率 ≠ 引用准确率**：引用页命中 gold 只是"方向对"；一句话是否被引用段支持，要靠人工抽检。
5. **记录配置**：`bge-reranker-v2-m3-int8`（约 0.57GB）、`candidates=30`、`top_k=5`、`strategy=semantic`。换模型/参数后要重测。

## 通勤读（不占晚上 2h）

| 时段 | 读什么 | 读到能回答 |
|---|---|---|
| 上午 | [Hello-Agents 第 8 章](https://datawhalechina.github.io/hello-agents/#/chapter8/第八章%20记忆与检索) 的 8.1.2–8.1.3 | 为什么 Agent 既需要 memory 又需要 RAG？记忆系统和 RAG 的边界在哪？ |
| 下午 | 同章 8.2.1–8.2.2 记忆系统的工作流程 | 记忆写入、检索、更新大概经历哪几步？哪些问题现在不需要你实现？ |

## How

### S1（20 分钟）下载并冒烟测试 reranker

```bash
cd ~/ai/agent-lab
HF_ENDPOINT=https://hf-mirror.com uv run python - <<'PY'
from fastembed.rerank.cross_encoder import TextCrossEncoder

reranker = TextCrossEncoder(model_name="BAAI/bge-reranker-v2-m3-int8")
docs = [
    "RAG 用检索增强生成减少幻觉。",
    "今天天气晴朗，适合散步。",
    "混合检索结合 BM25 和向量检索。",
]
print(list(reranker.rerank("怎样减少大模型幻觉？", docs)))
PY
```

**预期**：会下载 around 0.57GB、然后输出 3 个分数；第一个（RAG）应明显最高（我们这里约 -0.57，另外两个约 -11）。数字不必一致，看相对顺序。

> 如果 HuggingFace 超时：先确保命令前有 `HF_ENDPOINT=https://hf-mirror.com`；FastEmbed 也可能自动 fallback。还失败就检查网络，不用反复重试到崩溃。

### S2（30 分钟）写 `src/rag/rerank.py` 并接进 `retrieve()`

```python
"""用本地 cross-encoder 对 hybrid 召回的候选重新打分。"""

from __future__ import annotations

from functools import lru_cache

from fastembed.rerank.cross_encoder import TextCrossEncoder

from src.rag.hybrid import hybrid_search

RERANK_MODEL = "BAAI/bge-reranker-v2-m3-int8"
RERANK_CANDIDATES = 30


@lru_cache(maxsize=1)
def get_reranker() -> TextCrossEncoder:
    return TextCrossEncoder(model_name=RERANK_MODEL)


def rerank_hits(query: str, hits: list[dict], top_k: int = 5) -> list[dict]:
    if not hits:
        return []
    scores = list(get_reranker().rerank(query, [hit["content"] for hit in hits]))
    scored = sorted(zip(hits, scores), key=lambda pair: pair[1], reverse=True)[:top_k]
    return [{**hit, "rerank_score": float(score)} for hit, score in scored]


def rerank_search(
    query: str,
    top_k: int = 5,
    strategy: str = "semantic",
    candidates: int = RERANK_CANDIDATES,
) -> list[dict]:
    fetched = hybrid_search(query, top_k=candidates, strategy=strategy, candidate_k=candidates)
    return rerank_hits(query, fetched, top_k=top_k)
```

在 `src/rag/retriever.py` 的 `retrieve()` 里，`hybrid` 分支后加：

```python
    if mode == "rerank":
        from src.rag.rerank import rerank_search

        return rerank_search(query, top_k=top_k, strategy=strategy)
```

再把 `src/rag/answer.py` 接到统一入口，并把默认检索方式改为 rerank：

```python
# 顶部：把 from src.rag.store import search 改为
from src.rag.retriever import DEFAULT_STRATEGY, retrieve

# 函数签名和检索调用改为
async def answer(
    question: str,
    top_k: int = 5,
    mode: str = "rerank",
    strategy: str = DEFAULT_STRATEGY,
) -> dict:
    hits = retrieve(question, top_k=top_k, strategy=strategy, mode=mode)
```

`answer.py` 的 CLI 也加上两个参数：

```python
    parser.add_argument("--mode", default="rerank",
                        choices=["vector", "bm25", "hybrid", "rerank"])
    parser.add_argument("--strategy", default=DEFAULT_STRATEGY)
    ...
    result = asyncio.run(
        answer(args.question, top_k=args.top_k, mode=args.mode, strategy=args.strategy)
    )
```

### S3（20 分钟）跑 rerank 评测

```bash
PYTHONPATH=. uv run python -m src.rag.eval --strategy semantic --k 5 --mode hybrid
PYTHONPATH=. uv run python -m src.rag.eval --strategy semantic --k 5 --mode rerank
```

**预期**（当前数据）：

```
mode=hybrid strategy=semantic Recall@5=0.950 (19/20)
mode=rerank strategy=semantic Recall@5=1.000 (20/20)
```

如果 rerank 还是 0.95：先看 `RERANK_CANDIDATES` 是否真是 30。我们试过 `candidates=10/20` 时仍是 0.95，30 才到 1.0——**候选池会影响结果**，不是模型单独决定的。记录你实际用的候选数。

### S4（35 分钟）写 `src/rag/eval_citation.py`：检查引用有没有落到证据页

```python
"""对 20 条可回答题跑完整 RAG，统计引用是否落到 gold page。"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
from pathlib import Path

from src.rag.answer import answer
from src.rag.eval import load_eval

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data" / "rag"


async def evaluate_citations(mode: str = "rerank", strategy: str = "semantic",
                             top_k: int = 5) -> dict:
    rows = [row for row in load_eval() if row.get("answerable", True)]
    details: list[dict] = []
    hits = with_citation = errors = 0
    for row in rows:
        try:
            result = await answer(row["question"], top_k=top_k, mode=mode, strategy=strategy)
        except Exception as exc:
            errors += 1
            details.append({"id": row["id"], "question": row["question"],
                            "gold_pages": row["gold_pages"], "error": str(exc)})
            continue
        text = result["answer"]
        sources = result["sources"]
        cited_pages = sorted({
            page for source in sources
            for page in range(source["page_start"], source["page_end"] + 1)
        })
        citation_present = bool(re.search(r"\[\d+\]", text)) and bool(sources)
        hit = bool(set(cited_pages) & set(row["gold_pages"]))
        hits += int(hit)
        with_citation += int(citation_present)
        details.append({
            "id": row["id"], "question": row["question"],
            "gold_pages": row["gold_pages"], "citation_present": citation_present,
            "cited_pages": cited_pages, "hit": hit, "answer": text,
            "sources": [{"n": s["n"], "page_start": s["page_start"],
                         "page_end": s["page_end"]} for s in sources],
        })
    n = len(rows)
    return {
        "mode": mode, "strategy": strategy, "n": n, "errors": errors,
        "with_citation": with_citation, "cited_gold_hits": hits,
        "citation_page_hit_rate": round(hits / n, 3) if n else 0.0,
        "details": details,
    }


async def run() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", default="rerank")
    parser.add_argument("--strategy", default="semantic")
    parser.add_argument("--top-k", type=int, default=5)
    args = parser.parse_args()
    report = await evaluate_citations(args.mode, args.strategy, args.top_k)
    path = DATA_DIR / f"citation_{args.mode}_{args.strategy}.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        f"mode={args.mode} strategy={args.strategy} "
        f"with_citation={report['with_citation']}/{report['n']} "
        f"cited_page_hit={report['cited_gold_hits']}/{report['n']} "
        f"({report['citation_page_hit_rate']:.3f}) errors={report['errors']}"
    )
    print(f"details -> {path}")


if __name__ == "__main__":
    asyncio.run(run())
```

运行（会真实调用约 20 次 DeepSeek，注意 API 余额）：

```bash
PYTHONPATH=. uv run python -m src.rag.eval_citation --mode rerank --strategy semantic --top-k 5
```

**预期结构**：

```
with_citation=20/20 cited_page_hit=??/20 (?.???) errors=0
details -> .../data/rag/citation_rerank_semantic.json
```

数字由你的模型回答决定。**`with_citation` 是格式检查，不是引用准确**：还要人工打开 10 条 `details`，逐条看这句话是否被引用段支持。记下：

- 有多少条引用的页落在 gold page 内 = 自动的 `citation_page_hit_rate`；
- 人工抽检的 10 条里，有几条"引用真的支持结论" = 你的引用准确率口径；
- 有引用的题里是否存在"引用页对，但结论被曲解"的案例。

### S5（15 分钟）提交并记录

把 D17/D18 的对比数字、引用评测口径记到 `docs/rag-report.md` 的 W3 草稿（W2 的结论不删）。提交：

```bash
git add -A
git commit -m "D18: add reranker and citation evaluation"
```

## Verify

```bash
cd ~/ai/agent-lab
uv run python -c "import src.rag.rerank, src.rag.retriever, src.rag.eval_citation; print('ok')"
PYTHONPATH=. uv run python -m src.rag.eval --strategy semantic --k 5 --mode rerank
PYTHONPATH=. uv run python -m src.rag.answer "用你知道答案的问题"
```

## Done

- [ ] reranker 能加载，`RERANK_MODEL` / `RERANK_CANDIDATES` 已记录
- [ ] `retrieve()` 支持 `rerank`，`answer()` 默认走统一入口
- [ ] 同一套 20 条可回答题跑出 vector / BM25 / hybrid / rerank 四个数字
- [ ] 知道 rerank 只能重排候选，候选池大小会影响结果
- [ ] `citation_page_hit_rate` 的脚本已跑通并保存 JSON
- [ ] 人工抽检 10 条回答，记录"支持 / 不支持 / 部分支持"
- [ ] 没有把引用页命中率冒充"最终答案准确率"
- [ ] 已 commit

## 卡住时

| 现象 | 解决 |
|---|---|
| reranker 下载超时 | 用 `HF_ENDPOINT=https://hf-mirror.com`；下载约 0.57GB，先确认磁盘和网络 |
| `ImportError: TextCrossEncoder` | 你的 `fastembed` 版本可能不支持；运行 `uv add fastembed` 升级后重试；或查看 `fastembed.rerank.cross_encoder` |
| rerank 后数字没有变高 | 先检查 `candidates=30`；如果 top-5 已经包含证据，rerank 不可能再"提高 Recall"（它只会重排） |
| rerank 明显变慢 | 这是 cross-encoder 的成本；只 rerank 30 个候选、不要对全库 rerank；测一次耗时并记录 |
| Citation 脚本耗时长/费用增加 | 它做 20 次生成，每条约 top-5 上下文；可以先用 `--top-k 3` 或仅观察 5 条，最终再跑全量并记录 |
| answer 报 `unknown retrieval mode: rerank` | D18 的 `retriever.py` 分支还没加，或没保存 |
| `answer()` import 失败 | `eval.py` 和 `answer.py` 都要从 `retriever` 导入，不要再直接 import `store.search` |
| 回答引用了不存在的 `[9]` | `cited_sources` 会过滤无效编号；评测时把 `with_citation` 和 `citation_present` 一起看，别把空 sources 当有效引用 |
