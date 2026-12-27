# RAG 切分策略实验报告

## 实验配置

- PDF：source.pdf，121 页
- embedding：BAAI/bge-small-zh-v1.5，512 维
- fixed：CHUNK_SIZE=400，CHUNK_OVERLAP=80，top_k=5
- eval：25 题（20 可回答 + 5 无答案），gold page = PDF 物理页（已冻结，不改题不改 gold）
- 指标：题目级 Recall@5（top-5 命中任一 gold page）的题数 / 20

## 当前基线（fixed，D14 同一数字）

- Recall@5 = **0.750（15/20）**
- chunk 数 = **326**，平均块长 = **399.6 字**

# W2 RAG 手写实验报告

- 日期：2026-12-27
- 文档：`source.pdf`，121 页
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
| --- | ---: | ---: | ---: | ---: |
| fixed | 326 | 399.6 | 0.750 | 15/20 |
| heading | 386 | 311.0 | 0.750 | 15/20 |
| semantic | 444 | 235.4 | 0.800 | 16/20 |

- 数字来源：chunk 数/平均块长 ← `data/rag/chunks_*.jsonl`；Recall ← `data/rag/eval_*.json`（12/27 22:24 同批冻结）。
- fixed 分题型：fact 4/7（0.571）｜ paraphrase 5/7（0.714）｜ multi_hop 6/6（1.000）。semantic 的 +1 题全部来自 fact（q01、q10 的定义段受益于句子级边界）。
- 总分持平 ≠ 错法相同：heading 与 fixed 同为 0.750，但逐题错误集合不同（D15 对照）。

## 3. 错误分析

fixed 策略 5 个 MISS（q01/q03/q04/q10/q11）中挑 3 个归因各异的；每个均先验证 gold 页原文存在，再核对 top-5 内容：

| ID | gold_pages | top-5 页码 | 归因 | 下一步 |
| --- | --- | --- | --- | --- |
| q01 | [7] | 50, 61, 46, 61, 53 | 相似主题干扰：全书"参数规模"对比块（0.64–0.70）挤掉 p.7 的 GPT-3 定义块；top3 有 "GPT-3 (175B)" 旁证但页码 ≠ gold | W3 加 BM25 混合检索（抓 "GPT-3" 字面）+ rerank |
| q10 | [71] | 67-68, 67, 69-70, 48, 68-69 | 改写太远（"高精度→8 位" vs 原文 "浮点数→低位数"）+ 答案块前半是参数共享/蒸馏，稀释向量；semantic 下该题命中，交叉验证指向切片可修 | 保留 semantic 块完整性收益；W3 rerank 兜底 paraphrase |
| q11 | [6] | 43-44, 44, 43, 44-45, 45 | 改写太远（描述性指代，不出现 "ChatGPT/OpenAI" 字面）+ 第 4 章对话模型竞品节截胡；top1 含 "OpenAI 发布 ChatGPT" 旁证但页码 ≠ gold | W3 BM25 抓 "2022 年底/操作系统" 字面；报告注明 Recall 与生成正确率会背离 |

共同点：5 个 MISS 中 4 个的 top-5 都是"主题相似但页码不对"——向量检索在本书主题高度集中（处处讲模型参数/对话模型）时区分度不足，这正是 W3 混合检索要解决的。

## 4. 结论与限制

- 在本 PDF 和这套 25 题上，表现最好的是 semantic，Recall@5 = 0.800（16/20）。
- 但样本只有 20 条可回答题，1 题 = 0.05，三种切法的块数/平均长度也不同（326/386/444 块），**不能下"semantic 通用更好"的结论**；当前证据只够说"定义类 fact 受益于句子级边界"。
- 当前最大失败原因是**相似主题干扰 + 改写太远**（向量检索的词汇鸿沟）；W3 计划用 BM25 + 向量 + RRF 混合检索和 rerank，用同一套 eval 验证。
- 指标限制：multi_hop 6/6 是"沾一页即命中"的水分，Recall@5 是证据召回率不是回答准确率；q11 类"top-5 有旁证但页码不对"会低估生成端表现。

## 5. 引用抽检

- 抽检了 3 个带 `[n]` 的回答（1 个命中题 q06、1 个检索 MISS 题 q01、1 个无答案题 q22），**3 个的页码都能在 `pages.jsonl` 找到原文且支持所引句子**：
  - q06 答"《人工智能法案》草案 `[1][4]`" → p.84 原文 "2023 年 6 月，欧洲议会通过《人工智能法案》草案"，成立；
  - q01 检索未召回 p.7，回答诚实拒答并引用 [1] p.50（GPT-3 训练成本高未开源）、[3] p.46（LLaMA 超过 GPT-3 (175B)），两处页码均支持；
  - q22 无答案题正确拒答，引用 [3] p.42（GPT-4 推理更强、多模态未开放），页码支持且确实没有参数量。
- 发现的问题：**引用本身不说谎，但检索 MISS 时只能"引而不断"**——用户拿到的是诚实的"资料里没有"而不是答案；q01 的 top-5 明明有 175B 旁证，模型也没有自行换算作答（偏保守，不编数字）。这是检索问题，不改 Recall@5 的分母。
- 说明：3 例是小样本人工抽检，不宣称"引用准确率"统计结果。

## 6. 复现命令

```bash
PYTHONPATH=. uv run python -m src.rag.load
PYTHONPATH=. uv run python -m src.rag.chunk fixed
PYTHONPATH=. uv run python -m src.rag.store ingest --strategy fixed
PYTHONPATH=. uv run python -m src.rag.eval --strategy fixed --k 5
PYTHONPATH=. uv run python -m src.rag.answer "你的问题"
```
