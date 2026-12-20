# D16 · RAG 收口：对比表、错误分析与演示（W2 周日，4h）

- 日期：12/27 周日
- 用时：4h
- 改动：`docs/rag-report.md`、`README.md`、`docs/周复盘.md`、演示截图
- 前置：D15 完成，三个切片策略都跑过同一套 eval

## Why（只读）

做完不等于交付。面试官不会问"你用过 pgvector 吗"，他会问：

- 你怎么知道检索效果好不好？
- 三种切法为什么选这个？
- 答错时你怎么定位是检索坏了，还是生成坏了？

今天把这三天的实验写成一份**有数字、有失败案例、有复现命令**的短报告。**不新增功能，不调参刷分，不再开新坑**。如果数字不如预期，就如实写，并解释下一步怎么改——这比一个漂亮的 0.95 更可信。

## What（只读）

1. **指标定义要写清**：我们的 Recall@5 是"可回答题中，top-5 至少有一个 chunk 与 gold page 有交集"的题目比例；它不是最终答案准确率。
2. **对比表的每一列都要有来源**：chunk 数来自 `chunks_*.jsonl`，Recall 来自 `data/rag/eval_*.json`，耗时来自 ingest 输出；没测就写"未测"，不要编。
3. **错误分析优先看检索**：正确原文不在 top-k → 生成阶段再强也没用。常见归因：
   - `gold page` 标错（评测集 bug）
   - 问题改写与原文距离太远（embedding 召回难）
   - 证据跨两块/跨页（chunk 策略问题）
   - 干扰主题太相似（需要混合检索 / rerank，留到 W3）
4. **生成的引用也要检查**：有 `[n]` 只是格式合格；页码/原文是否支持这句话才是引用准确。W2 做小样本人工抽检，不宣称"引用准确率"是统计结果。
5. **下一步是 W3 的混合检索（BM25 + 向量 + RRF）和 rerank**。今天的结论要能引出它，而不是停留在"语义切分最好"。

## How

### S1（25 分钟）重跑三个评测，冻结结果

```bash
cd ~/ai/agent-lab
PYTHONPATH=. uv run python -m src.rag.eval --strategy fixed --k 5
PYTHONPATH=. uv run python -m src.rag.eval --strategy heading --k 5
PYTHONPATH=. uv run python -m src.rag.eval --strategy semantic --k 5
```

确认结果和 D15 一致。如果不一致，检查：

- 是否改过 `eval/rag_eval.jsonl`（应该没有）；
- 是否改过 `CHUNK_SIZE` / `top_k` / `SEMANTIC_THRESHOLD`（记下变更）；
- 三个 `data/rag/eval_*.json` 是否都更新到同一时间。

**S1 判据**：三个 Recall@5 都能说出来源文件；如果数字变了，你知道为什么。

### S2（30 分钟）做对比表（块数 / 平均长度 / Recall@5）

```bash
uv run python - <<'PY'
import json, statistics
for s in ("fixed", "heading", "semantic"):
    rows = [json.loads(l) for l in open(f"data/rag/chunks_{s}.jsonl", encoding="utf-8")]
    lens = [len(r["content"]) for r in rows]
    report = json.load(open(f"data/rag/eval_{s}.json", encoding="utf-8"))
    print(
        s,
        "chunks=", len(rows),
        "avg_len=", round(statistics.mean(lens), 1),
        "recall@5=", report["recall_at_k"],
        "hits=", f"{report['hits']}/{report['n_answerable']}",
    )
PY
```

把结果填成下表（`<...>` 换成你的实际数字）：

| 策略 | chunk 数 | 平均块长（字） | Recall@5 | 命中 / 可回答 | ingest 耗时 |
|---|---:|---:|---:|---:|---:|
| fixed（400/80） | `<N>` | `<N>` | `<0.xxx>` | `<h>/<N>` | `<秒/未测>` |
| heading | `<N>` | `<N>` | `<0.xxx>` | `<h>/<N>` | `<秒/未测>` |
| semantic（阈值 0.55） | `<N>` | `<N>` | `<0.xxx>` | `<h>/<N>` | `<秒/未测>` |

这里不是"谁分高谁赢"这么简单：semantic 如果有 1 个题的优势，但 chunk 数翻倍、ingest 更慢、边界更碎，结论应该是"当前证据不足以说它更好"。

### S3（45 分钟）挑 3 个 MISS 做错误分析

从 `data/rag/eval_fixed.json`（或表现最差的策略）里挑 3 个 MISS：

