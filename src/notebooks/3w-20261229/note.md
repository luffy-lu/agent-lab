# 完整 RAG 引用评测流程

## 一句话

对 20 条可回答题逐题跑完整 RAG（检索 → 重排 → 生成），检查答案是否带 `[n]` 引用、引用页码是否命中 `gold_pages`，输出 `citation_<mode>_<strategy>.json`。

## 流程图（Mermaid）

```mermaid
flowchart TD
    subgraph input[输入]
        A["rag_eval.jsonl<br/>题 + gold_pages + answerable"]
    end

    subgraph loop[逐题循环]
        B["load_eval()<br/>过滤 answerable=true"]
        C["await answer(question, top_k, mode, strategy)<br/>完整 RAG：检索 → 重排 → 生成"]
        D{"调用是否抛异常?"}
        E["errors += 1<br/>记录 error 到 details<br/>continue 跳过"]
        F["取 result['answer'] 文本<br/>取 result['sources'] 列表"]
        G["合并所有 source 的<br/>page_start..page_end → cited_pages"]
        H["正则 \\[\\d+\\] 且 sources 非空<br/>→ citation_present"]
        I["set(cited_pages) ∩ set(gold_pages)<br/>→ hit"]
    end

    subgraph agg[汇总]
        J["with_citation += citation_present<br/>hits += hit"]
        K["citation_page_hit_rate = hits / n"]
    end

    subgraph output[输出]
        L["citation_&lt;mode&gt;_&lt;strategy&gt;.json<br/>含 details 全量"]
        M["终端摘要：<br/>with_citation / cited_gold_hits / rate / errors"]
    end

    A --> B --> C --> D
    D -- 异常 --> E --> J
    D -- 成功 --> F --> G --> I --> J
    F --> H --> J
    J --> K --> L
    K --> M
```

## 流程图（纯文本）

```
rag_eval.jsonl（题 + gold_pages + answerable）
    │
    ▼ load_eval() + 过滤 answerable=true
    │
    ▼ 对每道题循环：
    │
    ├─ await answer(question, top_k, mode, strategy)
    │      └─ 内部：向量/BM25/hybrid 检索 → rerank → LLM 生成带 [n] 引用
    │
    ├─ 若抛异常 → errors += 1，记 error，continue（跳过本题）
    │
    ├─ 成功 → 取 answer 文本 + sources
    │
    ├─ cited_pages = 所有 source 的 page_start..page_end 合并
    ├─ citation_present = 文本里有 [数字] 且 sources 非空
    ├─ hit = set(cited_pages) ∩ set(gold_pages) 非空
    │
    ▼ 汇总
    with_citation / hits / citation_page_hit_rate = hits / n
    │
    ▼
citation_<mode>_<strategy>.json + 终端摘要
```

## 节点功能表

| 节点 | 作用 | 输入 → 输出 |
|---|---|---|
| `rag_eval.jsonl` | 评测集，一行一道题 | `{id, question, gold_pages, type, answerable}` |
| `load_eval` | 读 jsonl，过滤 `answerable=true` | 文件 → `list[dict]` |
| `answer(...)` | **完整 RAG**：检索 + 重排 + LLM 生成 | question → `{answer, sources}` |
| 异常分支 | 单题失败不中断整体 | 抛错 → `errors++`，记 `error` |
| `cited_pages` | 展开 sources 的页码范围 | `sources` → `list[int]` |
| `citation_present` | 答案里有 `[n]` 且 sources 非空 | 文本 + sources → bool |
| `hit` | 引用页与 gold_pages 有交集 | `cited_pages ∩ gold_pages` → bool |
| 汇总 | 算引用率与命中率 | `details` → 统计 + rate |
| 落盘 | 报告文件 | `citation_<mode>_<strategy>.json` |

## 关键判定逻辑

```python
# 1. 展开 sources 的页码范围
cited_pages = sorted({
    page for source in sources
    for page in range(source["page_start"], source["page_end"] + 1)
})

# 2. 是否有引用标记
citation_present = bool(re.search(r"\[\d+\]", text)) and bool(sources)

# 3. 引用页是否命中 gold_pages（宽松 any）
hit = bool(set(cited_pages) & set(row["gold_pages"]))
```

