# D14 · 评测集与 Recall@5（W2 周五，2h）

- 日期：12/25 周五
- 用时：2h
- 改动：`eval/rag_eval.jsonl`、`src/rag/eval.py`、`src/tests/test_rag_metrics.py`
- 前置：D13 完成；有一份能回答的 RAG 基线

## Why（只读）

"感觉回答得挺好"不能拿去面试，也不能指导周六的切片实验。你需要一把固定的尺子：**同一套题，同一套检索参数，只换切片策略，看谁的证据找得回来**。

今天先造 25 条评测题，再写一个 Recall@5 脚本，测出 `fixed` 切片的基线。周六、周日所有比较都用这套题——**不能测完不满意就改 gold page**。

> 这里把 **Recall@5** 操作化为题目级命中率：在可回答题中，top-5 的某个 chunk 的页码范围与 `gold_pages` 有交集，就算这道题命中。严格说它更像 hit@5；写简历或面试时要主动说明定义，不要把它说成"最终回答准确率"。

## What（只读）

1. **评测集是资产**。写成 `eval/rag_eval.jsonl` 进 Git；`data/rag/eval_*.json` 是某次运行的报告，可重建，放 `.gitignore`。
2. **`gold_pages` 是 PDF 物理页**（与 `chunks` 的 `page_start/page_end` 同一套编号）。它是"证据所在页"，不是"答案页"，更不是印刷页码。
3. **题目要覆盖不同难度**：原文题、改写题、跨段/比较题、文档里没有答案的题。只问"原文里一行能抄到的词"会高估检索。
4. **分母只算 `answerable=true`**。无答案题的 `gold_pages` 是空数组，不参与 Recall@5；它们留给后续的拒答/幻觉检查。
5. **先定评测，再改变量**。今天只测 `fixed` 基线；周六只改切片策略。不要今天把 chunk size、embedding 模型、top_k 一起改——否则无法归因。
6. **当前 `hit_at_k` 只要求任一 gold page 被 top-5 覆盖**。所以多跳题即使只找到了其中一页也算命中；`by_type` 只能当线索，不是严格的多跳评测。别用它去宣称"解决了多跳"。

## 通勤读（不占晚上 2h）