```bash
uv run python - <<'PY'
import json
r = json.load(open("data/rag/eval_fixed.json", encoding="utf-8"))
for d in r["details"]:
    if not d["hit"]:
        print(d["id"], d["type"], "gold=", d["gold_pages"], "top5 页码=",
              [f"{h['page_start']}-{h['page_end']}" for h in d["retrieved"]],
              "|", d["question"])
PY
```

对每个 MISS：

1. 打开 `gold_pages` 对应的 PDF 页，确认答案/证据真的在那一页；
2. 再用 `search` 看 top-5 的内容片段：
   ```bash
   PYTHONPATH=. uv run python -m src.rag.store search "该题原问题" --top-k 5
   ```
3. 归到下面之一：**标注错误** / **改写太难** / **证据被切散** / **相似主题干扰** / **文档里没有（却标了可回答）**；
4. 写一句"下一步"：是改 eval 标注、调 chunking、还是留给 W3 的混合检索/rerank。

参考三行（措辞自己写，不要照抄编造）：

```markdown
| ID | gold_pages | top-5 页码 | 推测原因 | 下一步 |
|---|---|---|---|---|
| q08 | [55] | 12-13, 39-40, ... | 问题改写后与原文词汇距离远 | W3 加 BM25 混合检索 |
| q12 | [31, 32] | 30-30, 33-34, ... | 证据跨页被固定窗口切开 | 保留 heading 策略验证 |
| q19 | [70] | 12-13, 21-22, ... | 原标 page 有误，正确在 21 页 | 先修 eval 标注 |
```

**S3 判据**：有 3 个具体例子，能指出是评测/检索/切片的哪一环；不要写"模型不够聪明"这种无法验证的归因。

### S4（50 分钟）写 `docs/rag-report.md`

用下面的骨架，控制在 2–3 屏。**数字和结论必须来自你的运行结果**。

````markdown
# W2 RAG 手写实验报告

- 日期：2026-12-27
- 文档：`<文件名，页数>`
- 解析：pypdf → `pages.jsonl`
- 切片：fixed 400/80；heading（页内标题 + 超长再切）；semantic（threshold 0.55）
- embedding：BAAI/bge-small-zh-v1.5（512 维，本地 FastEmbed）
- 检索：pgvector，余弦距离，top_k=5
- 生成：deepseek-flash，temperature=0，thinking disabled
- 评测：25 题（20 可回答 + 5 无答案），题目级 Recall@5，gold = PDF 物理页

## 1. 架构
```text
离线：PDF → pages.jsonl → chunker → fastembed → pgvector
在线：question → embed_query → top-5 → [1]...[5] 编号上下文 → LLM → 回答 + 来源
```

## 2. 结果

| 策略 | chunk 数 | 平均块长 | Recall@5 | 命中 / 可回答 |
|---|---:|---:|---:|---:|
| fixed | ... | ... | ... | ... |
| heading | ... | ... | ... | ... |
| semantic | ... | ... | ... | ... |

## 3. 错误分析

| ID | gold_pages | top-5 页码 | 归因 | 下一步 |
|---|---|---|---|---|
| ... | ... | ... | ... | ... |
| ... | ... | ... | ... | ... |
| ... | ... | ... | ... | ... |

## 4. 结论与限制
- 在本 PDF 和这套 25 题上，表现最好的是 `<...>`，Recall@5 = `<...>`。
- 但样本只有 20 条可回答题，且三种切法的块数/平均长度不同，不能下"某策略通用更好"的结论。
- 当前最大失败原因是 `<...>`；W3 计划用 BM25 + 向量 + RRF 和 rerank 验证。

## 5. 引用抽检
- 抽检了 `<n>` 个带 `[n]` 的回答，`<k>` 个能找到原文页码并支持结论。
- 发现的问题：`<...>`。

## 6. 复现命令
```bash
PYTHONPATH=. uv run python -m src.rag.load
PYTHONPATH=. uv run python -m src.rag.chunk fixed
PYTHONPATH=. uv run python -m src.rag.store ingest --strategy fixed
PYTHONPATH=. uv run python -m src.rag.eval --strategy fixed --k 5
PYTHONPATH=. uv run python -m src.rag.answer "你的问题"
```
````

把 `<...>` 换成你的真实数字，这一段可以直接作为 `docs/rag-report.md` 的初稿。

### S5（50 分钟）更新 README、演示、写周复盘

**README**：在根目录 `README.md` 加一节 `## W2：手写 RAG`，包含：

````markdown
## W2：手写 RAG

- 实验报告：[docs/rag-report.md](docs/rag-report.md)
- 一份约 100 页的 PDF，经解析、切片、embedding、pgvector 检索后回答问题，并给出来源页码。

