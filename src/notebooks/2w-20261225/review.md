# D14 复习：评测集与 Recall@5 基线

## 一、这一步解决什么问题

D12/D13 打通链路后，质量判断一直靠"感觉回答得挺好"。D14 给了一把**固定的尺子**：

> 同一套题、同一套检索参数，只换切片策略，看谁的证据找得回来。

核心纪律：**先定评测，再改变量**。今天只测 `fixed` 基线；周末只改切片策略——chunk size、embedding 模型、top_k 不能一起动，否则结果变了无法归因。

## 二、评测集设计（`eval/rag_eval.jsonl`）

### 格式与资产分工

```json
{"id": "q15", "question": "...", "gold_pages": [20, 22], "type": "multi_hop", "answerable": true}
{"id": "q21", "question": "...", "gold_pages": [], "type": "unanswerable", "answerable": false}
```

| 文件 | 性质 | Git |
| --- | --- | --- |
| `eval/rag_eval.jsonl` | 人工标注的题 + 页码，**资产** | ✅ 进 Git |
| `data/rag/eval_*.json` | 某次运行的报告，**可重建** | ❌ `.gitignore` |

### 三条标注纪律

1. **`gold_pages` 是 PDF 物理页**——和 `pages.jsonl`、`page_start/page_end` 同一套编号。本书物理页 = 印刷页 + 5（印刷 1 在物理 6）。它是"证据所在页"，不是"答案页"，更不是印刷页码
2. **无答案题 `gold_pages: []`、`answerable: false`**——不参与 Recall 分母，留给后续拒答/幻觉检查
3. **题和页码必须回原文核对**——LLM 编页码的能力很强；本次造题时用正则全文验证过 5 条无答案题确实无答案，也排除了两个"伪无答案"（p11 有 GPT-4 字样、p2 有可数的编写组名单）

### 题目分布（25 条）

| 类型 | 数量 | 考察点 |
| --- | ---: | --- |
| fact | 7 | 原文术语/数字，问题短而具体 |
| paraphrase | 7 | 自己的话问同一件事，避开原文关键词 |
| multi_hop | 6 | 两处证据（比较/原因/先后），gold_pages 写全 |
| unanswerable | 5 | 文档完全没有的具体数字/日期，`gold_pages: []` |

只问"一行能抄到的词"会高估检索——所以必须有 paraphrase 和 multi_hop。

## 三、指标：`hit_at_k` 的操作化定义

```python
def hit_at_k(hits, gold_pages) -> bool:
    gold = set(gold_pages)
    return any(gold & set(range(h["page_start"], h["page_end"] + 1)) for h in hits)
```

- **命中 = top-k 中任一 chunk 的页码范围与 gold_pages 有交集**
- 严格说这叫 **hit@5 / 题目级命中率**，不是"最终回答准确率"——写简历/面试要主动说清定义
- 连带的两个宽松性：
  - **多跳题只找到其中一页也算 hit** → 本次 multi_hop 6/6 = 1.0 有水分，`by_type` 只能当线索，不能宣称"解决了多跳"
  - **分页范围算交集** → chunk 跨页时沾到 gold 页的边也算

分母：`n_answerable = 20`，无答案题不进任何桶。

## 四、基线结果（fixed, k=5）

```text
strategy=fixed Recall@5=0.750 (15/20)
by_type: fact 0.571 (4/7) | paraphrase 0.714 (5/7) | multi_hop 1.000 (6/6)
```

### 5 个 MISS 及归因

| id | gold | top5 页 | 归因 |
| --- | --- | --- | --- |
| q01 GPT-3 参数量 | [7] | 50, 61, 46, 61, 53 | **模型名被第 4 章开源模型章节抢走**——p45–58 密集出现 GPT/CLIP 等名字，词面重叠压过 p7 的定义处 |
| q03 CLIP 图文对 | [30] | 55, 48-49, 31, 48, 57-58 | 同上，且 31 沾到相邻页仍不算命中（gold 只标了 30） |
| q04 KOSMOS-1 参数量 | [38] | 61, 50, 46, 46-47, 53 | 同上 |
| q10 量化定义 | [71] | 67-68, 67, **69-70**, 48, 68-69 | **边界差 1 页的 near-miss**：量化五方法列表从 p70 开始，定义在 p71，chunk 69-70 恰好没盖住。gold 不改（纪律），记为分析线索 |
| q11 ChatGPT 出品方 | [6] | 43-44, 44, 43, 44-45, 45 | 被第 4 章"典型大模型平台"抢走（p42 起） |

### 三个反直觉结论

1. **fact 最差（0.571），不是 paraphrase**——含具体模型名的题反而被"模型名单更密集"的第 4 章截胡。词面重叠 ≠ 正确页：名字在文档里出现 10 次，定义只出现 1 次
2. **multi_hop 6/6 满分不可信**——只要求任一 gold 页被覆盖，两页题找到一页就满分
3. **近失（q10 差 1 页）和远失（q01 差 40+ 页）在同一个数字里权重相同**——Recall@5 是二值的，后续分析必须看 `details` 里的 `retrieved`，不能只看总分

## 五、`eval.py` 结构与配套

- `load_eval` → 逐题 `search` → `hit_at_k` → 按 type 分桶 → 报告写 `data/rag/eval_<strategy>.json`
- `details` 保留每题 top-k 的 `chunk_id/page/score`——MISS 归因全靠它
- 3 个新测试进 `src/tests/test_rag_metrics.py`：`fixed_chunks` 重叠与跨页、`hit_at_k` 边界、评测集形状（20–30 条、≥20 可回答、可回答必有 gold）→ 全仓 `12 passed`

## 六、这个基线怎么用

- **0.750 (15/20) 是所有周末实验的对照组**：跑 heading/semantic 切片，同一套 25 题、不改 gold page，对比 Recall@5 和 by_type
- 看 MISS 时先二分：**gold 写错了**（回 PDF 核对）还是**检索真漏了**（看 retrieved 分布）——本次 5 个 MISS 人工核对后 gold 均无误，是真漏
- 失败类型已经很清楚：**模型名抢页 + 边界 chunk**——正好对应 D15 的切分实验（heading 切分会不会把模型名段落和定义段落分得更好）