| 时段 | 读什么 | 读到能回答 |
|---|---|---|
| 上午 | [RAG 原论文（arXiv:2005.11401）](https://arxiv.org/abs/2005.11401) 的 Abstract、Introduction；Hello-Agents 3.3.2 模型幻觉 | 参数化记忆和外部检索各自解决什么？为什么"答案有出处"不等于"答案一定正确"？ |
| 下午 | [Hello-Agents 第 4 章](https://datawhalechina.github.io/hello-agents/#/chapter4/第四章%20智能体经典范式构建) 的 4.3、4.4 小结 | Plan-and-Solve 和 Reflection 分别增加了哪类检查？它们会增加多少调用成本？ |

## How

### S1（35 分钟）造 25 条评测题

新建 `eval/rag_eval.jsonl`，每行一条 JSON。先复制这个**格式**（尖括号是占位符，要换成你 PDF 的真实内容）：

```json
{"id": "q01", "question": "<问题>", "gold_pages": [12], "type": "fact", "answerable": true}
{"id": "q21", "question": "<问题>", "gold_pages": [25, 26], "type": "multi_hop", "answerable": true}
{"id": "q25", "question": "<文档里确实没有答案的问题>", "gold_pages": [], "type": "unanswerable", "answerable": false}
```

建议分布（按数量凑齐，少于 20 条可回答就不能用了）：

| 类型 | 数量 | 怎么写 |
|---|---:|---|
| `fact` 原文题 | 7 | 文档里有明确术语、数字或清单；问题短而具体 |
| `paraphrase` 改写题 | 7 | 用你自己的话问同一件事，避免使用原文关键词 |
| `multi_hop` 跨段题 | 6 | 需要两处证据才能答（比较、原因、先后）；`gold_pages` 把关键页都写上 |
| `unanswerable` 无答案题 | 5 | 文档完全没提到的具体数字/人物/政策；`gold_pages: []`，`answerable: false` |

**造题方法**：打开 PDF 目录，挑 5–8 个不同章节；每个章节先读 1–2 页，再写问题。可以借助 LLM 起草，但 `question` 和 `gold_pages` 必须自己回原文核对——LLM 编造页码的能力很强。

**抽查页码**：

```bash
uv run python - <<'PY'
import json
pages = {p["page"]: p["text"] for p in map(json.loads, open("data/rag/pages.jsonl", encoding="utf-8"))}
rows = [json.loads(line) for line in open("eval/rag_eval.jsonl", encoding="utf-8") if line.strip()]
print("总数:", len(rows), "可回答:", sum(r["answerable"] for r in rows))
for row in rows:
    if row["answerable"] and not all(p in pages for p in row["gold_pages"]):
        print("坏页码:", row["id"], row["gold_pages"])
PY
```

**S1 判据**：`len(rows) == 25`，其中至少 20 条 `answerable=true`；每条可回答题的 `gold_pages` 打开 PDF 能核对到证据；无答案题不要硬塞 gold page。

### S2（30 分钟）写 `src/rag/eval.py`

```python
"""读取评测集，计算某个切片策略的 Recall@k。"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

from src.rag.store import search

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data" / "rag"
EVAL_PATH = ROOT / "eval" / "rag_eval.jsonl"


def load_eval(path: Path = EVAL_PATH) -> list[dict]:
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def hit_at_k(hits: list[dict], gold_pages: list[int]) -> bool:
    gold = set(gold_pages)
    return any(gold & set(range(h["page_start"], h["page_end"] + 1)) for h in hits)


def evaluate(strategy: str = "fixed", k: int = 5) -> dict:
    rows = load_eval()
    answerable = [row for row in rows if row.get("answerable", True)]
    if not answerable:
        raise ValueError("评测集里没有 answerable=true 的题目")

    details: list[dict] = []
    for row in answerable:
        hits = search(row["question"], top_k=k, strategy=strategy)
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
    args = parser.parse_args()

    report = evaluate(args.strategy, args.k)
    out = DATA_DIR / f"eval_{args.strategy}.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        f"strategy={report['strategy']} "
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

### S3（20 分钟）跑基线

```bash
cd ~/ai/agent-lab
PYTHONPATH=. uv run python -m src.rag.eval --strategy fixed --k 5
```

**预期结构**：

```
strategy=fixed Recall@5=0.650 (13/20)
by_type: {"fact": {...}, "paraphrase": {...}, "multi_hop": {...}}
MISS q08 gold=[55] top5=['12-13', '39-40', ...] | ...
report -> /Users/luhui/ai/agent-lab/data/rag/eval_fixed.json
```

数字是你自己的，不要抄示例。看 `MISS` 行时先判断是"gold page 写错了"还是"检索真的漏了"。

**S3 判据**：`data/rag/eval_fixed.json` 已生成；`hits / n_answerable` 与 `recall_at_k` 一致；记下这个数字作为基线。

### S4（15 分钟）给指标加两个小测试 + 做完整性检查

新建 `src/tests/test_rag_metrics.py`：

```python
from src.rag.chunk import fixed_chunks
from src.rag.eval import hit_at_k, load_eval


def test_fixed_chunks_overlap_and_pages():
    pages = [
        {"page": 1, "text": "甲" * 300},
        {"page": 2, "text": "乙" * 300},
    ]
    chunks = fixed_chunks(pages, size=400, overlap=80)
    assert len(chunks) >= 2
    assert any(c.page_start == 1 and c.page_end == 2 for c in chunks)
    assert chunks[-1].page_end == 2
    assert chunks[0].content[-80:] == chunks[1].content[:80]


def test_hit_at_k():
    hits = [{"page_start": 10, "page_end": 12}]
    assert hit_at_k(hits, [11])
    assert not hit_at_k(hits, [9])


def test_eval_set_shape():
    rows = load_eval()
    assert 20 <= len(rows) <= 30
    answerable = [row for row in rows if row.get("answerable", True)]
    assert len(answerable) >= 20
    assert all(row["gold_pages"] for row in answerable)
```

```bash
uv run pytest -q
```

**预期**：之前 W1 的测试继续通过，加上 3 个新测试也通过。

### S5（20 分钟）提交 + 周五复盘

```bash
git add -A
git commit -m "D14: build eval set and recall@5 baseline"
```

在 `docs/周复盘.md` 的**末尾追加**（W1 的内容不要改）：

```markdown
## W2 周复盘（12/21–12/27）
- 当前基线：fixed，Recall@5 = __ / 20
- 主要失败类型：__（原文题/改写题/跨段题）
- 周末计划：跑 heading + semantic，同一套 25 题，不改 gold page
- 下一步：对照表与 3 个失败案例写进 docs/rag-report.md
```

## Verify

```bash
cd ~/ai/agent-lab
PYTHONPATH=. uv run python -m src.rag.eval --strategy fixed --k 5
uv run pytest -q
```

## Done

- [ ] `eval/rag_eval.jsonl` 有 20–30 条，至少 20 条可回答
- [ ] 题目覆盖 fact / paraphrase / multi_hop；有 5 条 unanswerable
- [ ] 每条可回答题的 `gold_pages` 都回 PDF 核对过
- [ ] `src/rag/eval.py` 能输出 Recall@5、by_type、MISS
- [ ] 测出并记录 `fixed` 基线
- [ ] 3 个指标/切片测试全绿
- [ ] 已 commit

## 卡住时

| 现象 | 解决 |
|---|---|
| Recall@5 是 0.000 | 先检查 `gold_pages` 和 `page_start` 是否是同一套物理页码；用 `search()` 打印 top-5，确认是不是题目/文档不匹配 |
| `JSONDecodeError` | `.jsonl` 一行一个 JSON，不能整文件套数组；删除行尾逗号，逐行用 `json.loads` 检查 |
| 只有 18 条可回答 | 补 `fact` 或 `paraphrase`，不要只增加无答案题；至少 20 条可回答 |
| 某个 gold page 找不到 | 先看 `pages.jsonl` 是否跳过空页；再打开 PDF 确认是不是印刷页码和物理页混了 |
| 每题都 MISS，但人工看回答还行 | 评测看的是"证据在不在 top-5 的页范围"，不是答案文本；先检查 `gold_pages` 和 top-k 的页码是否可比较 |
| 找不到 `eval/rag_eval.jsonl` | 从仓库根目录执行；确认文件在 `eval/` 下而不是 `data/rag/` 下 |
| `by_type` 的 recall 不好看 | 先别改题；周日专门分析失败案例，把原因分成"gold page 错 / 检索漏 / 题目歧义" |