```bash
uv sync
# 需要 pgvector 容器在本机 5432，扩展 vector 已建
PYTHONPATH=. uv run python -m src.rag.answer "文档里有什么……"
PYTHONPATH=. uv run python -m src.rag.eval --strategy fixed --k 5
```
````

**演示**（不必录完整视频，W3–W4 项目期再录）：在 `docs/demo/` 存两张终端截图或一条 60 秒录屏：

1. 一次带 `[n]` 和页码来源的问答；
2. 三个策略的对比表或 eval 输出。

**周复盘**：在 `docs/周复盘.md` 末尾把 W2 的三问填完（不要覆盖 W1）：

```markdown
## W2 周复盘（12/21–12/27）
1. 交付物：RAG 链路 / 25 题评测集 / 对比表 / 报告 —— 哪些打勾，没打勾的挪到哪？
2. 能脱稿讲清的：解析→切片→embedding→pgvector→检索→引用；Recall@5 的定义与限制
3. 简历上能多写的一行：<用数字写>
4. 下周第一件事：混合检索 BM25 + 向量 + RRF
```

### S6（40 分钟）W2 总验收与提交

逐条打勾；**至少完成 6 项就可以进 W3**，不要把"语义切分比标题切分高"这种结果当硬门槛。

```bash
cd ~/ai/agent-lab
uv run pytest -q
PYTHONPATH=. uv run python -m src.rag.answer "你确定文档里有答案的问题"
git status --short
git add -A
git commit -m "D16: W2 RAG report and wrap-up"
```

**W2 总验收**

- [ ] 一份约 100 页 PDF 能从解析跑到带页码引用的回答
- [ ] 回答中至少有一个 `[n]`，来源列表的页码能对上 PDF 原文
- [ ] `eval/rag_eval.jsonl` 有 20–30 题、至少 20 条可回答题
- [ ] 有 25 题（或你实际数量）的题目级 Recall@5 数字
- [ ] fixed / heading / semantic 在同一套 eval 上比较，有对比表
- [ ] 有 3 个 MISS 案例与归因
- [ ] `docs/rag-report.md`、README、周复盘都写了
- [ ] 能脱稿讲清：RAG 流程、Recall@5 定义、一个失败案例
- [ ] 已 commit

**30 秒面试话术（按你的真实数字改）**：

> 我从零手写了一条 RAG：用 pypdf 解析约 100 页 PDF，按 400 字、80 overlap 切成固定块；用本地 bge-small-zh 做 512 维 embedding，写入 pgvector，检索 top-5 后让 DeepSeek 带 `[n]` 编号回答。为了不凭感觉，我造了 25 条评测题，用题目级 Recall@5 比较 fixed、heading 和 semantic 三种切片；在本数据集上 Recall@5 分别是 X、Y、Z，失败主要集中在跨段证据和改写提问。下一步准备加 BM25 混合检索和 rerank，并用同一套评测集验证。

## Verify

```bash
cd ~/ai/agent-lab
uv run pytest -q
PYTHONPATH=. uv run python -m src.rag.eval --strategy fixed --k 5
PYTHONPATH=. uv run python -m src.rag.answer "你确定文档里有答案的问题"
git status --short
```

## Done

- [ ] 三个策略的数字和 D15 一致
- [ ] 对比表有 chunk 数、平均块长、Recall@5
- [ ] 3 个 MISS 有可复现的归因
- [ ] `docs/rag-report.md` 完成
- [ ] README 有 W2 RAG 运行命令
- [ ] 周复盘 W2 已写
- [ ] W2 总验收至少 6/9、pytest 全绿、已 commit

## 卡住时

| 现象 | 解决 |
|---|---|
| 三个策略的 Recall 变化很小，不知道怎么下结论 | 正常。按证据说"当前 20 条题下未观察到明显差异"；把 3 个 MISS 和块的差异写进限制，不夸大 |
| MISS 里 gold page 是错误的 | 先修正评测集再重跑三个策略；在报告注明"修正了标注"，不要偷偷改分 |
| `docs/rag-report.md` 数字对不上 | 以 `data/rag/eval_*.json` 的 `hits/n_answerable` 为准；重新跑 S2 的打印命令 |
| 回答引用编号存在，但原文不支持 | 这是生成/引用问题，不要改 Recall@5 的分母；在"引用抽检"里单独记录 |
| 演示时回答和报告不一致 | 固定用 `--strategy fixed`（或报告里声明的策略）演示，并重启 embedding 已加载的进程；记录当时命令 |
| 时间不够 | 保底完成：三策略 Recall@5 表 + 2 个 MISS + README 命令；报告里写"未完成"；不要删数据假装完成 |
| 想继续优化到更高分 | 停。W2 目标是对比和评测，不是刷分；把想法写进报告的"下一步"，W3 再做 |