## 汇总指标

| 指标 | 含义 |
|---|---|
| `n` | 可回答题总数（含 error 题） |
| `errors` | 跑 RAG 抛异常的题数 |
| `with_citation` | 有 `[n]` 引用标记的题数 |
| `cited_gold_hits` | 引用页命中 gold_pages 的题数 |
| `citation_page_hit_rate` | `hits / n` |

## 与检索侧评测的区别

| 维度 | `eval.py`（检索侧） | 本脚本（生成侧） |
|---|---|---|
| 测什么 | `retrieve()` 返回 top-k 有没有 gold_pages | `answer()` 生成的引用有没有落到 gold_pages |
| 调用 | `retrieve(question, top_k, strategy, mode)` | `answer(question, top_k, mode, strategy)` |
| 判定 | `hit_at_k(hits, gold_pages)` | `hit = cited_pages ∩ gold_pages` |
| 额外指标 | 按 `type` 分桶 | `with_citation`、`errors` |
| 依赖 | 只依赖检索 | 检索 + rerank + LLM 生成 |

## D18 另一半：rerank（本脚本的上游）

引用评测跑的是 `answer(mode="rerank")`，上游还有一层精排（`src/rag/rerank.py`）：

```text
hybrid 召回 candidate_k=30（向量 30 + BM25 30 → RRF）
    → cross-encoder 逐对读「问题 + 候选块」重打分（bge-reranker-v2-m3-int8，约 0.57GB，lru_cache 单例）
    → top-5 进 LLM 生成
```

- 与 D17 的分工：hybrid 管**广度**（0.950），rerank 管**排序**——cross-encoder 看 query-chunk 逐字交互，把"提到 KOSMOS-1 的清单块"和"它的参数定义块"分开；
- 候选池是效果的一部分：文档记录 `candidates=10/20` 时仍 0.950，`30` 才到 1.000——**rerank 只能重排池内的块**；
- `answer()` 默认 `mode="rerank"`，CLI/评测/API 都走 `retriever.retrieve()` 同一条路径。

### 实测（20 条可回答题，strategy=semantic，k=5）

| 层 | 指标 | 结果 | 来源文件 |
| --- | --- | --- | --- |
| 检索 Recall@5 | vector / bm25 / hybrid / rerank | 0.800 / 0.950 / 0.950 / **1.000** | `eval_*.json`（rerank 全类型：fact 7/7、para 7/7、multi 6/6） |
| 生成引用 | `with_citation` | **20/20** | `citation_rerank_semantic.json` |
| 生成引用 | `cited_gold_hits`（rate） | **19/20（0.950）**，errors=0 | 同上 |

**关键案例 q04（唯一 citation MISS）**：检索侧 rerank 的 top-5 **包含答案块 p.37-38（第 2 名）**，但生成端回答"没有足够信息"，只引用了 [1] p.54（KOSMOS-2 1.6B）和 [4] p.55——**证据在池子里，模型没用上**。这正是 `citation_page_hit_rate`（0.950）低于 Recall@5（1.000）的原因，也是"引用页命中率 ≠ 回答正确率 ≠ 引用准确率"三层口径必须分开的实证。

## 三个局限

1. **`cited_pages` 按 source 的整个块范围展开**（`page_start..page_end` 全算），不是“答案实际用到的那一页”。
   注意：`answer()` 的 `cited_sources()` **已经**从 `text` 解析 `[n]`、只保留被引用的 source——这层过滤已做；
   残留的高估是块级范围：引用 p.30–31 的块时，30 和 31 两页都进 `cited_pages`。更严格需定位 `[n]` 对应的物理页。
2. **分母 `n` 包含 `errors` 题**，`citation_page_hit_rate` 是保守值，看指标要结合 `errors`。
3. **宽松 any 口径**，多跳题只命中一页也算 hit；严格应按 `type` 分桶或算全召回。