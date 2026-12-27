# D16 笔记：RAG 收口 · S2 三策略对比表

## 一、S2 结果

| 策略 | chunk 数 | 平均块长（字） | Recall@5 | 命中 / 可回答 | ingest 耗时 |
| --- | ---: | ---: | ---: | ---: | ---: |
| fixed（400/80） | 326 | 399.6 | 0.750 | 15/20 | 未测 |
| heading | 386 | 311.0 | 0.750 | 15/20 | 未测 |
| semantic（阈值 0.55） | 444 | 235.4 | 0.800 | 16/20 | 未测 |

## 二、每列来源

- **chunk 数 / 平均块长**：`data/rag/chunks_{fixed,heading,semantic}.jsonl`，按 `content` 长度取均值
- **Recall@5 / 命中**：`data/rag/eval_{fixed,heading,semantic}.json` 的 `recall_at_k`、`hits/n_answerable`
- **ingest 耗时**：无历史输出记录，按"没测就写未测"填 **未测**，不编数字

统计命令（S2 原样复现）：

```bash
uv run python - <<'PY'
import json, statistics
for s in ("fixed", "heading", "semantic"):
    rows = [json.loads(l) for l in open(f"data/rag/chunks_{s}.jsonl", encoding="utf-8")]
    lens = [len(r["content"]) for r in rows]
    report = json.load(open(f"data/rag/eval_{s}.json", encoding="utf-8"))
    print(s, "chunks=", len(rows), "avg_len=", round(statistics.mean(lens), 1),
          "recall@5=", report["recall_at_k"], "hits=", f"{report['hits']}/{report['n_answerable']}")
PY
```

## 三、与 D15 核对

三组数字与 D15（2w-20261226）笔记逐项一致：326/399.6/0.750、386/311.0/0.750、444/235.4/0.800；
`eval_*.json` 三个文件均为 12/27 22:24 同一时刻更新，说明 S1 冻结有效，S2 直接取数即可。

## 四、读表结论（不是"谁分高谁赢"）

- semantic 只领先 **1 题**（16 vs 15），但 chunk 数多 36%（444 vs 326）、平均块长碎了 41%（235 vs 400），
  还额外付了逐句编码的 ingest 成本 —— **当前证据不足以说 semantic 更好**。
- fixed 与 heading 总分相同（0.750），但按 D15 的逐题对照两者错法不同，总分持平 ≠ 没有变化。
- 样本只有 20 条可回答题，1 题 = 0.05，差距在噪声范围内；本表只支持"本 PDF + 本套题"内的描述，
  不支持"某策略通用更好"的外推。

## 五、S3 错误分析：fixed 策略 3 个 MISS

fixed 共 5 个 MISS：q01、q03、q04、q10、q11（`eval_fixed.json` 中 `hit: false`）。
挑 3 个归因各异的深挖；每个先确认 gold 页真有答案，再看 top-5 内容片段。

| ID | gold_pages | top-5 页码 | 推测原因 | 下一步 |
| --- | --- | --- | --- | --- |
| q01 | [7] | 50, 61, 46, 61, 53 | 相似主题干扰：全书"参数规模"对比块挤掉定义块 | W3 加 BM25 混合检索（抓 "GPT-3" 字面）+ rerank |
| q10 | [71] | 67-68, 67, 69-70, 48, 68-69 | 改写太远 + 定义块被前半无关内容稀释 | semantic 已验证可修（D15 该题命中）；W3 rerank 兜底 |
| q11 | [6] | 43-44, 44, 43, 44-45, 45 | 改写太远（描述性指代）+ 相似主题干扰；top-5 有旁证但页码不对 | W3 BM25 抓 "2022 年底/OpenAI" 字面线索；报告注明 Recall 与生成正确率会背离 |

### q01 · GPT-3 模型有多少参数？（fact）

- **gold 验证**：p.7 全文含 "GPT-3（1750 亿参数）"，标注正确；答案块 = `chunk 24`（p.7-8）。
- **top-5 内容**：OPT 系列（"与 GPT-3 相媲美"）、ZeRO、LLaMA（"超过 GPT-3 (175B)"）、DeepSpeed、CPM —— 全是各章的**参数规模对比**，没有一块是 GPT-3 定义本身。
- **归因（检索环 · 相似主题干扰）**：问题只有 10 个字，embedding 被"参数"这个通用词主导；全书讲"模型参数量"的块（46/50/53/61 页）分数 0.64–0.70，把第 7 页的定义块挤出 top-5。
- **旁证**：top3（p.46）里其实有 "GPT-3 (175B)"，生成阶段未必答错，但页码 ≠ gold → 算 MISS。
- **下一步**：W3 混合检索，BM25 负责 "GPT-3" 字面匹配，向量负责语义，RRF 融合。

### q10 · 高精度转 8 位的技术叫什么？（paraphrase）

- **gold 验证**：p.71 含 "量化：……从浮点数转换为低位数……精度可被降低到 8 位或更低"，标注正确；答案块 = `chunk 170`（p.71）。
- **top-5 内容**：67–70 页全是分布式训练/内存优化（ZeRO-Offload、弹性调度），与问题的"节省存储和计算"语义近，但都不是量化定义。
- **归因（检索 + 切片环 · 改写太远 + 定义块被稀释）**：问题是对定义的 paraphrase（"高精度浮点数→8 位或更低" vs 原文 "浮点数→低位数"），词汇距离大；`chunk 170` 前半是参数共享/蒸馏，稀释了块的向量。
- **交叉验证**：D15 中 semantic 策略该题命中（句子级边界让"量化"定义独立成块）→ 归因指向切片可修，不是模型能力问题。
- **下一步**：保留 semantic/heading 的块完整性收益；W3 用 rerank 对 paraphrase 兜底。

### q11 · 2022 年底那款对话产品是谁发布的？（paraphrase）

- **gold 验证**：p.6 含 "2022 年底，由 OpenAI 发布的语言大模型 ChatGPT" 和 "大模型被认为很可能像 PC 时代的操作系统一样"，标注正确；答案块 = `chunk 20`（p.6）。同义表述另在 p.12 出现一次。
- **top-5 内容**：43–45 页是对话模型竞品章（Bard、文心一言、通义千问）；top1 就有 "在 OpenAI 发布 ChatGPT 后"。
- **归因（检索环 · 改写太远 + 相似主题干扰）**：问题用描述性指代（"像 PC 时代操作系统的那款对话产品"），不出现 "ChatGPT/OpenAI" 字面，向量检索被"对话产品"主题引到第 4 章竞品节；gold 块（p.6）没进 top-5。
- **口径提醒**：top-5 里有 "OpenAI 发布 ChatGPT" 旁证，生成很可能答对，但 Recall@5 按页码交集判 MISS —— 这是指标口径局限，写报告时要单独说明，不要混为"回答错误"。
- **下一步**：W3 BM25 混合检索抓 "2022 年底"、"操作系统" 字面；报告"引用抽检"里核对该题生成是否实际答对。

**S3 判据自检**：3 例均先验证了 gold 页原文存在，归因落在检索（q01/q11 干扰、q10 改写）与切片（q10 稀释）两环，每条都有 chunk_id/页码/分数可复现；没有"模型不够聪明"式归因。
